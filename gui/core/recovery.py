# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Recovery copies of a project with unsaved changes (batch P2, decision 15).

While the open project has changes its file does not hold (or has no file yet), the
project window writes a recovery copy every :data:`INTERVAL_MS` and before each
calculation (``ProjectWindow.update_recovery_copy``).  A normal save, a project loaded
into the window and a normal close (also after "Don't save") delete it.  A session that
did not end normally (a crash, a killed process, a power cut) leaves its copy, and the
next start offers it (``AppShell.offer_recovery``, asked only by ``main.main``).

A copy is ``<data folder>/recovery/<id>.optigeos``: the project JSON as a save writes it
(:func:`gui.core.project.save_project`, the same atomic writer) plus one top-level key
``"recovery": {"original_path": <the project file, or null>}``; the project's name and the
file's time say which copy it is.  A project reader ignores the extra key; :meth:`load`
removes it.  The copy never enters the list of recent projects.

Each copy has a lock file next to it (``<id>.optigeos.lock``, :class:`QLockFile`) held
while its session runs: :func:`left_over` returns only copies whose lock can be taken,
so a second OptiGeoS running at the same time never offers (or deletes) the first one's
live copy.  The lock goes stale only when its process is gone, never by age.

No function here shows a message: a copy that cannot be written or read is logged.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import uuid
from datetime import datetime

from PySide6.QtCore import QLockFile

from gui.core import project as project_mod

_log = logging.getLogger(__name__)

#: the folder of the copies inside the data folder
FOLDER = "recovery"
#: how often an open project with unsaved changes is copied [ms] (5 minutes)
INTERVAL_MS = 5 * 60 * 1000
#: the top-level key of a copy that says which project file it belongs to
KEY = "recovery"
#: the lock file of a copy: ``<copy>`` + this
LOCK_SUFFIX = ".lock"


def folder() -> str:
    """The folder of the recovery copies (``recovery`` in the data folder of
    :func:`database.connection.data_directory`); not created here."""
    # pylint: disable-next=import-outside-toplevel  # the data folder of the app
    from database.connection import data_directory

    return os.path.join(str(data_directory()), FOLDER)


def _new_lock(path: str) -> QLockFile:
    """The lock of the copy ``path`` (stale only when its process is gone)."""
    lock = QLockFile(path + LOCK_SUFFIX)
    lock.setStaleLockTime(0)
    return lock


class RecoveryCopy:
    """One recovery copy: the file ``path`` (a new name in :func:`folder` by default) and
    its lock.  ``original_path`` and ``name`` describe a copy found by :func:`left_over`."""

    def __init__(self, path=None, lock=None, original_path=None, name=""):
        self.path = path or os.path.join(folder(), uuid.uuid4().hex + project_mod.PROJECT_EXT)
        self.original_path = original_path
        self.name = name
        self._lock = lock

    def _hold_lock(self) -> bool:
        """Take the lock of the copy unless this copy holds it already."""
        if self._lock is not None and self._lock.isLocked():
            return True
        lock = _new_lock(self.path)
        if not lock.tryLock(0):
            _log.warning("the recovery copy %s is locked (error %s): not written",
                         self.path, lock.error())
            return False
        self._lock = lock
        return True

    def write(self, project, original_path) -> bool:
        """Write ``project`` (the project as it would be saved) with the file it belongs to
        (``original_path``; None for a project never saved).  False when it could not be
        written (logged; never raises, never shows a message)."""
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            if not self._hold_lock():
                return False
            data = dict(project)
            data[KEY] = {"original_path": original_path or None}
            project_mod.save_project(self.path, data, recent=False)
            self.original_path = original_path or None
            return True
        except Exception:  # pylint: disable=broad-exception-caught  # never interrupts the user
            _log.warning("the recovery copy %s could not be written", self.path, exc_info=True)
            return False

    def discard(self) -> None:
        """Delete the copy (and a temporary ``.saving`` file of it), then release its lock.
        Nothing happens when nothing was written.  Never raises."""
        for name in (self.path, self.path + project_mod.SAVING_SUFFIX):
            try:
                if os.path.exists(name):
                    os.remove(name)
            except OSError:
                _log.warning("the recovery copy %s could not be deleted", name, exc_info=True)
        self.release()

    def release(self) -> None:
        """Release the lock and keep the copy (offered again at the next start)."""
        lock, self._lock = self._lock, None
        if lock is not None:
            try:
                lock.unlock()
            except Exception:  # pylint: disable=broad-exception-caught  # never raises
                _log.warning("the lock of %s could not be released", self.path, exc_info=True)

    def load(self) -> dict:
        """The project of the copy, without its ``recovery`` key (read as File > Open reads
        a project; raises :class:`gui.core.project.ProjectFileError` the same way)."""
        project = project_mod.load_project(self.path, recent=False)
        if isinstance(project, dict):
            project.pop(KEY, None)
        return project

    def written_text(self) -> str:
        """When the copy was written last (``YYYY-MM-DD HH:MM``, "" when unknown)."""
        try:
            return datetime.fromtimestamp(os.path.getmtime(self.path)).strftime("%Y-%m-%d %H:%M")
        except (OSError, ValueError, OverflowError):
            return ""


def _describe(path):
    """``(original_path, name)`` read from the copy ``path``; raises when it is no copy."""
    with open(path, "r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("no project")
    info = data.get(KEY)
    original = info.get("original_path") if isinstance(info, dict) else None
    meta = data.get("meta")
    name = meta.get("name") if isinstance(meta, dict) else None
    return (original if isinstance(original, str) and original else None,
            name if isinstance(name, str) else "")


def _mtime(path) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def left_over() -> list:
    """The copies of sessions that did not end normally, newest first: each ``*.optigeos``
    in :func:`folder` whose lock this process can take (no running OptiGeoS holds it).
    The copies returned hold their locks until :meth:`RecoveryCopy.discard`,
    :meth:`RecoveryCopy.release` or a project window takes them.  A copy that cannot be
    read is logged, released and left in the folder (not offered, never deleted)."""
    base = folder()
    if not os.path.isdir(base):
        return []
    found = []
    for path in sorted(glob.glob(os.path.join(base, "*" + project_mod.PROJECT_EXT)),
                       key=_mtime, reverse=True):
        if not os.path.isfile(path):
            continue
        lock = _new_lock(path)
        if not lock.tryLock(0):
            continue  # a running OptiGeoS writes it
        try:
            original, name = _describe(path)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # an unreadable copy
            _log.warning("the recovery copy %s cannot be read (%s): not offered", path, exc)
            lock.unlock()
            continue
        found.append(RecoveryCopy(path, lock=lock, original_path=original, name=name))
    return found


__all__ = ["FOLDER", "INTERVAL_MS", "KEY", "LOCK_SUFFIX", "RecoveryCopy", "folder", "left_over"]
