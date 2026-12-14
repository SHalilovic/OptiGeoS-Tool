# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run logs in the GUI: start the log of a run, failure boxes.

Every calculation writes a log file (``backend/io/run_log.py``) for support: it lies
in the log folder (:func:`backend.io.run_log.log_dir`), and the windows do not show
it (no Open log button, no Help menu entry, no log path in a message: log files
confused the users).  The windows use these helpers to start a log before the
configuration is built (so a set-up failure is logged too) and to show failures.
"""

from __future__ import annotations

import contextlib
import logging
import os
import traceback
from typing import Optional

from PySide6.QtWidgets import QMessageBox

from backend.io import run_log
from gui.core import photos

_log = logging.getLogger(__name__)


def _project_info(window) -> dict:
    project = getattr(window, "project", None) or {}
    meta = project.get("meta", {}) or {}
    path = getattr(window, "project_path", None)
    info = {
        "name": meta.get("name"),
        "file": os.path.abspath(path) if path else "(not saved)",
        "location": f"{meta.get('lat')}, {meta.get('lon')}",
    }
    try:
        from gui.core import settings

        info["language"] = settings.get("language")
    except Exception:
        pass
    return info


def _snapshot(window) -> Optional[dict]:
    """The project as the run sees it (unsaved edits included), without its saved versions
    and its photos (no calculation input; a few hundred KB each in every log)."""
    collect = getattr(window, "_collect_project", None)
    project = collect() if callable(collect) else getattr(window, "project", None)
    if not isinstance(project, dict):
        return None
    return {k: v for k, v in project.items() if k not in ("versions", photos.PROJECT_KEY)}


def start_log(window, bridge, kind: str, name: str, plants: Optional[list] = None):
    """A new run log with environment, project, plants and a project snapshot (None on failure).

    ``window`` is the project window (it has ``project``, ``project_path`` and
    ``_collect_project``); ``plants`` is a list of small dicts (index, name,
    role, years) for the header.
    """
    try:
        log = bridge.new_log(kind, name)
    except Exception:
        _log.exception("run log could not be created")
        return None
    log.header(project=_project_info(window), plants=plants)
    try:
        snapshot = _snapshot(window)
        if snapshot is not None:
            log.set_snapshot(snapshot)
    except Exception:
        log.error(where="project snapshot")
    return log


def find_project_window(widget):
    """The project window above ``widget`` (it holds the project and its file path), or None."""
    w = widget
    while w is not None:
        if hasattr(w, "project_path") and hasattr(w, "project"):
            return w
        w = w.parent() if callable(getattr(w, "parent", None)) else None
    return None


def start_layout_log(widget, inputs: dict, name: str = "", kind: str = "layout_max"):
    """A log for a layout calculation with its inputs (None on failure): ``kind``
    "layout_max" ("Maximum in area") or "layout_start" (the optimization's start layout)."""
    try:
        log = run_log.RunLog.create(kind, name)
    except Exception:
        _log.exception("layout log could not be created")
        return None
    window = find_project_window(widget)
    log.header(project=_project_info(window) if window is not None else None)
    log.section("Inputs")
    log.lines(run_log.dump(inputs))
    log.section("Run")
    return log


def capture(log):
    """``log.capture()``, or a no-op without a log."""
    return log.capture() if log is not None else contextlib.nullcontext()


def setup_failed(
    log, exc: BaseException, where: str = "set-up (building the configuration)"
) -> None:
    """Close a log whose run failed before it was submitted."""
    if log is not None:
        log.error(exc, where=where)
        log.close("failed during set-up")


def failure_text(text: str, report=None) -> str:
    """The main text of a failure box: ``report.text()`` (the plain message and "Please
    check: ...") with ``text`` as a lead line above it when it is not empty; without a
    report ``text`` itself."""
    if report is None:
        return text
    body = report.text()
    return f"{text}\n\n{body}" if text else body


def failure_details(report=None, details: Optional[str] = None) -> str:
    """The "Show details" text of a failure box: the report's technical text (type,
    message, traceback) and ``details`` (a traceback) when it is not in it already."""
    parts = []
    technical = getattr(report, "technical", None) if report is not None else None
    if technical:
        parts.append(str(technical).rstrip())
    if details and not (technical and str(details).strip() in str(technical)):
        parts.append(str(details).rstrip())
    return "\n\n".join(parts)


def show_failure(
    parent,
    title: str,
    text: str,
    log_path: Optional[str] = None,
    details: Optional[str] = None,
    warning: bool = False,
    report=None,
) -> None:
    """A message box with the traceback as details.

    ``report`` (a :class:`backend.errors.ErrorReport`, batch P1): the main text is
    ``report.text()`` (plain: what happened and "Please check: ..."), with ``text`` as a lead
    line above it when it is not empty (pass "" for none); "Show details" holds the report's
    technical text and ``details``.  Without a report ``text`` is shown as it is.
    ``log_path`` (the run's log file) is not shown: the log is for support, it lies in
    the log folder.  The parameter stays so the callers need no change.
    """
    del log_path  # written, not shown
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Critical)
    box.setWindowTitle(title)
    box.setText(failure_text(text, report))
    shown = failure_details(report, details)
    if shown:
        box.setDetailedText(shown)
    btn_close = box.addButton(QMessageBox.StandardButton.Close)
    box.setDefaultButton(btn_close)  # Enter closes the box, as before
    box.setEscapeButton(btn_close)
    box.exec()


def current_traceback() -> str:
    """The traceback of the exception being handled (for the details of a failure box)."""
    return traceback.format_exc()
