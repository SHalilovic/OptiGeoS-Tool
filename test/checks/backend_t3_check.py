# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the backend of batch T3 (offscreen; about 2-3 min for every part).

    python -B test/checks/backend_t3_check.py                        # every part
    python -B test/checks/backend_t3_check.py --part cancel,reports  # some parts

Parts:

* ``cancel``: ``optigeos_v2.cancel.check()`` is a no-op outside a scope.  S1 (25 BHEs,
  10 years hourly, the map and the soil limit at the property boundary on) through a
  ``RunManager`` with a temporary run store and log folder: uncancelled, the job's result
  equals a direct ``run_simulation`` bit for bit (outlet, inlet, map, boundary ΔT);
  cancelled while it computes the resistances, the fluid temperatures, the soil map and
  the property boundary (a timer at 40 % of the step's time in the uncancelled run, from
  its progress messages): status CANCELLED, ``result`` None, no later step reported,
  latency < 2.5 s, manifest "cancelled" and the run log's cancel event; cancelled on its
  "done" report: the result is dropped (CANCELLED, None, manifest "cancelled", its files
  kept, the run log says so); the joint S3_multi_simulation cancelled in its soil map:
  CANCELLED, None, no "done", latency < 2.5 s, manifest "cancelled".
* ``reports``: the joint length correction on made-up final states (no model, as
  ``system_soil_check``) with a sink on the callback: every report of the correction
  carries only the readings the optimizer reports (no soil of the simulated system, no
  fluid of a system that is no fluid constraint, the hull only with a hull limit), the
  states' own values unchanged; the last report is the result state;
  ``n_correction`` = the evaluations + 1 when the last check was not the result; a cancel
  sends no further report and keeps the optimizer's lengths.
* ``peaks``: joint runs of the S5 table (``peak_run_check.joint_config``; B's step sets the
  common step) at 1, 2, 6 and 24 h: at 1 h and 2 h no ``metadata["peak_step"]``, no
  peak-step note and no warning; at 6 h and 24 h ``peak_step`` = {step_h 6 / 24, count 2,
  events [[1, 2]]}, the note "A: " + ``peak_step_note(info)`` in the run notes,
  ``peak_step_warning(A)`` = ("approx", that note) (``backend.services.peak_notes`` and the
  ``gui_adapter`` re-export), and ``peak_step`` survives a stored run record.
* ``gw``: the Darcy velocity q (``adv_darcy_velocity``) is no run input:
  ``run_cache.inputs_key`` of S1 is the same with q in the site's and the plant's
  subsurface (also blank) and changes with v; ``parameters_from_state`` gives the same
  ``soil.advection`` with and without q; ``gui_adapter`` re-exports the helpers of
  ``gui.core.groundwater``; the project summary's groundwater row names q only when one is
  stored.
* ``files``: technical records in English under the German UI: the plants' notes of
  ``joint_config.json``, a manifest written by ``RunStore.write_manifest`` and one changed by
  ``update_manifest`` (notes, set-up notes, message, final-simulation note); the
  ``max_packing`` command line's CSV names its CRS (``easting_EPSG25832`` /
  ``northing_EPSG25832``, ``lon`` / ``lat``, ``x`` / ``y`` without a CRS).

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import json
import os
import shutil
import sys
import tempfile
import threading
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
sys.path.insert(0, HERE)
os.chdir(ROOT)
# the lines contain °, ΔT, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# own folders: the check never reads or changes the user's settings, logs or runs
TMP = tempfile.mkdtemp(prefix="optigeos_backend_t3_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)

PARTS = ("cancel", "reports", "peaks", "gw", "files")
STAGE = os.path.join(ROOT, "test", "stage_checks")
MAX_LATENCY_S = 2.5        # a cancelled simulation stops within this time
K0 = 273.15
FAILED = []
TIMES = {}


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==", flush=True)


def _project(name):
    return run_checks._load_project(os.path.join(STAGE, f"{name}.optigeos"))  # pylint: disable=protected-access


# ---------------------------------------------------------------------------
# cancel
# ---------------------------------------------------------------------------
# the steps of a single simulation by their progress report (stage, fraction; None: any)
STEPS = (("resistances", "resistances", None), ("fluid", "fluid", 0.35),
         ("map", "soil", 0.65), ("boundary", "soil", 0.85), ("done", "done", None))


def _step_of(progress):
    stage, fraction = getattr(progress, "stage", None), float(getattr(progress, "fraction", 0.0))
    for name, st, fr in STEPS:
        if stage == st and (fr is None or abs(fraction - fr) < 1e-9):
            return name
    return None


class _Harness:
    """One RunManager (temporary run store and log folder) that runs one job at a time and
    keeps its progress reports, the moment of a cancel and of the end."""

    def __init__(self, folder):
        from backend.io.run_store import RunStore
        from backend.services.run_manager import RunListener, RunManager

        self.store = RunStore(os.path.join(folder, "runs"))
        self.manager = RunManager(
            run_store=self.store, log_dir=os.path.join(folder, "logs"),
            listener=RunListener(on_progress=self._progress, on_finished=self._finished))
        self.trace, self.hook = [], None
        self.done, self.done_at, self.cancel_at = threading.Event(), None, None

    def _progress(self, job, progress):
        self.trace.append((time.perf_counter(), progress))
        if self.hook is not None:
            self.hook(job, progress)

    def _finished(self, _job):
        self.done_at = time.perf_counter()
        self.done.set()

    def cancel_now(self, job):
        self.cancel_at = time.perf_counter()
        self.manager.cancel(job.id)

    def cancel_later(self, job, delay):
        timer = threading.Timer(max(0.0, delay), self.cancel_now, (job,))
        timer.daemon = True
        timer.start()

    def run(self, cfg, hook=None, timeout=900.0):
        self.trace, self.hook = [], hook
        self.done, self.done_at, self.cancel_at = threading.Event(), None, None
        job_id = self.manager.submit(cfg, name="backend_t3_check")
        if not self.done.wait(timeout):
            raise RuntimeError(f"job {job_id} did not finish within {timeout:.0f} s")
        return self.manager.get(job_id)

    def steps(self):
        return [name for name in (_step_of(p) for _t, p in self.trace) if name]


def _manifest(job):
    from backend.io.run_store import read_manifest

    try:
        return read_manifest(job.run_dir) if job.run_dir else {}
    except (OSError, ValueError):
        return {}


def _log_text(job):
    path = job.log_path
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, TypeError):
        return ""


def _same_simulation(a, b) -> bool:
    fields_a, fields_b = getattr(a, "soil_field", None), getattr(b, "soil_field", None)
    maps = (fields_a is None and fields_b is None) or (
        fields_a is not None and fields_b is not None
        and np.array_equal(fields_a.temp_grid, fields_b.temp_grid, equal_nan=True))
    return (np.array_equal(a.outlet_temperature, b.outlet_temperature, equal_nan=True)
            and np.array_equal(a.inlet_temperature, b.inlet_temperature, equal_nan=True)
            and maps and (a.metadata or {}).get("boundary_dt") == (b.metadata or {}).get("boundary_dt"))


def _s1_config():
    """S1 as the app builds it, with the soil limit at the property boundary on."""
    from gui.core import gui_adapter

    project = _project("S1_simulation")
    states = run_checks._plant_states(project, "1")  # pylint: disable=protected-access
    states.setdefault("simparams", {})["soil_limit"] = True
    start, years, operate, plants = run_checks._timeline(project, "1")  # pylint: disable=protected-access
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants)
    return cfg


def part_cancel():
    section("cancel: simulations stop at the core's cancel points, without a result")
    from optigeos_v2 import cancel

    from backend.services.run_manager import RunStatus
    from backend.services.simulation_service import run_simulation
    from gui.core import gui_adapter

    calls = []
    try:
        cancel.check()
        with cancel.scope(None):
            cancel.check()
        outside = not cancel.active()
    except cancel.Cancelled:
        outside = False
    with cancel.scope(lambda: calls.append(1) or True):
        inside = cancel.active()
        try:
            cancel.check()
            raised = False
        except cancel.Cancelled:
            raised = True
    check(outside and inside and raised and calls == [1] and not cancel.active(),
          "cancel.check(): a no-op outside a scope and in scope(None); raises Cancelled in a "
          "cancelling scope, which is gone afterwards")

    cfg = _s1_config()
    check(cfg.compute_soil_field and cfg.boundary_polygon is not None,
          f"S1: {len(cfg.positions)} BHEs, {cfg.years} years, map on, property boundary on")
    t0 = time.perf_counter()
    direct = run_simulation(cfg)
    TIMES["S1 direct run_simulation (warm-up)"] = time.perf_counter() - t0

    harness = _Harness(os.path.join(TMP, "cancel"))
    t0 = time.perf_counter()
    job = harness.run(cfg)
    TIMES["S1 through RunManager, not cancelled"] = time.perf_counter() - t0
    at = {}
    for t, progress in harness.trace:
        name = _step_of(progress)
        if name and name not in at:
            at[name] = t
    order = [name for name, _st, _fr in STEPS]
    durations = {name: at[nxt] - at[name] for name, nxt in zip(order, order[1:])
                 if name in at and nxt in at}
    check(job.status == RunStatus.DONE and job.result is not None
          and _same_simulation(job.result, direct),
          "S1 through RunManager (should_cancel never True): DONE, bit-identical to a direct "
          "run_simulation (outlet, inlet, map, boundary ΔT "
          f"{(job.result.metadata or {}).get('boundary_dt') if job.result else None})")
    print("      step times of the uncancelled run: "
          + ", ".join(f"{k} {v:.2f} s" for k, v in durations.items()), flush=True)

    for name in ("resistances", "fluid", "map", "boundary"):
        step_s = durations.get(name, 0.0)
        # a timer inside the step; a step too short for a timer: cancelled as it starts
        delay = 0.4 * step_s if step_s >= 0.25 else None

        def hook(job_, progress, _name=name, _delay=delay):
            if _step_of(progress) == _name:
                if _delay is None:
                    harness.cancel_now(job_)
                else:
                    harness.cancel_later(job_, _delay)

        job = harness.run(cfg, hook)
        steps = harness.steps()
        latency = (harness.done_at - harness.cancel_at) if harness.cancel_at else float("inf")
        manifest = _manifest(job)
        log = _log_text(job)
        TIMES[f"S1 cancelled in {name}"] = latency
        check(job.status == RunStatus.CANCELLED and job.result is None
              and steps and steps[-1] == name and latency < MAX_LATENCY_S
              and manifest.get("status") == "cancelled"
              and "cancelled: the simulation stopped at its next check" in log,
              f"S1 cancelled in '{name}' (step {step_s:.2f} s, cancel "
              f"{'at its start' if delay is None else f'after {delay:.2f} s'}): "
              f"{job.status.value}, result {job.result!r}, last step reported '{steps[-1] if steps else None}', "
              f"latency {latency:.2f} s, manifest '{manifest.get('status')}'")

    # a cancel on the "done" report: the result that comes back is dropped
    small = copy.copy(cfg)
    small.compute_soil_field = False
    small.boundary_polygon = None
    small.sensor_xy = None

    def at_done(job_, progress):
        if _step_of(progress) == "done":
            harness.cancel_now(job_)

    job = harness.run(small, at_done)
    manifest = _manifest(job)
    files = os.path.isfile(os.path.join(job.run_dir or "", "outlet_fluid_temperature.csv"))
    check(job.status == RunStatus.CANCELLED and job.result is None and job.run_dir
          and manifest.get("status") == "cancelled" and "cancelled" in manifest and files
          and "cancelled at its end: the result is dropped" in _log_text(job),
          f"S1 cancelled on its 'done' report: {job.status.value}, result {job.result!r}, "
          f"manifest '{manifest.get('status')}' ({manifest.get('cancelled')}), files kept {files}")

    # the joint S3 simulation cancelled in its soil map
    project = _project("S3_multi_simulation")
    plants = run_checks._run_plants(project)  # pylint: disable=protected-access
    jcfg, _notes = gui_adapter.build_multi_system_config(plants)
    jcfg.compute_soil_field = True

    def in_map(job_, progress):
        if progress.stage == "soil" and abs(float(progress.fraction) - 0.6) < 1e-9:
            harness.cancel_later(job_, 0.05)

    t0 = time.perf_counter()
    job = harness.run(jcfg, in_map)
    TIMES["S3 joint simulation cancelled in its map"] = time.perf_counter() - t0
    stages = [p.stage for _t, p in harness.trace]
    latency = (harness.done_at - harness.cancel_at) if harness.cancel_at else float("inf")
    manifest = _manifest(job)
    check(job.kind == "multi_simulation" and job.status == RunStatus.CANCELLED
          and job.result is None and "soil" in stages and "done" not in stages
          and latency < MAX_LATENCY_S and manifest.get("status") == "cancelled",
          f"S3_multi_simulation cancelled in its soil map: {job.status.value}, result "
          f"{job.result!r}, latency {latency:.2f} s, manifest '{manifest.get('status')}'")
    harness.manager.shutdown(wait=True)


# ---------------------------------------------------------------------------
# reports (the joint length correction's live reports)
# ---------------------------------------------------------------------------
class _States:
    """A made-up ``_joint_state`` (no model): own residuals and the joint residual as
    functions of the lengths, readings for every system and the hull, cached and reported
    as the service does; ``order`` keeps the lengths of every new state."""

    def __init__(self, mss, own, joint):
        self.mss, self.own, self.joint = mss, own, joint
        self.other = object()
        self.order = []

    def __call__(self, ctx, lengths):
        mss = self.mss
        lengths = [float(v) for v in lengths]
        key = tuple(round(v, 6) for v in lengths)
        state = ctx.states.get(key)
        if state is not None:
            return state
        rows = [{"length": L, "positions": np.zeros((1, 2)), "t_out_min": 1.0 + X,
                 "t_out_max": 30.0 + X, "soil_dt": 1.0 + 0.1 * X} for X, L in enumerate(lengths)]
        state = mss._JointState(  # pylint: disable=protected-access
            lengths=lengths, setup=self.other, model=None, plants=[], boundary={}, check={},
            own={X: float(f(lengths)) for X, f in self.own.items()},
            joint=float(self.joint(lengths)), joint_parts={"hull": None, "systems": []},
            flow_notes=[], flow_applied=set(), z=0.0,
            values={"t_out_min": rows[0]["t_out_min"], "t_out_max": rows[0]["t_out_max"],
                    "soil_dt": rows[0]["soil_dt"], "systems": rows, "hull_dt": 0.7})
        ctx.states[key] = state
        self.order.append(list(lengths))
        if ctx.report:
            ctx.new_states += 1
            mss._report_state(ctx, state)  # pylint: disable=protected-access
        return state


def _context(mss, sink, *, hull=False, last=None, should_cancel=None):
    """Three systems: 1 and 2 optimized (fluid and soil limits), 3 simulated (dropped from the
    fluid constraints, its soil not checked); a hull limit when ``hull``."""
    from types import SimpleNamespace

    from backend.callbacks.progress import OptimizationCallback

    con = {"T_min": K0 - 3.0, "T_max": K0 + 40.0, "Delta_T_max_border": 2.0,
           "L_min": 50.0, "L_max": 150.0}
    systems = [SimpleNamespace(index=i + 1, name=f"BHE system {i + 1}", round_length=1.0)
               for i in range(3)]
    callback = OptimizationCallback(sink, should_cancel=should_cancel)
    callback.last_systems = last
    return mss._JointContext(  # pylint: disable=protected-access
        cfg=None, setup=object(), systems=systems, active=[0, 1], first=0,
        l_start=[100.0, 80.0, 90.0], pos_final=np.zeros((3, 2)),
        con=[dict(con) for _ in systems], fluid_bounds={0: None, 1: None},
        soil1={0: {"bound": 2.0}, 1: {"bound": 2.0}},
        soil2={"bound": 2.0} if hull else None, z_mode="moving", z_soil=None,
        callback=callback, should_cancel=None, final=True)


def _filtered(report, hull) -> bool:
    rows = report.systems or []
    if len(rows) != 3:
        return False
    return (rows[0]["soil_dt"] == 1.0 and rows[1]["soil_dt"] == 1.1 and rows[2]["soil_dt"] is None
            and rows[0]["t_out_min"] == 1.0 and rows[1]["t_out_max"] == 31.0
            and rows[2]["t_out_min"] is None and rows[2]["t_out_max"] is None
            and report.soil_dt == 1.0 and report.t_out_min == 1.0
            and report.hull_dt == (0.7 if hull else None))


def part_reports():
    section("reports: the joint length correction reports what the optimizer reports")
    from backend.services import multi_system_service as mss

    real = mss._joint_state  # pylint: disable=protected-access
    near = {"t_out_min": 1.0, "t_out_max": 39.95}     # within BIND_TOL_K of T_max: binds
    far = {"t_out_min": 1.0, "t_out_max": 35.0}
    try:
        for hull in (False, True):
            reports = []
            states = _States(mss, {0: lambda L: 0.3 * (103.4 - L[0]),
                                   1: lambda L: 0.3 * (77.6 - L[1])}, lambda L: -1.0)
            mss._joint_state = states  # pylint: disable=protected-access
            ctx = _context(mss, reports.append, hull=hull, last=[near, near, far])
            L, state, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])  # pylint: disable=protected-access
            corr = [r for r in reports if r.phase == "length_correction"]
            extra = 0 if states.order and states.order[-1] == list(L) else 1
            last = corr[-1] if corr else None
            check(L == [104.0, 78.0, 90.0] and len(corr) == len(reports)
                  and all(_filtered(r, hull) for r in corr)
                  and last is not None and last.length == L[0]
                  and [r["length"] for r in last.systems] == L
                  and ctx.callback.n_correction == info["evaluations"] + extra == len(corr)
                  and state.values["systems"][2]["soil_dt"] == 1.2
                  and state.values["systems"][2]["t_out_min"] == 3.0
                  and info["systems"][0]["readings"].get("soil_dt") == 1.0,
                  f"{'with' if hull else 'without'} a hull limit: {len(corr)} reports for "
                  f"{info['evaluations']} evaluations (+{extra}: the result {L[0]:g} / {L[1]:g} m "
                  f"reported again), simulated system's soil and fluid None, hull "
                  f"{'0.7 K' if hull else 'None'}, the states' own values unchanged")

        # the result is the last check evaluated: no extra report
        reports = []
        states = _States(mss, {0: lambda L: 0.3 * (103.4 - L[0]), 1: lambda L: -1.0},
                         lambda L: -1.0)
        mss._joint_state = states  # pylint: disable=protected-access
        ctx = _context(mss, reports.append, last=[far, far, far])
        L, _state, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])  # pylint: disable=protected-access
        extra = 0 if states.order and states.order[-1] == list(L) else 1
        check(L[0] == 104.0 and reports and reports[-1].length == L[0]
              and ctx.callback.n_correction == info["evaluations"] + extra == len(reports)
              and len({tuple(r["length"] for r in reports[i].systems) for i in (-1, -2)}) == 2,
              f"lengthening only: {len(reports)} reports for {info['evaluations']} evaluations "
              f"(last check evaluated {states.order[-1] if states.order else None}, result "
              f"{L}), the last two reports differ")

        # a cancel: no further report, the optimizer's lengths
        reports, calls = [], []
        mss._joint_state = _States(mss, {0: lambda L: 0.3 * (103.4 - L[0]), 1: lambda L: -1.0},
                                   lambda L: -1.0)  # pylint: disable=protected-access
        ctx = _context(mss, reports.append, last=[far, far, far],
                       should_cancel=lambda: calls.append(1) or len(calls) >= 3)
        L, _state, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])  # pylint: disable=protected-access
        check(info["status"] == "cancelled" and L == [100.0, 80.0, 90.0]
              and ctx.callback.cancelled and len(reports) == len(calls) == 3,
              f"a cancel at the third report: status {info['status']}, lengths {L}, "
              f"{len(reports)} reports for {len(calls)} cancel tests (none after the cancel)")
    finally:
        mss._joint_state = real  # pylint: disable=protected-access


# ---------------------------------------------------------------------------
# peaks (the peak-step facts and notes of joint runs)
# ---------------------------------------------------------------------------
def part_peaks():
    section("peaks: peak loads read on a joint run's common step")
    import peak_run_check as prc

    from backend.i18n import in_english
    from backend.io import result_record as rr
    from backend.models.multi import MultiSystemConfig
    from backend.services.multi_system_service import run_multi_simulation
    from backend.services.peak_notes import peak_step_note, peak_step_warning
    from gui.core import gui_adapter

    cfg, _ocfg = prc.s1_configs()
    mean, peaks = prc.s5_table(np.asarray(cfg.demand_w, float)[:8760])
    for step_h in (1, 2, 6, 24):
        a, b = prc.joint_config(cfg, mean, peaks).systems
        b = dataclasses.replace(b, dt_seconds=float(step_h) * 3600.0)
        jc = MultiSystemConfig(systems=[a, b], soil=None, compute_soil_field=False)
        t0 = time.perf_counter()
        res = run_multi_simulation(jc)
        TIMES[f"joint S5 table, {step_h}-h step"] = time.perf_counter() - t0
        plant = res.systems[0]
        info = (plant.metadata or {}).get("peak_step")
        notes = list((res.metadata or {}).get("notes") or [])
        step_notes = [n for n in notes if "common step" in in_english(n) and "peak" in in_english(n).lower()]
        warning = peak_step_warning(plant)
        if step_h in (1, 2):
            check(jc.step_hours == step_h and info is None and not step_notes
                  and warning == (None, "") and gui_adapter.peak_step_warning(plant) == (None, ""),
                  f"{step_h}-h common step: no peak_step, no peak-step note, no warning")
            continue
        note = "A: " + peak_step_note(info) if info else None
        enc = rr.encode_simulation(plant)
        back = rr.decode_simulation(json.loads(json.dumps(enc)))
        check(jc.step_hours == step_h and isinstance(info, dict) and info.get("step_h") == step_h
              and info.get("count") == 2 and info.get("events") == [[1, 2]]
              and note in notes and len(step_notes) == 1
              and warning[0] == "approx" and warning[1] == peak_step_note(info)
              and gui_adapter.peak_step_warning(plant) == warning
              and f"{step_h}-h" in in_english(warning[1])
              and (back.metadata or {}).get("peak_step") == info
              and (res.systems[1].metadata or {}).get("peak_step") is None,
              f"{step_h}-h common step: peak_step {info}; the note 'A: …' in the run notes; "
              f"warning {warning[0]!r}; peak_step kept by a stored run record; none for B")


# ---------------------------------------------------------------------------
# gw (the Darcy velocity is no run input)
# ---------------------------------------------------------------------------
def part_gw():
    section("gw: the Darcy velocity q is information only")
    from gui.core import groundwater, gui_adapter, run_cache
    from gui.core.project_summary import _untergrund  # pylint: disable=protected-access

    project = _project("S1_simulation")
    base = run_cache.inputs_key(project)
    with_q = copy.deepcopy(project)
    subs = [with_q["site"]["subsurface"]] + [a["subsurface"] for a in with_q["arrays"].values()
                                             if isinstance(a.get("subsurface"), dict)]
    for sub in subs:
        sub[groundwater.GROUNDWATER_DARCY_KEY] = "5.79e-8"
    blank = copy.deepcopy(project)
    blank["site"]["subsurface"][groundwater.GROUNDWATER_DARCY_KEY] = ""
    faster = copy.deepcopy(with_q)
    faster["site"]["subsurface"]["adv_velocity"] = "2e-7"
    check(base and run_cache.inputs_key(with_q) == base and run_cache.inputs_key(blank) == base
          and run_cache.inputs_key(faster) != base
          and groundwater.GROUNDWATER_DARCY_KEY in with_q["site"]["subsurface"],
          f"inputs_key of S1 unchanged with q in {len(subs)} subsurface(s) (and blank), "
          "changed with v")

    states = run_checks._plant_states(project, "1")  # pylint: disable=protected-access
    plain, _ = gui_adapter.parameters_from_state(states)
    states_q = copy.deepcopy(states)
    states_q["subsurface"][groundwater.GROUNDWATER_DARCY_KEY] = "5.79e-8"
    darcy, _ = gui_adapter.parameters_from_state(states_q)
    advection = plain["soil"].get("advection")
    check(advection is not None and advection == darcy["soil"].get("advection")
          and plain == darcy,
          f"parameters_from_state: soil.advection {advection} with and without q (all "
          "parameters equal)")

    names = ("GROUNDWATER_DARCY_KEY", "WATER_HEAT_CAPACITY", "darcy_factor",
             "velocity_from_darcy", "velocity_text")
    check(all(getattr(gui_adapter, n) is getattr(groundwater, n) for n in names)
          and callable(gui_adapter.peak_step_warning),
          "gui_adapter re-exports " + ", ".join(names) + " and peak_step_warning")

    sub = dict(states["subsurface"], gw_enabled=True, adv_velocity="9.998e-08")

    def groundwater_row(values):
        rows = _untergrund(values).rows
        return next((r.value for r in rows if r.label == "Groundwater"), None)

    with_row = groundwater_row(dict(sub, **{groundwater.GROUNDWATER_DARCY_KEY: "5.79e-8"}))
    without_row = groundwater_row(sub)
    invalid_row = groundwater_row(dict(sub, **{groundwater.GROUNDWATER_DARCY_KEY: "abc"}))
    check(with_row == "Yes, 9.998e-08 m/s (from a Darcy velocity of 5.79e-8 m/s)"
          and without_row == "Yes, 9.998e-08 m/s" and invalid_row == without_row,
          f"summary row with q: {with_row!r}; without: {without_row!r}; invalid q: "
          f"{invalid_row!r}")


# ---------------------------------------------------------------------------
# files (English technical records, CSV columns with the CRS)
# ---------------------------------------------------------------------------
def part_files():
    section("files: technical records in English, CSV columns name the CRS")
    from backend import i18n as bi
    from backend.io.run_store import RunStore, read_manifest, update_manifest
    from backend.layout import max_packing
    from backend.services.multi_system_service import joint_config
    from gui.core import gui_adapter
    from gui.core import i18n as gi

    folder = os.path.join(TMP, "files")
    os.makedirs(folder)
    gi.apply_language("de")
    try:
        february = bi.ui_text("February")
        german = str.__str__(february) != "February"
        project = _project("S3_multi_simulation")
        plants = run_checks._run_plants(project)  # pylint: disable=protected-access
        jcfg, _notes = gui_adapter.build_multi_system_config(plants)
        noted = copy.copy(jcfg)
        noted.systems = [dataclasses.replace(s, notes=[february, "plain text"])
                         for s in jcfg.systems]
        plants_out = joint_config(noted)["plants"]
        check(german and all(p["notes"] == ["February", "plain text"] for p in plants_out),
              f"joint_config.json under the German UI ('{february}'): the plants' notes in "
              f"English {[p['notes'] for p in plants_out]}")

        store = RunStore(os.path.join(folder, "runs"))
        ctx = store.create_run("simulation", "files")
        store.write_manifest(ctx, status="done", extra={
            "notes": [february, bi.ui_text("March")], "setup_notes": [bi.ui_text("January")],
            "message": bi.ui_text("cancelled")})
        written = read_manifest(ctx.directory)
        update_manifest(ctx.directory, {"notes": [bi.ui_text("April")],
                                        "final_simulation": {"status": "done",
                                                             "note": bi.ui_text("May")}})
        changed = read_manifest(ctx.directory)
        check(written.get("notes") == ["February", "March"]
              and written.get("setup_notes") == ["January"] and written.get("message") == "cancelled"
              and changed.get("notes") == ["April"]
              and (changed.get("final_simulation") or {}).get("note") == "May"
              and changed.get("setup_notes") == ["January"],
              "manifest under the German UI: notes, set-up notes, message and the final "
              "simulation's note in English (write_manifest and update_manifest)")
    finally:
        gi.apply_language("en")

    import geopandas as gpd
    from shapely.geometry import box

    area = gpd.GeoDataFrame(geometry=[box(691000.0, 5349000.0, 691030.0, 5349020.0)],
                            crs="EPSG:25832")
    headers = {}
    # the packing itself is not checked here (its first numba compilation takes ~50 s): a
    # stand-in places two BHEs in the area's metric frame, the command line does the rest
    real_layout = max_packing.max_layout
    max_packing.max_layout = lambda region, *_a, **_k: np.asarray(
        [region.representative_point().coords[0]] * 2, dtype=float)
    try:
        for label, frame in (("projected", area), ("geographic", area.to_crs(4326))):
            src = os.path.join(folder, f"area_{label}.geojson")
            out = os.path.join(folder, f"bhes_{label}.csv")
            frame.to_file(src, driver="GeoJSON")
            max_packing.main([src, "-d", "6", "-o", out])
            with open(out, encoding="utf-8") as handle:
                headers[label] = handle.readline().strip().split(",")
    finally:
        max_packing.max_layout = real_layout
    check(headers.get("projected") == ["name", "easting_EPSG25832", "northing_EPSG25832"]
          and headers.get("geographic") == ["name", "lon", "lat"]
          and max_packing.csv_columns(None) == ("x", "y"),
          f"max_packing -o x.csv: columns {headers} (x / y only without a CRS)")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", default=",".join(PARTS),
                        help=f"comma-separated parts ({', '.join(PARTS)}); default: all")
    parts = [p.strip() for p in parser.parse_args().part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        print(f"unknown part(s): {unknown}; choose from {', '.join(PARTS)}")
        sys.exit(2)
    run_checks._setup()  # pylint: disable=protected-access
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
    print("\ntimes:")
    for key, value in TIMES.items():
        print(f"  {value:8.2f} s  {key}")
    print(f"\n{time.perf_counter() - t_all:.0f} s; "
          + (f"{len(FAILED)} failed" if FAILED else "all checks passed"))
    sys.stdout.flush()
    shutil.rmtree(TMP, ignore_errors=True)
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
