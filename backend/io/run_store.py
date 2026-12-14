# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-run folders, input hashing and a machine-readable run manifest.

This backs the requirements around **auditability / reproducibility**: every run
lives in its own directory containing a verbatim copy of its inputs, its outputs,
and a ``manifest.json`` recording input hashes, the solver version, the random
seed and timing.  A run folder is therefore self-contained and re-runnable.

The services write a run folder through a :class:`RunRecord`
(:meth:`RunRecord.create`): a folder that cannot be created or a file that cannot
be written (full disk, no permission, a path too long, a value JSON cannot hold)
is logged and remembered, never raised, so a run always computes and a computed
result is never lost to its record.  A run that raises writes a manifest with
status "failed" and the error; a cancelled one "cancelled".  A new folder is
named in the thread's run log at once and kept for :func:`last_run_folder` (the
run manager links a failed or cancelled run to it).  The layout of the folders
is in ``backend/README.md``.

A manifest is a technical record: its notes ("notes", "setup_notes"), its "message"
and the note of a final simulation are written in English whatever the app's language
(:func:`english_texts`, batch T3); the app shows them from the run record, in its own
language.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Union

import numpy as np

from ..i18n import in_english, ui_text

MANIFEST = "manifest.json"
# the manifest fields that hold app texts (notes made with backend.i18n): English there
_TEXT_LISTS = ("notes", "setup_notes")
_thread = threading.local()     # .folder: the run folder RunRecord.create made last on this thread


def last_run_folder() -> Optional[str]:
    """The run folder :meth:`RunRecord.create` made last on this thread (None: none since
    :func:`forget_run_folder`)."""
    return getattr(_thread, "folder", None)


def forget_run_folder() -> None:
    """A new run starts on this thread: :func:`last_run_folder` is None until it makes a folder."""
    _thread.folder = None


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _optigeos_version() -> str:
    """The computation core: the vendored optigeos_v2 (see optigeos_v2/VENDORED.md)."""
    try:
        import optigeos_v2  # noqa: F401

        return "optigeos_v2 2.0 (vendored)"
    except Exception:
        return "unknown"


def safe_name(text: str) -> str:
    """``text`` as a file or folder name: letters, digits, ``-`` and ``_``."""
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(text))


def plain(value: Any) -> Any:
    """``value`` as plain JSON data: NumPy values as lists and numbers, a value that is
    not finite as None, dict keys as text, anything else as its text."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, np.ndarray):
        return plain(value.tolist())
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [plain(v) for v in value]
    return str(value)


def write_json(path: str, obj: Any) -> None:
    """``obj`` as strict JSON (:func:`plain`), written to a temporary file first and then
    moved into place: a failed write keeps an earlier file as it was."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(plain(obj), f, indent=2, ensure_ascii=False, allow_nan=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def english_texts(fields: dict) -> dict:
    """``fields`` of a manifest with the app texts in English: every note of "notes" and
    "setup_notes", "message" and "final_simulation"["note"] (a language-neutral note,
    ``backend.i18n.UiText``, renders in English; a plain text stays as it is).  A new dict;
    the other fields are the same objects."""
    out = dict(fields)
    for key in _TEXT_LISTS:
        value = out.get(key)
        if isinstance(value, (list, tuple)):
            out[key] = [in_english(n) if isinstance(n, str) else n for n in value]
    if isinstance(out.get("message"), str):
        out["message"] = in_english(out["message"])
    final = out.get("final_simulation")
    if isinstance(final, dict) and isinstance(final.get("note"), str):
        out["final_simulation"] = dict(final, note=in_english(final["note"]))
    return out


def read_manifest(run_dir: str) -> dict:
    """The ``manifest.json`` of a run folder."""
    with open(os.path.join(run_dir, MANIFEST), "r", encoding="utf-8") as f:
        return json.load(f)


def update_manifest(run_dir: str, changes: dict) -> str:
    """Rewrite the manifest of ``run_dir`` with ``changes`` (existing keys keep their place).

    A missing or unreadable manifest is started again from the folder name, with
    the reason under "record_error" (in front of a "record_error" in ``changes``).
    """
    restarted = None
    try:
        manifest = read_manifest(run_dir)
    except Exception as exc:
        restarted = f"manifest.json could not be read ({type(exc).__name__}: {exc})"
        manifest = {"run_id": os.path.basename(os.path.normpath(run_dir)), "record_error": restarted}
    manifest.update(english_texts(changes))
    if restarted and manifest.get("record_error") != restarted:
        # why the manifest was started again stays: the earlier fields are gone
        other = manifest.get("record_error")
        manifest["record_error"] = f"{restarted}; {other}" if other else restarted
    manifest["updated_utc"] = datetime.now(timezone.utc).isoformat()
    path = os.path.join(run_dir, MANIFEST)
    write_json(path, manifest)
    return path


@dataclass
class RunContext:
    """A handle to one run's directory."""

    run_id: str
    kind: str            # "simulation" | "optimization" | "multi_simulation" | "multi_optimization"
    name: str
    directory: str
    created_utc: str
    seed: Optional[int] = None
    inputs: dict = field(default_factory=dict)     # logical name -> filename
    input_hashes: dict = field(default_factory=dict)
    outputs: dict = field(default_factory=dict)    # logical name -> filename

    def path(self, *parts: str) -> str:
        """The full path of a file in the run folder (``parts`` may hold "a/b" names)."""
        pieces = [p for part in parts for p in str(part).split("/") if p]
        return os.path.join(self.directory, *pieces)

    def register_input(self, logical_name: str, filename: str) -> str:
        """Record an already-written input file and hash it."""
        full = self.path(filename)
        self.input_hashes[logical_name] = sha256_file(full)
        self.inputs[logical_name] = filename
        return full

    def register_output(self, logical_name: str, filename: str) -> str:
        """Record an already-written output file."""
        self.outputs[logical_name] = filename
        return self.path(filename)


class RunStore:
    """Creates and finalizes run directories under a base folder."""

    def __init__(self, base_dir: str) -> None:
        self.base_dir = base_dir
        os.makedirs(self.base_dir, exist_ok=True)

    def create_run(self, kind: str, name: str = "", seed: Optional[int] = None) -> RunContext:
        now = datetime.now(timezone.utc)
        stamp = now.strftime("%Y%m%d_%H%M%S_%f")[:-3]
        run_id = f"{stamp}_{safe_name(name or kind)}"
        directory = os.path.join(self.base_dir, run_id)
        os.makedirs(directory, exist_ok=True)
        return RunContext(
            run_id=run_id,
            kind=kind,
            name=name or kind,
            directory=directory,
            created_utc=now.isoformat(),
            seed=seed,
        )

    def write_manifest(
        self,
        ctx: RunContext,
        *,
        status: str,
        summary: Optional[dict] = None,
        config_meta: Optional[dict] = None,
        runtime_seconds: Optional[float] = None,
        error: Optional[str] = None,
        extra: Optional[dict] = None,
    ) -> str:
        manifest = {
            "run_id": ctx.run_id,
            "kind": ctx.kind,
            "name": ctx.name,
            "created_utc": ctx.created_utc,
            "finished_utc": datetime.now(timezone.utc).isoformat(),
            "status": status,
            "seed": ctx.seed,
            "solver": {"package": "optigeos_v2", "version": _optigeos_version()},
            "inputs": ctx.inputs,
            "input_sha256": ctx.input_hashes,
            "outputs": ctx.outputs,
            "runtime_seconds": runtime_seconds,
            "config": config_meta or {},
            "summary": summary or {},
        }
        if error:
            manifest["error"] = error
        if extra:
            # the notes in English (a technical record; english_texts)
            manifest.update(english_texts(extra))

        path = ctx.path(MANIFEST)
        write_json(path, manifest)
        return path


def record_note(error: str) -> str:
    """The run note of a run folder that could not be written completely."""
    return ui_text("The run folder could not be written completely ({error}); the result is shown but "
                   "its record is incomplete.").format(error=error)


def log_exception(exc: BaseException, where: str) -> None:
    """The traceback of ``exc`` into this thread's run log (outside a run: a logged warning)."""
    try:
        from . import run_log

        log = run_log.current_log()
        if log is not None:
            log.error(exc, where=where)
            return
        import logging

        logging.getLogger(__name__).warning("%s failed", where, exc_info=(type(exc), exc, exc.__traceback__))
    except Exception:
        pass


def log_event(message: str) -> None:
    """``message`` as an event in this thread's run log (nothing outside a run)."""
    try:
        from . import run_log

        log = run_log.current_log()
        if log is not None:
            log.event(message)
    except Exception:
        pass


class RunRecord:
    """Writes the files of one run folder; a failure is logged and kept, never raised.

    :meth:`create` makes the folder of a new run; :meth:`write` runs one writer;
    :meth:`input` / :meth:`output` write a file and register it; :meth:`manifest`,
    :meth:`failed` and :meth:`cancelled` write the manifest.  ``errors`` holds every
    failure as "<ExceptionType>: <message>"; :meth:`mark` puts the first one into a
    result (``metadata["record_error"]`` and a run note).  ``config_meta`` is the
    manifest's "config" (a dict the service may extend, or a callable giving it).
    A record without a folder (``ctx`` None: it could not be created) writes
    nothing; its error still goes into the result.
    """

    def __init__(self, ctx: Optional[RunContext], store: Optional[RunStore] = None,
                 config_meta: Union[dict, Callable[[], dict], None] = None) -> None:
        self.ctx = ctx
        self.store = store
        self.config_meta = config_meta if config_meta is not None else {}
        self.errors: list = []
        self.t0 = time.perf_counter()

    @classmethod
    def create(cls, store: Optional[RunStore], kind: str, name: str = "", seed: Optional[int] = None,
               config_meta: Union[dict, Callable[[], dict], None] = None) -> Optional["RunRecord"]:
        """The record of a new run folder in ``store`` (None without a store).

        The folder is named in this thread's run log at once and kept for
        :func:`last_run_folder`.  A folder that cannot be created (no permission, a
        path too long, a full disk) does not stop the run: the traceback goes into
        the run log and the record has no folder (:attr:`directory` None, nothing
        is written) but the error, which :meth:`mark` puts into the result.
        """
        if store is None:
            return None
        try:
            ctx = store.create_run(kind, name, seed=seed)
        except Exception as exc:
            record = cls(None, store, config_meta)
            record.errors.append(f"{type(exc).__name__}: {exc}")
            log_exception(exc, "creating the run folder")
            return record
        _thread.folder = ctx.directory
        log_event(f"run folder: {ctx.directory}")
        return cls(ctx, store, config_meta)

    @property
    def directory(self) -> Optional[str]:
        """The run folder (None: it could not be created)."""
        return self.ctx.directory if self.ctx is not None else None

    @property
    def error(self) -> Optional[str]:
        """The first failure ("<ExceptionType>: <message>"), None when everything was written."""
        return self.errors[0] if self.errors else None

    def note(self) -> Optional[str]:
        """The run note of the first failure (None when everything was written)."""
        return record_note(self.error) if self.errors else None

    def write(self, what: str, fn: Callable, *args, **kwargs) -> bool:
        """``fn(*args, **kwargs)``; on a failure log it (``what``: the file) and return False.

        Without a folder nothing runs (False; the folder's error is already kept).
        """
        if self.ctx is None:
            return False
        try:
            fn(*args, **kwargs)
            return True
        except Exception as exc:
            self.errors.append(f"{type(exc).__name__}: {exc}")
            log_exception(exc, f"writing the run folder ({what})")
            return False

    def _file(self, role: str, logical: str, filename: str, writer: Callable, *args) -> bool:
        """Write ``filename`` with ``writer(*args, path)`` and register it (``role``: "input"
        or "output")."""
        if self.ctx is None:          # no run folder: nothing is written
            return False
        path = self.ctx.path(filename)
        register = self.ctx.register_input if role == "input" else self.ctx.register_output

        def run():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:
                writer(*args, path)
            except BaseException:
                try:             # no half-written file in the folder: every file there is listed
                    os.remove(path)
                except OSError:
                    pass
                raise
            register(logical, filename)

        return self.write(filename, run)

    def input(self, logical: str, filename: str, writer: Callable, *args) -> bool:
        """Write an input with ``writer(*args, path)`` and register it with its hash."""
        return self._file("input", logical, filename, writer, *args)

    def output(self, logical: str, filename: str, writer: Callable, *args) -> bool:
        """Write an output with ``writer(*args, path)`` and register it."""
        return self._file("output", logical, filename, writer, *args)

    def json(self, logical: str, filename: str, obj: Any, *, as_input: bool = False) -> bool:
        """Write ``obj`` as JSON (:func:`write_json`; a callable: its value, made inside the
        guard) and register it."""
        def writer(path):
            write_json(path, obj() if callable(obj) else obj)

        return (self.input if as_input else self.output)(logical, filename, writer)

    def _config(self) -> dict:
        meta = self.config_meta
        try:
            return dict(meta() if callable(meta) else meta)
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}

    def manifest(self, *, status: str, summary: Optional[dict] = None,
                 runtime_seconds: Optional[float] = None, error: Optional[str] = None,
                 extra: Optional[dict] = None) -> bool:
        """Write ``manifest.json`` (with "record_error" when a file failed); False on a failure
        (and without a store or a folder)."""
        if self.store is None or self.ctx is None:
            return False
        extra = dict(extra or {})
        if self.errors:
            extra["record_error"] = self.error
            if len(self.errors) > 1:
                extra["record_errors"] = list(self.errors)
        if runtime_seconds is None:
            runtime_seconds = time.perf_counter() - self.t0
        return self.write("manifest.json", self.store.write_manifest, self.ctx, status=status,
                          summary=summary, config_meta=self._config(),
                          runtime_seconds=runtime_seconds, error=error, extra=extra)

    def failed(self, exc: BaseException, extra: Optional[dict] = None) -> None:
        """The manifest of a run that raised ``exc`` (status "failed"); never raises."""
        try:
            self.manifest(status="failed", error=f"{type(exc).__name__}: {exc}", extra=extra)
        except BaseException:
            pass

    def cancelled(self, extra: Optional[dict] = None) -> None:
        """The manifest of a run that was cancelled without a result; never raises."""
        try:
            self.manifest(status="cancelled", extra=extra)
        except BaseException:
            pass

    def mark(self, result: Any) -> None:
        """Put the first failure into ``result``: ``metadata["record_error"]`` and a run note."""
        if not self.errors or result is None:
            return
        try:
            meta = result.metadata
            if meta is None:
                result.metadata = meta = {}
            meta["record_error"] = self.error
            notes = meta.get("notes")
            if not isinstance(notes, list):
                meta["notes"] = notes = list(notes or [])
            text = self.note()
            if text not in notes:
                notes.append(text)
        except Exception:
            pass
