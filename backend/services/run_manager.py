# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""A small run queue with threaded workers, status tracking and cancellation.

This backs the **Läufe / Simulationen** module: jobs are submitted, queued, run
in the background and tracked through ``pending -> running -> done/error/cancelled``.
It is intentionally **Qt-agnostic** — it emits plain Python events through a
listener object.  In the GUI, wrap each callback so it emits a Qt ``Signal``
(marshalling onto the UI thread), e.g.::

    listener = RunListener(
        on_status=lambda job: status_signal.emit(job.id, job.status),
        on_progress=lambda job, p: progress_signal.emit(job.id, p),
        on_finished=lambda job: finished_signal.emit(job.id),
    )
    manager = RunManager(run_store=store, listener=listener)

Notes
-----
* Workers are threads.  NumPy/SciPy release the GIL for the heavy numeric calls,
  so the UI stays responsive for a prototype.  For hard isolation and guaranteed
  responsiveness under many concurrent runs, swap the executor for a
  ``QProcess``/``multiprocessing`` backend later — the public API stays the same.
* Cancellation is cooperative.  An **optimization** stops at the next iteration
  boundary (its job ends CANCELLED with its last design as the result).  A
  **simulation** or a **joint simulation** (batch T3) gets ``should_cancel`` too: it
  stops between its steps and at the core's cancel points inside them
  (``optigeos_v2.cancel``; measured well under a second, at most about 2.5 s), and its
  job always ends CANCELLED with ``job.result`` None: a result that comes back while
  the job is cancelled (a cancel in the last moments) is dropped and its run folder's
  manifest is set to "cancelled".  A queued job that is cancelled never starts.
* Every job can carry a :class:`~backend.io.run_log.RunLog` (passed to
  :meth:`RunManager.submit`, or created when the manager has a ``log_dir``).  The
  worker writes the configuration, the progress, the run thread's console output
  and warnings, the result and the traceback of a failure into it.
* A failure (batch P1, PE-01): ``job.error`` is the plain message of
  :func:`backend.errors.explain` (message and "Please check" hint, in the app language),
  ``job.error_code`` its code ("E-INP", "E-NUM", ...), ``job.error_technical`` the
  type, message and traceback (for "Show details"), ``job.error_report`` the whole
  :class:`~backend.errors.ErrorReport`; ``job.traceback`` stays.  The run log gets the
  code, the message in English and the traceback.
* ``job.run_dir`` (and the End section of the log) names the run folder: the
  result's, or the folder the run made before it failed or was cancelled
  without a result (:func:`~backend.io.run_store.last_run_folder`).
* Job kinds follow the configuration: "simulation", "optimization",
  "multi_simulation" / "multi_optimization" (a ``MultiSystemConfig``) and
  "final_simulation" (a :class:`~backend.services.optimization_service.FinalSimulationRequest`:
  the simulation of a finished optimization's final design; a failed simulation
  raises nothing: the job ends as an error and its result, a
  ``FinalSimulationResult``, carries the status and the note).  ``options``
  of :meth:`RunManager.submit` go to the optimization service
  (``run_optimization(..., simulate_final=False)``); a ``background`` job is
  one the caller runs on its own (the GUI cancels it before a new calculation).
* Background jobs run one after another on a thread of their own (a daemon:
  quitting the app does not wait for one).  A cancelled background simulation
  finishes its current step there, so a new calculation on the regular worker
  starts at once instead of waiting behind it.  At interpreter exit the log of a
  job still queued or running ends with the status "aborted (app closed)"; the
  manifest of a final simulation's run folder still "pending" says so too
  (``abort_final_simulation``).
* After :meth:`RunManager.shutdown`, :meth:`RunManager.submit` raises
  ``RuntimeError`` and registers nothing (a log passed to it is closed with
  "not started: the run manager was shut down").
"""
from __future__ import annotations

import atexit
import contextlib
import logging
import queue
import threading
import traceback
import weakref
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional, Union

from ..errors import ErrorReport, explain, run_context
from ..i18n import in_english
from ..io.run_log import RunLog
from ..io.run_store import RunStore, forget_run_folder, last_run_folder, update_manifest
from ..models.config import OptimizationConfig, SimulationConfig
from ..models.results import OptimizationResult, SimulationResult

Config = Union[SimulationConfig, OptimizationConfig]
Result = Union[SimulationResult, OptimizationResult]

_log = logging.getLogger(__name__)

NOT_STARTED = "not started: the run manager was shut down"
EXIT_STATUS = "aborted (app closed)"
_EXIT_WAIT_S = 0.5          # at exit, wait at most this long for a log (or manifest) another thread writes
# job kinds whose cancel drops the result (batch T3): a cancelled simulation never has one
_SIMULATIONS = ("simulation", "multi_simulation")
_managers: "weakref.WeakSet" = weakref.WeakSet()


def _close_logs_at_exit() -> None:
    """End the log of every job still queued or running when the interpreter exits.

    Only a background job (a daemon thread) can still run then: Python waits for
    the regular worker before the exit handlers.  Never blocks the exit for long.
    """
    for manager in list(_managers):
        try:
            manager._abort_open_logs(_EXIT_WAIT_S)
        except Exception:
            pass


atexit.register(_close_logs_at_exit)


def _english(text) -> Optional[str]:
    """``text`` (a note of ``backend.i18n``) in English for the run log (None stays None)."""
    if text is None:
        return None
    try:
        return in_english(text)
    except Exception:  # noqa: BLE001 - the log keeps the text as it is
        return str(text)


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass
class RunJob:
    id: str
    kind: str                        # "simulation" | "optimization" | "final_simulation" | "multi_*"
    name: str
    config: Config
    options: dict = field(default_factory=dict)   # keyword arguments of the optimization service
    background: bool = False         # started by the caller on its own (not a user's calculation)
    status: RunStatus = RunStatus.PENDING
    result: Optional[Result] = None
    error: Optional[str] = None
    traceback: Optional[str] = None      # full traceback of a failure
    # a failure explained (backend.errors.explain): its code ("E-INP", "E-NUM", ...), the
    # technical text (type, message, traceback) and the whole report (None: no failure)
    error_code: Optional[str] = None
    error_technical: Optional[str] = None
    error_report: Optional[ErrorReport] = field(default=None, repr=False)
    run_dir: Optional[str] = None
    log: Optional[RunLog] = field(default=None, repr=False)
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    @property
    def log_path(self) -> Optional[str]:
        return self.log.path if self.log is not None else None


@dataclass
class RunListener:
    """Optional callbacks invoked (from worker threads) on run events."""

    on_status: Optional[Callable[[RunJob], None]] = None
    on_progress: Optional[Callable[[RunJob, object], None]] = None
    on_finished: Optional[Callable[[RunJob], None]] = None
    on_error: Optional[Callable[[RunJob], None]] = None

    def _safe(self, fn, *args) -> None:
        if fn is not None:
            try:
                fn(*args)
            except Exception:
                # a GUI callback must not stop the run; keep its traceback in the logs
                _log.exception("run listener %s failed", getattr(fn, "__name__", fn))


class RunManager:
    """Submit and track simulation / optimization runs on background threads."""

    def __init__(
        self,
        run_store: Optional[RunStore] = None,
        listener: Optional[RunListener] = None,
        max_workers: int = 1,
        log_dir: Optional[str] = None,
    ) -> None:
        self.run_store = run_store
        self.log_dir = log_dir          # a job without its own log gets one here
        self.listener = listener or RunListener()
        self._executor = ThreadPoolExecutor(max_workers=max_workers,
                                            thread_name_prefix="optigeos-run")
        self._jobs: dict[str, RunJob] = {}
        self._lock = threading.Lock()
        self._counter = 0
        # background jobs: their own thread (started with the first one), see the module notes
        self._bg_queue: "queue.Queue[Optional[RunJob]]" = queue.Queue()
        self._bg_thread: Optional[threading.Thread] = None
        self._bg_closed = False
        self._closed = False            # shut down: no new jobs
        _managers.add(self)

    # --- submission ---------------------------------------------------------
    def submit(self, config: Config, name: str = "", log: Optional[RunLog] = None, *,
               options: Optional[dict] = None, background: bool = False) -> str:
        """Queue a run.  ``log`` is the run's log (the manager closes it at the end).

        ``options``: keyword arguments of ``run_optimization`` for an optimization
        (e.g. ``{"simulate_final": False}``; other kinds ignore them).
        ``background``: marks the job as one the caller started on its own.
        After :meth:`shutdown` it raises ``RuntimeError`` (nothing is registered,
        ``log`` is closed).
        """
        from ..models.multi import MultiSystemConfig
        from .optimization_service import FinalSimulationRequest

        if isinstance(config, MultiSystemConfig):
            # several coupled plants: one job ("multi_simulation" / "multi_optimization")
            kind = f"multi_{config.kind}"
        elif isinstance(config, FinalSimulationRequest):
            kind = "final_simulation"
        else:
            kind = "optimization" if isinstance(config, OptimizationConfig) else "simulation"
        with self._lock:
            closed = self._closed or (background and self._bg_closed)
            if not closed:
                self._counter += 1
                job_id = f"run-{self._counter:04d}"
                job = RunJob(id=job_id, kind=kind, name=name or kind, config=config,
                             options=dict(options or {}), background=bool(background))
                self._jobs[job_id] = job
        if closed:
            if log is not None:
                log.close(NOT_STARTED)
            raise RuntimeError("cannot submit a job after the run manager was shut down")
        if log is None and self.log_dir is not None:
            try:
                log = RunLog.create(kind, name or kind, folder=self.log_dir)
            except Exception:
                _log.exception("run log could not be created")
        job.log = log
        if log is not None:
            log.event(f"queued as {job_id} ({kind})")
        self._emit_status(job)
        try:
            if job.background:
                self._enqueue_background(job)
            else:
                self._executor.submit(self._run_job, job)
        except RuntimeError:
            # shut down in the meantime: the job never runs
            job.error = NOT_STARTED
            if job.log is not None:
                job.log.close(NOT_STARTED, job=job.id)
            self._finish(job, RunStatus.ERROR)
            raise
        return job_id

    def cancel(self, job_id: str) -> bool:
        """Request cancellation.  Returns True if the job exists and was pending
        or running (see the module note on cooperative cancellation: a simulation
        stops at its next cancel point and ends without a result)."""
        job = self._jobs.get(job_id)
        if job is None or job.status in (RunStatus.DONE, RunStatus.ERROR, RunStatus.CANCELLED):
            return False
        job._cancel.set()
        if job.log is not None:
            job.log.event("cancel requested")
        return True

    # --- queries ------------------------------------------------------------
    def get(self, job_id: str) -> Optional[RunJob]:
        return self._jobs.get(job_id)

    def jobs(self) -> list[RunJob]:
        with self._lock:
            return list(self._jobs.values())

    def shutdown(self, wait: bool = True) -> None:
        """No new jobs; the queued ones still run.  ``wait``: until they are done."""
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=wait)
        with self._lock:
            bg, closed, self._bg_closed = self._bg_thread, self._bg_closed, True
            if bg is not None and not closed:
                self._bg_queue.put(None)   # the background thread ends after its queue
        if bg is not None and wait:
            bg.join()

    def _abort_open_logs(self, timeout: float) -> None:
        """Close the log of every job still queued or running (at interpreter exit).

        A final simulation also marks its run folder's manifest (still "pending"):
        :func:`~backend.services.optimization_service.abort_final_simulation`.
        """
        for job in list(self._jobs.values()):
            if job.status not in (RunStatus.PENDING, RunStatus.RUNNING):
                continue
            folder = job.run_dir
            if job.kind == "final_simulation":
                folder = folder or getattr(job.config, "run_dir", None)
                try:
                    from .optimization_service import abort_final_simulation

                    abort_final_simulation(job.config, EXIT_STATUS, timeout=timeout)
                except Exception:  # noqa: BLE001 - never in the way of the exit
                    pass
            log = job.log
            if log is None or log.closed:
                continue
            log.close(EXIT_STATUS, timeout=timeout, job=job.id, run_folder=folder)

    # --- background thread ----------------------------------------------------
    def _enqueue_background(self, job: RunJob) -> None:
        """Queue ``job`` for the background thread (started with the first one)."""
        with self._lock:      # with shutdown's end marker: a job is never queued behind it
            if self._bg_closed or self._closed:
                raise RuntimeError("cannot run a background job after shutdown")
            if self._bg_thread is None:
                self._bg_thread = threading.Thread(target=self._background_loop,
                                                   name="optigeos-background", daemon=True)
                self._bg_thread.start()
            self._bg_queue.put(job)

    def _background_loop(self) -> None:
        while True:
            job = self._bg_queue.get()
            if job is None:
                return
            try:
                self._run_job(job)
            except BaseException:  # noqa: BLE001 - recorded in the job and its log
                _log.exception("background job %s failed", job.id)

    # --- worker -------------------------------------------------------------
    def _run_job(self, job: RunJob) -> None:
        log = job.log
        forget_run_folder()         # this thread's next run folder is this job's
        # Respect a cancel requested while still queued.
        if job.cancelled:
            if job.kind == "final_simulation":
                self._final_not_started(job, log)
            if log is not None:
                log.close("cancelled before it started", job=job.id, run_folder=job.run_dir)
            self._finish(job, RunStatus.CANCELLED)
            return

        status = RunStatus.ERROR
        capture = log.capture() if log is not None else contextlib.nullcontext()
        try:
            with capture:
                status = self._run_logged(job, log)
        except BaseException as exc:  # noqa: BLE001 - record it, then let it go on
            job.traceback = job.traceback or traceback.format_exc()
            if job.error is None:
                self._explain_failure(job, exc, log)
            if log is not None:
                log.error(exc, where="run (aborted)")
            raise
        finally:
            if job.run_dir is None:   # failed, or cancelled without a result: the folder it made
                job.run_dir = last_run_folder()
            if log is not None:
                log.close(status.value, job=job.id, run_folder=job.run_dir,
                          error=_english(job.error), error_code=job.error_code)
            self._finish(job, status)

    @staticmethod
    def _final_not_started(job: RunJob, log: Optional[RunLog]) -> None:
        """A final simulation cancelled before it started: the optimization's record says so."""
        try:
            from ..models.results import FinalSimulationResult
            from .optimization_service import (SIM_CANCELLED, final_simulation_note,
                                               finish_final_simulation)

            fin = FinalSimulationResult(simulation=None, status=SIM_CANCELLED,
                                        note=final_simulation_note(SIM_CANCELLED),
                                        run_dir=getattr(job.config, "run_dir", None), runtime_seconds=0.0)
            with (log.capture() if log is not None else contextlib.nullcontext()):
                finish_final_simulation(job.config, fin)
            job.result = fin
            job.run_dir = fin.run_dir
            if log is not None:
                log.result(fin)
        except Exception:  # noqa: BLE001 - the record must not stop the queue
            _log.exception("the record of the cancelled final simulation %s failed", job.id)

    def _run_logged(self, job: RunJob, log: Optional[RunLog]) -> RunStatus:
        """Run the job (inside the log's capture) and return its final status."""
        job.status = RunStatus.RUNNING
        self._emit_status(job)
        if log is not None:
            log.event(f"running on thread {threading.current_thread().name}")
            log.config(job.config)
            log.section("Run")

        def progress_sink(progress) -> None:
            if log is not None:
                log.progress(progress)
            self.listener._safe(self.listener.on_progress, job, progress)

        from .simulation_service import SimulationCancelled

        failed = False                   # a final simulation that failed (its result says why)
        try:
            if job.kind.startswith("multi_"):
                from .multi_system_service import run_multi

                result = run_multi(
                    job.config,
                    run_store=self.run_store,
                    progress_cb=progress_sink,
                    should_cancel=job._cancel.is_set,
                )
            elif job.kind == "optimization":
                from .optimization_service import run_optimization

                result = run_optimization(
                    job.config,
                    run_store=self.run_store,
                    progress_cb=progress_sink,
                    should_cancel=job._cancel.is_set,
                    **job.options,
                )
            elif job.kind == "final_simulation":
                from .optimization_service import SIM_FAILED, run_final_simulation

                result = run_final_simulation(
                    job.config,
                    progress_cb=progress_sink,
                    should_cancel=job._cancel.is_set,
                )
                if result.status == SIM_FAILED:
                    # no exception: the result carries the status and the note (the run
                    # log has the traceback); the job ends as an error
                    job.error = result.note
                    failed = True
            else:
                from .simulation_service import run_simulation

                result = run_simulation(
                    job.config,
                    run_store=self.run_store,
                    progress_cb=progress_sink,
                    should_cancel=job._cancel.is_set,
                )

            if job.kind in _SIMULATIONS and (result is None or job.cancelled):
                # a cancelled simulation has no result (batch T3)
                return self._simulation_cancelled(job, log, result)
            job.result = result
            job.run_dir = getattr(result, "run_dir", None)
            if log is not None:
                log.event("solver returned")
                log.result(result)
                status = (getattr(result, "metadata", None) or {}).get("simulation_status")
                if job.kind == "optimization" and status == "pending":
                    log.section("Final simulation")
                    log.lines(["not part of this run: the final layout is simulated by a separate "
                               "job (kind final_simulation, with its own run log); the limits "
                               "above are checked with the optimizer's readings only"]
                              + (["that job writes final_simulation/ into the run folder and updates "
                                  "its manifest.json"] if job.run_dir else []))
            if failed:
                return RunStatus.ERROR
            return RunStatus.CANCELLED if job.cancelled else RunStatus.DONE

        except SimulationCancelled:
            # the simulation stopped at a cancel point (between or inside its steps)
            job.result = None
            if log is not None:
                log.event("cancelled: the simulation stopped at its next check")
            return RunStatus.CANCELLED
        except Exception as exc:  # noqa: BLE001 — surface any solver failure
            job.traceback = traceback.format_exc()
            if log is not None:
                log.error(exc)
            self._explain_failure(job, exc, log)
            return RunStatus.ERROR

    @staticmethod
    def _explain_failure(job: RunJob, exc: BaseException, log: Optional[RunLog]) -> None:
        """``job.error`` (the plain message), ``job.error_code``, ``job.error_technical`` and
        ``job.error_report`` of the failure ``exc`` (:func:`backend.errors.explain` with the
        context of the job's configuration); the run log gets the code and the message."""
        report = None
        try:
            context = run_context(job.config)
            if job.log_path:
                context["log"] = job.log_path
            report = explain(exc, context)
        except Exception:  # noqa: BLE001 - the plain text is a help, never a new failure
            _log.exception("the error of job %s could not be explained", job.id)
        if report is None:          # (a cancel exception that ended as a failure)
            job.error = f"{type(exc).__name__}: {exc}"
            job.error_technical = job.traceback
            return
        job.error = report.text()
        job.error_code = report.code
        job.error_technical = report.technical
        job.error_report = report
        if log is not None:
            log.lines([f"error code: {report.code}", "message:"]
                      + ["  " + line for line in _english(report.text()).splitlines()])

    @staticmethod
    def _simulation_cancelled(job: RunJob, log: Optional[RunLog], result) -> RunStatus:
        """The end of a (joint) simulation job that was cancelled: no result.

        ``result`` None: the joint simulation stopped at a check (its manifest already says
        "cancelled").  A result that came back while the job was cancelled is dropped; its
        run folder (``job.run_dir``) keeps its files and its manifest gets the status
        "cancelled"."""
        job.result = None
        if result is None:
            if log is not None:
                log.event("cancelled: the simulation stopped at its next check")
            return RunStatus.CANCELLED
        job.run_dir = getattr(result, "run_dir", None)
        if log is not None:
            log.event("cancelled at its end: the result is dropped")
        if job.run_dir:
            try:
                update_manifest(job.run_dir, {
                    "status": "cancelled",
                    "cancelled": "cancelled at its end: the result was dropped (its files stay)"})
            except Exception:  # noqa: BLE001 - the record must not stop the queue
                _log.exception("the manifest of the cancelled run %s could not be updated", job.id)
        return RunStatus.CANCELLED

    # --- event helpers ------------------------------------------------------
    def _emit_status(self, job: RunJob) -> None:
        self.listener._safe(self.listener.on_status, job)

    def _finish(self, job: RunJob, status: RunStatus) -> None:
        job.status = status
        self._emit_status(job)
        if status == RunStatus.ERROR:
            self.listener._safe(self.listener.on_error, job)
        self.listener._safe(self.listener.on_finished, job)
