# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""App-wide error log: uncaught exceptions, thread errors, Qt warnings, native crashes.

Errors outside a run (a failing button, a background thread, a Qt warning,
a crash of Qt WebEngine or a compiled kernel) are appended to
``logs/app_YYYY-MM-DD.log``, next to the run logs (``backend/io/run_log.py``).
Everything still reaches the console as before.  :func:`install` is called
first thing in ``main.py``; it also deletes old logs.
"""

from __future__ import annotations

import atexit
import faulthandler
import logging
import os
import sys
import threading
import traceback
from datetime import datetime
from typing import Optional

from backend.io import run_log

_FILE = None
_PATH: Optional[str] = None
_LOCK = threading.Lock()
_QT_SEEN: dict = {}
_QT_REPEAT = 5  # the same Qt message is logged at most this often per session


def log_path() -> Optional[str]:
    """This session's app log (None before :func:`install`)."""
    return _PATH


def _write(text: str) -> None:
    if _FILE is None:
        return
    with _LOCK:
        try:
            _FILE.write(f"{datetime.now():%H:%M:%S} {text.rstrip()}\n")
        except Exception:
            pass


def _write_exception(title: str, exc_type, exc, tb) -> None:
    _write(title + "\n" + "".join(traceback.format_exception(exc_type, exc, tb)))


class _NotRouted(logging.Filter):
    """Records of a running calculation are already in its run log."""

    def filter(self, record):
        return not run_log.is_routed(record.thread)


def _install_qt_handler() -> None:
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except Exception:
        return
    logged = (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg)
    previous = None

    def handler(mode, context, message):
        if mode in logged:
            n = _QT_SEEN.get(message, 0) + 1
            _QT_SEEN[message] = n
            if n <= _QT_REPEAT:
                where = (
                    f" ({context.file}:{context.line})" if getattr(context, "file", None) else ""
                )
                _write(f"Qt {getattr(mode, 'name', mode)}: {message}{where}")
            elif n == _QT_REPEAT + 1:
                _write(f"Qt: the message above is repeated; not logged again: {message[:120]}")
        if previous is not None:
            previous(mode, context, message)
        elif sys.stderr is not None:  # what Qt prints without a handler
            try:
                sys.stderr.write(message + "\n")
            except Exception:
                pass

    previous = qInstallMessageHandler(handler)


def install() -> Optional[str]:
    """Start the app log for this session (once); returns its path."""
    global _FILE, _PATH
    if _FILE is not None:
        return _PATH
    try:
        folder = run_log.log_dir()
        run_log.prune_logs(folder)
        _PATH = os.path.join(folder, f"app_{datetime.now():%Y-%m-%d}.log")
        _FILE = open(_PATH, "a", encoding="utf-8", buffering=1)
    except Exception:
        _FILE = None
        return None
    env = run_log.environment()
    modified = env.get("modified")
    _write(
        f"=== app start, pid {os.getpid()}, {env['app']}"
        + ("" if modified is None else f", {len(modified)} modified file(s)")
        + f", python {env['python']}"
    )

    # logging: WARNING and up from every module (max_packing, listeners, ...)
    handler = logging.StreamHandler(_FILE)
    handler.setLevel(logging.WARNING)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s", "%H:%M:%S"
        )
    )
    handler.addFilter(_NotRouted())
    root = logging.getLogger()
    root.addHandler(handler)
    if sys.stderr is not None:  # keep the console output Python gives without handlers
        console = logging.StreamHandler(sys.stderr)
        console.setLevel(logging.WARNING)
        root.addHandler(console)

    previous_hook = sys.excepthook

    def excepthook(exc_type, exc, tb):
        _write_exception("Uncaught exception (GUI thread)", exc_type, exc, tb)
        previous_hook(exc_type, exc, tb)

    sys.excepthook = excepthook

    previous_thread_hook = threading.excepthook

    def thread_hook(args):
        name = getattr(args.thread, "name", "?")
        _write_exception(
            f"Uncaught exception in thread {name}",
            args.exc_type,
            args.exc_value,
            args.exc_traceback,
        )
        previous_thread_hook(args)

    threading.excepthook = thread_hook

    _install_qt_handler()
    try:
        faulthandler.enable(file=_FILE, all_threads=True)  # native crashes (Qt, numba)
    except Exception:
        pass
    atexit.register(lambda: _write("=== app exit"))
    return _PATH
