# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Thread-safe bridge between the Qt GUI and the backend ``RunManager``.

The backend runs simulations/optimizations on worker threads and reports back
through plain callbacks (``RunListener``).  Those callbacks fire on the worker
thread, so they must not touch Qt widgets directly.  This bridge re-emits every
backend event as a Qt ``Signal``; because a ``ComputeBridge`` lives in the GUI
thread, Qt automatically uses a *queued* connection for cross-thread emits, which
marshals the call onto the GUI thread — the safe way to update widgets.

Usage
-----
    self.bridge = ComputeBridge(run_dir="runs")
    self.bridge.runProgress.connect(self.on_progress)     # (job_id, progress)
    self.bridge.runFinished.connect(self.on_finished)     # (job_id, RunJob)
    self.bridge.runFailed.connect(self.on_failed)         # (job_id, message)
    # a failure in plain words with its code and the technical text (batch P1):
    #   report = self.bridge.error_report(job_id)   # backend.errors.ErrorReport
    #   run_log_ui.show_failure(self, title, "", report=report)
    job_id = self.bridge.submit_simulation(cfg, name="Anlage 1")

Run folders go into ``runs/`` of the app (or ``run_dir``); when that folder cannot
be created or written, into ``runs`` of the user data folder (like the logs), and
when neither can, runs compute without a run folder (logged).

Every run writes a log file (``backend/io/run_log.py``).  Create it before the
configuration is built, so a set-up failure is logged too, and hand it over::

    log = self.bridge.new_log("simulation", "BHE system 1")
    ...
    job_id = self.bridge.submit_simulation(cfg, name="BHE system 1", log=log)

Background jobs: :meth:`ComputeBridge.submit_final_simulation` simulates the
final layout of a finished single-plant optimization (run with
``simulate_final=False``) as a job of its own.  It reports through
``backgroundProgress`` / ``backgroundFinished`` only (never ``runFinished`` /
``runFailed``), and every new calculation (``submit_simulation``,
``submit_optimization``) cancels it first.  Background jobs run on a thread of
their own in the run manager: the cancelled simulation finishes its current step
there while the new run starts at once on the regular worker.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Optional

from PySide6.QtCore import QObject, Signal

# Make the project root importable so ``backend`` and the vendored core
# ``optigeos_v2`` are found regardless of cwd.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from backend.errors import ErrorReport, INTERNAL, title_of
from backend.io import run_log
from backend.io.run_store import RunStore
from backend.services.run_manager import (
    RunJob,
    RunListener,
    RunManager,
    RunStatus,
)

_log = logging.getLogger(__name__)


def _open_run_store(run_dir: str) -> Optional[RunStore]:
    """A run store in ``run_dir``, else in ``runs`` of the user data folder, else None.

    Never raises: the app must start and compute without a run folder.
    """
    candidates = [run_dir]
    try:
        candidates.append(os.path.join(run_log.user_data_dir(), "runs"))
    except Exception:
        _log.exception("the user data folder is not known")
    for folder in candidates:
        try:
            if run_log.writable(folder):
                if folder != run_dir:
                    _log.warning(
                        "run folder %s cannot be written: run folders go into %s", run_dir, folder
                    )
                return RunStore(folder)
        except Exception:
            _log.exception("run folder %s could not be opened", folder)
    _log.warning(
        "no writable run folder (%s): runs are computed without a run folder", ", ".join(candidates)
    )
    return None


class ComputeBridge(QObject):
    """Qt-facing façade over the backend :class:`RunManager`."""

    # job_id, status string
    runStatusChanged = Signal(str, str)
    # job_id, progress dataclass (SimulationProgress | OptimizationProgress)
    runProgress = Signal(str, object)
    # job_id, RunJob (carries .result)
    runFinished = Signal(str, object)
    # job_id, error message (the plain text of backend.errors.explain: job.error; the code
    # and the technical text: job.error_code / job.error_technical, error_report(job_id))
    runFailed = Signal(str, str)
    # background jobs (submit_final_simulation): job_id, progress / job_id, RunJob (done,
    # cancelled or failed: job.status, job.result, job.error)
    backgroundProgress = Signal(str, object)
    backgroundFinished = Signal(str, object)

    def __init__(
        self,
        run_dir: Optional[str] = None,
        max_workers: int = 1,
        parent=None,
        log_dir: Optional[str] = None,
    ):
        super().__init__(parent)

        if run_dir is None:
            run_dir = os.path.join(_PROJECT_ROOT, "runs")
        self._store = _open_run_store(run_dir)  # None: runs compute without a run folder
        self._log_dir = log_dir or run_log.log_dir()

        listener = RunListener(
            on_status=self._on_status,
            on_progress=self._on_progress,
            on_finished=self._on_finished,
            on_error=self._on_error,
        )
        self._manager = RunManager(
            run_store=self._store,
            listener=listener,
            max_workers=max_workers,
            log_dir=self._log_dir,
        )

    # --- submission ---------------------------------------------------------
    def new_log(self, kind: str, name: str = "") -> run_log.RunLog:
        """A new run log in the log folder (hand it to ``submit_*``)."""
        return run_log.RunLog.create(kind, name, folder=self._log_dir)

    def submit_simulation(self, cfg, name: str = "", log=None) -> str:
        """Queue one simulation run and return its job (a background job is cancelled first)."""
        self.cancel_background()
        return self._manager.submit(cfg, name=name, log=log)

    def submit_optimization(
        self, cfg, name: str = "", log=None, simulate_final: bool = True
    ) -> str:
        """Queue one optimization run and return its job (a background job is cancelled first).

        ``simulate_final=False``: a single-plant run ends without simulating its final
        layout (``simulation_status`` "pending"; see :meth:`submit_final_simulation`).
        A joint run ignores it.
        """
        self.cancel_background()
        return self._manager.submit(
            cfg, name=name, log=log, options={"simulate_final": bool(simulate_final)}
        )

    def submit_final_simulation(self, opt_job: RunJob, name: str = "") -> str:
        """Simulate the final layout of a finished optimization job in the background.

        The job writes its own run log (kind "final_simulation", pointing to the
        optimization's log) and reports through ``backgroundProgress`` /
        ``backgroundFinished``; its result is a ``FinalSimulationResult`` for
        ``attach_final_simulation``.
        """
        from backend.services.optimization_service import FinalSimulationRequest

        request = FinalSimulationRequest.of(
            opt_job.config, opt_job.result, log_path=getattr(opt_job, "log_path", None)
        )
        name = name or opt_job.name
        log = None
        try:
            log = self.new_log("final_simulation", name)
            log.header(
                extra={
                    "optimization job": opt_job.id,
                    "optimization log": getattr(opt_job, "log_path", None) or "-",
                }
            )
        except Exception:
            _log.exception("run log could not be created")
        return self._manager.submit(request, name=name, log=log, background=True)

    def cancel(self, job_id: str) -> bool:
        """Ask the run manager to cancel a job."""
        return self._manager.cancel(job_id)

    def cancel_background(self) -> list:
        """Cancel every queued or running background job; returns their ids."""
        return [
            job.id
            for job in self._manager.jobs()
            if job.background and self._manager.cancel(job.id)
        ]

    def background_jobs(self) -> list:
        """Background jobs that are queued or running."""
        return [
            job
            for job in self._manager.jobs()
            if job.background and job.status in (RunStatus.PENDING, RunStatus.RUNNING)
        ]

    def job(self, job_id: str) -> Optional[RunJob]:
        """Return one job by id."""
        return self._manager.get(job_id)

    def jobs(self):
        """All runs known to the manager (for the Läufe/Simulationen window)."""
        return self._manager.jobs()

    def error_report(self, job_id: str):
        """The :class:`backend.errors.ErrorReport` of a failed job (None: no failure).

        The run manager's report (``job.error_report``) when it made one; else one built from
        the job's fields (``error``, ``error_code``, ``error_technical`` / ``traceback``),
        e.g. a final simulation that failed (its note is the plain message)."""
        return job_error_report(self._manager.get(job_id))

    def shutdown(self, wait: bool = False) -> None:
        """Stop the background run manager."""
        self._manager.shutdown(wait=wait)

    # --- backend callbacks (fire on worker threads) -------------------------
    # Each just emits a signal; Qt queues it onto the GUI thread.
    def _on_status(self, job: RunJob) -> None:
        self.runStatusChanged.emit(job.id, job.status.value)

    def _on_progress(self, job: RunJob, progress) -> None:
        if job.background:
            self.backgroundProgress.emit(job.id, progress)
            return
        self.runProgress.emit(job.id, progress)

    def _on_finished(self, job: RunJob) -> None:
        if job.background:
            self.backgroundFinished.emit(job.id, job)  # every ending, errors included
            return
        if job.status == RunStatus.ERROR:
            return  # already reported via _on_error
        self.runFinished.emit(job.id, job)

    def _on_error(self, job: RunJob) -> None:
        if job.background:
            return  # reported by _on_finished (backgroundFinished)
        # the plain message (job.error_code / job.error_technical stay on the job)
        self.runFailed.emit(job.id, str(job.error or "unknown error"))


def job_error_report(job):
    """The :class:`backend.errors.ErrorReport` of ``job`` (a RunJob or an object with its
    fields; None without a failure): ``job.error_report``, else one made of ``job.error``,
    ``job.error_code`` and ``job.error_technical`` (or ``job.traceback``)."""
    if job is None:
        return None
    report = getattr(job, "error_report", None)
    if report is not None:
        return report
    error = getattr(job, "error", None)
    if not error:
        return None
    code = getattr(job, "error_code", None) or INTERNAL
    technical = getattr(job, "error_technical", None) or getattr(job, "traceback", None) or ""
    return ErrorReport(code=code, title=title_of(code), message=error, check=None,
                       technical=technical)
