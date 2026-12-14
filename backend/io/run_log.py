# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""One plain-text log file per run, written for debugging.

Every calculation started in the app writes a log into ``logs/`` (next to
``runs/``; ``%LOCALAPPDATA%\\OptiGeoS\\logs`` when the app folder is not
writable; ``OPTIGEOS_LOG_DIR`` overrides both).  A log holds:

- the environment (git commit, modified files, Python and package versions);
- the project and the plants of the run;
- the exact configuration handed to the solver, with the converted SI values;
- the set-up notes (in English, whatever the app's language);
- the run folder, as soon as the run has made it;
- one line per progress event (iteration, lengths, fluid and soil readings,
  solver state);
- everything the computation printed or warned on its own thread;
- the result, the notes of the run, and the full traceback of a failure;
- a compressed snapshot of the project as it was when the run started.

Usage::

    log = RunLog.create("simulation", "BHE system 1")
    log.header(project={"name": ..., "path": ...})
    with log.capture():              # this thread's stdout/stderr, warnings, logging
        ...
    log.close("done")

Extract the project snapshot of a log (it opens in the app like any project)::

    python -m backend.io.run_log extract LOGFILE OUT.optigeos

Logging must never break a run: every public method catches its own errors and
writes them into the log instead.
"""
from __future__ import annotations

import base64
import contextlib
import dataclasses
import functools
import hashlib
import json
import logging
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import warnings
import zlib
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

import numpy as np

from ..i18n import in_english

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOG_DIR_ENV = "OPTIGEOS_LOG_DIR"
KEEP_DAYS = 30          # logs older than this are deleted at app start ...
KEEP_MIN = 20           # ... but the newest ones are always kept
MAX_ROWS = 60           # position arrays up to this many rows are written out
SNAPSHOT_BEGIN = "----- BEGIN PROJECT SNAPSHOT (json, zlib, base64) -----"
SNAPSHOT_END = "----- END PROJECT SNAPSHOT -----"
PACKAGES = ("numpy", "scipy", "shapely", "pint", "PySide6", "matplotlib", "geopandas",
            "numba", "PyYAML")

_internal = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Where logs live
# --------------------------------------------------------------------------- #
def writable(folder: str) -> bool:
    """True when ``folder`` exists (it is created if needed) and a file can be written in it."""
    try:
        os.makedirs(folder, exist_ok=True)
        probe = os.path.join(folder, f".write_test_{os.getpid()}")
        with open(probe, "w", encoding="utf-8"):
            pass
        os.remove(probe)
        return True
    except OSError:
        return False


def user_data_dir() -> str:
    """The per-user data folder (``database.connection.data_directory``, ``OPTIGEOS_DATA_DIR``)."""
    try:
        from database.connection import data_directory

        return str(data_directory())
    except Exception:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
        return os.path.join(base, "OptiGeoS")


_LOG_DIR: Optional[str] = None


def log_dir() -> str:
    """The folder for run logs: ``OPTIGEOS_LOG_DIR``, ``<app>/logs``, or the user data folder."""
    global _LOG_DIR
    override = os.environ.get(LOG_DIR_ENV)
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    if _LOG_DIR is None:
        candidates = [os.path.join(ROOT, "logs"), os.path.join(user_data_dir(), "logs"),
                      os.path.join(tempfile.gettempdir(), "OptiGeoS", "logs")]
        _LOG_DIR = next((c for c in candidates if writable(c)), candidates[-1])
    return _LOG_DIR


def prune_logs(folder: Optional[str] = None, keep_days: int = KEEP_DAYS, keep_min: int = KEEP_MIN) -> int:
    """Delete logs (and snapshots left by crashed runs) older than ``keep_days``.

    The newest ``keep_min`` files are always kept.
    """
    folder = folder or log_dir()
    try:
        files = [os.path.join(folder, f) for f in os.listdir(folder) if f.endswith((".log", ".optigeos"))]
    except OSError:
        return 0
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    cutoff = time.time() - keep_days * 86400
    removed = 0
    for path in files[keep_min:]:
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError:
            pass
    return removed


# --------------------------------------------------------------------------- #
# Environment (taken once, when the app starts: that is the code that runs)
# --------------------------------------------------------------------------- #
def _git(*args: str) -> Optional[str]:
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                             timeout=3, creationflags=flags)
        return out.stdout if out.returncode == 0 else None
    except Exception:
        return None


def _git_head() -> str:
    """Commit and branch read from .git directly (no git needed)."""
    head_file = os.path.join(ROOT, ".git", "HEAD")
    try:
        head = open(head_file, encoding="utf-8").read().strip()
    except OSError:
        return "no git checkout"
    if not head.startswith("ref:"):
        return head[:12] + " (detached)"
    ref = head[4:].strip()
    commit = None
    try:
        commit = open(os.path.join(ROOT, ".git", *ref.split("/")), encoding="utf-8").read().strip()
    except OSError:
        try:
            for line in open(os.path.join(ROOT, ".git", "packed-refs"), encoding="utf-8"):
                if line.strip().endswith(" " + ref):
                    commit = line.split()[0]
        except OSError:
            pass
    return f"{(commit or '?')[:12]} on {ref.rsplit('/', 1)[-1]}"


@functools.lru_cache(maxsize=1)
def environment() -> dict:
    """Code and runtime versions; computed on first use and then kept."""
    from importlib import metadata

    status = _git("status", "--porcelain", "--untracked-files=no")
    modified = [line[3:] for line in (status or "").splitlines() if line.strip()]
    versions = {}
    for name in PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except Exception:
            versions[name] = "-"
    try:
        from .run_store import _optigeos_version

        core = _optigeos_version()
    except Exception:
        core = "unknown"
    return {
        "app": _git_head(),
        "modified": modified if status is not None else None,
        "core": core,
        "python": f"{platform.python_version()} ({sys.executable})",
        "os": platform.platform(),
        "packages": versions,
        "app_folder": ROOT,
        "taken": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


# --------------------------------------------------------------------------- #
# Routing of a thread's console output, warnings and log records
# --------------------------------------------------------------------------- #
_routes: dict = {}                 # thread ident -> RunLog
_install_lock = threading.Lock()
_installed = False
_orig_stderr = None


def is_routed(thread_ident: Optional[int]) -> bool:
    """True while that thread's output goes into a run log."""
    return thread_ident in _routes


def current_log() -> Optional["RunLog"]:
    """The run log this thread's output goes to (None outside a run)."""
    return _routes.get(threading.get_ident())


class _Tee:
    """Stands in for sys.stdout/sys.stderr: copies a routed thread's text into its log."""

    def __init__(self, stream, label: str) -> None:
        self._stream = stream
        self._label = label

    def write(self, s):
        log = _routes.get(threading.get_ident())
        if log is not None:
            log._console(s, self._label)
        if self._stream is not None:
            try:
                return self._stream.write(s)
            except Exception:
                pass
        return len(s)

    def flush(self):
        if self._stream is not None:
            try:
                self._stream.flush()
            except Exception:
                pass

    def isatty(self):
        try:
            return bool(self._stream.isatty())
        except Exception:
            return False

    @property
    def encoding(self):
        return getattr(self._stream, "encoding", None) or "utf-8"

    def __getattr__(self, name):
        if self._stream is None:
            raise AttributeError(name)
        return getattr(self._stream, name)


class _RouteHandler(logging.Handler):
    """Root handler: log records of a routed thread go into its run log."""

    def emit(self, record):
        try:
            log = _routes.get(record.thread)
            if log is not None:
                text = record.getMessage()
                if record.exc_info:
                    text += "\n" + "".join(traceback.format_exception(*record.exc_info)).rstrip()
                log.event(f"{record.levelname} {record.name}: {text}")
                return
            # without any other handler, keep Python's default (stderr, WARNING and up)
            others = [h for h in logging.getLogger().handlers if h is not self]
            last = logging.lastResort
            if not others and last is not None and record.levelno >= last.level:
                last.handle(record)
        except Exception:
            # like every logging handler: report a bad record, never raise into the caller
            self.handleError(record)


def _install() -> None:
    global _installed, _orig_stderr
    with _install_lock:
        if _installed:
            return
        _orig_stderr = sys.stderr
        if not isinstance(sys.stdout, _Tee):
            sys.stdout = _Tee(sys.stdout, "out")
        if not isinstance(sys.stderr, _Tee):
            sys.stderr = _Tee(sys.stderr, "err")
        previous = warnings.showwarning

        def showwarning(message, category, filename, lineno, file=None, line=None):
            log = _routes.get(threading.get_ident())
            if log is None:
                return previous(message, category, filename, lineno, file, line)
            log.event(f"WARNING {category.__name__}: {message} ({filename}:{lineno})")
            stream = getattr(_orig_stderr, "write", None)
            if stream is not None:       # still on the console, but not twice in the log
                try:
                    stream(warnings.formatwarning(message, category, filename, lineno, line))
                except Exception:
                    pass

        warnings.showwarning = showwarning
        logging.getLogger().addHandler(_RouteHandler())
        _installed = True


def _reset_warning_registry() -> None:
    """Python shows a warning once per code location; reset that so every run shows its own."""
    mutated = getattr(warnings, "_filters_mutated", None)
    if mutated is not None:
        try:
            mutated()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# Formatting helpers
# --------------------------------------------------------------------------- #
def _num(v) -> str:
    if v is None:
        return "-"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not np.isfinite(f):
        return str(f)
    return f"{f:.6g}"


def _peak_line(res) -> Optional[str]:
    """The outlet of a result with peak loads (``res.peaks``, batch 13): the design min/max
    (series and peaks) and the series alone; None without peaks."""
    peaks = getattr(res, "peaks", None)
    if peaks is None:
        return None
    try:
        return (f"outlet with peaks min/max: {_num(res.min_mean_fluid_temperature)} / "
                f"{_num(res.max_mean_fluid_temperature)} C / series min/max: "
                f"{_num(res.min_outlet_series)} / {_num(res.max_outlet_series)} C "
                f"({len(peaks)} peaks)")
    except (AttributeError, TypeError, ValueError) as exc:
        return f"outlet with peaks: {type(exc).__name__}: {exc}"


def _limits_point_line(ref) -> str:
    """"Limits apply to: ..." in English (batch P1, OW-01: where T_min / T_max apply;
    ``backend.models.fluid_reference.point``)."""
    from ..models import fluid_reference

    return f"Limits apply to: {in_english(fluid_reference.point(ref))}"


def _checked_line(res) -> Optional[str]:
    """The min/max of the fluid temperature the limits apply to (batch P1), None for a
    result whose limits apply to the outlet (its outlet lines say it) or without one."""
    try:
        from ..models import fluid_reference

        ref = fluid_reference.normalise(getattr(res, "fluid_reference", None))
        if fluid_reference.is_default(ref):
            return None
        return (f"{_limits_point_line(ref)}; checked min/max: "
                f"{_num(res.min_checked_temperature)} / {_num(res.max_checked_temperature)} C")
    except (AttributeError, TypeError, ValueError) as exc:
        return f"checked temperature: {type(exc).__name__}: {exc}"


def _inlet_line(res) -> Optional[str]:
    """The inlet min/max of a result over the steps the pump runs (``res.pump_on``: every
    step with a constant flow, the pump-on steps of a variable flow); None without an inlet
    series."""
    inlet = getattr(res, "inlet_temperature", None)
    if not isinstance(inlet, np.ndarray) or not inlet.size:
        return None
    try:
        values = np.asarray(inlet, dtype=float).ravel()
        variable = getattr(res, "flow_rate", None) is not None
        on = getattr(res, "pump_on", None)
        if on is not None:
            on = np.asarray(on, dtype=bool).ravel()
            if on.size == values.size:
                values = values[on]
        label = "inlet min/max (pump on)" if variable else "inlet min/max"
        if not values.size or not np.isfinite(values).any():
            return f"{label}: - / - C"
        return f"{label}: {_num(np.nanmin(values))} / {_num(np.nanmax(values))} C"
    except (AttributeError, TypeError, ValueError) as exc:
        return f"inlet: {type(exc).__name__}: {exc}"


def _share(v) -> str:
    """A share (0..1) in % with one decimal, "-" when not known."""
    try:
        return f"{100.0 * float(v):.1f}"
    except (TypeError, ValueError):
        return "-"


def _flow_line(res) -> Optional[str]:
    """The flow of a result (``metadata["flow"]``, the soil and flow batch); None without."""
    info = (getattr(res, "metadata", None) or {}).get("flow")
    if not isinstance(info, dict):
        return None
    try:
        mode = info.get("mode")
        if mode == "variable":
            return (f"flow: variable, design {_num(info.get('design_kg_s'))} kg/s, min "
                    f"{_num(info.get('min_kg_s'))} kg/s, pump on "
                    f"{_share(info.get('pump_on_share'))} %, at min "
                    f"{_share(info.get('at_min_share'))} %, laminar "
                    f"{_share(info.get('laminar_share'))} %, classes {info.get('classes')} "
                    f"({info.get('resistance_sets')} resistance sets), "
                    f"{_num(info.get('seconds'))} s")
        line = (f"flow: {mode}" + (f" ({info.get('reason')})" if info.get("reason") else "")
                + f", design {_num(info.get('design_kg_s'))} kg/s, "
                f"{_num(info.get('per_borehole_kg_s'))} kg/s per borehole, Re per pipe "
                f"{_num(info.get('re_design'))}" + (" (laminar)" if info.get("laminar") else ""))
        if info.get("final_check"):        # an optimization: the flow of its final check
            line += f", final check {info.get('final_check')}"
        return line
    except (AttributeError, TypeError, ValueError) as exc:
        return f"flow: {type(exc).__name__}: {exc}"


def _sha(arr: np.ndarray) -> str:
    try:
        return hashlib.sha256(np.ascontiguousarray(arr).tobytes()).hexdigest()[:12]
    except Exception:
        return "-"


def _is_geometry(v) -> bool:
    return hasattr(v, "geom_type") and hasattr(v, "bounds") and hasattr(v, "wkt")


_MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _profile_hours(size: int):
    """Hours per value of a load profile of ``size`` values (one year or whole years), or None."""
    from ..models.timestep import guess_resolution

    found = guess_resolution(size)
    return None if found is None else found[0]


def _array_lines(a: np.ndarray, indent: str, key: str = "") -> list:
    a = np.asarray(a)
    head = f"array {a.shape} {a.dtype}"
    if a.size == 0:
        return [head + " (empty)"]
    if not np.issubdtype(a.dtype, np.number):
        return [head + f" first {a.ravel()[:6].tolist()}"]
    f = a.astype(float)
    finite = np.isfinite(f)
    fin = f[finite]
    n_nan = int(np.isnan(f).sum())
    n_inf = int(f.size - fin.size - n_nan)
    if not fin.size:
        stats = "no finite values"
    elif a.ndim == 2 and a.shape[1] == 2:          # coordinates: the extent per axis
        xs, ys = f[:, 0][finite[:, 0]], f[:, 1][finite[:, 1]]
        stats = (f"x {_num(xs.min()) if xs.size else '-'}..{_num(xs.max()) if xs.size else '-'} "
                 f"y {_num(ys.min()) if ys.size else '-'}..{_num(ys.max()) if ys.size else '-'}")
    else:
        stats = (f"min {_num(fin.min())} max {_num(fin.max())} mean {_num(fin.mean())} "
                 f"sum {_num(fin.sum())}")
    bad = ", ".join(x for x in (f"NaN {n_nan}" if n_nan else "", f"inf {n_inf}" if n_inf else "") if x)
    out = [f"{head}  {stats}  nonzero {int(np.count_nonzero(fin))}"
           + (f"  NON-FINITE: {bad}" if bad else "") + f"  sha256 {_sha(a)}"]
    if a.ndim == 2 and a.shape[1] == 2:            # positions: write them out
        rows = a if a.shape[0] <= MAX_ROWS else a[:10]
        for i, (x, y) in enumerate(rows):
            out.append(f"{indent}  [{i:3d}] {x:11.3f} {y:11.3f}")
        if a.shape[0] > MAX_ROWS:
            out.append(f"{indent}  ... {a.shape[0] - 10} more rows")
        if a.shape[0] > 1 and np.isfinite(f).all():
            try:
                from scipy.spatial import cKDTree

                dist, _ = cKDTree(f).query(f, k=2)
                out.append(f"{indent}  closest pair {_num(dist[:, 1].min())} m")
            except Exception:
                pass
    elif a.ndim == 1:
        nonzero = np.flatnonzero(np.where(finite, f, 0.0))
        out.append(f"{indent}  first {[float(_num(x)) if np.isfinite(x) else str(x) for x in f[:6]]}"
                   + (f", first nonzero at {int(nonzero[0])}" if nonzero.size else ""))
        if a.size % 8760 == 0 and a.size >= 8760:   # hourly load: heating/cooling energy, months
            year = f[:8760]
            ok = np.isfinite(year)
            clean = np.where(ok, year, 0.0)
            pos, neg = clean[clean > 0].sum(), clean[clean < 0].sum()
            starts = np.cumsum([0, 744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720])
            months = np.add.reduceat(clean, starts)
            if ok.any():
                hours = np.flatnonzero(ok)
                peaks = (f"min at hour {int(hours[np.argmin(year[ok])])}, "
                         f"max at hour {int(hours[np.argmax(year[ok])])}")
            else:
                peaks = "no finite hours"
            out.append(f"{indent}  first year: sum of positive values {_num(pos)}, of negative values "
                       f"{_num(neg)}; {peaks}" + ("" if ok.all() else f"; {int((~ok).sum())} hours not finite (left out)"))
            out.append(f"{indent}  monthly sums {[float(_num(m)) for m in months]}")
        elif key == "demand_w" and _profile_hours(a.size) in (24, 730):
            # a daily or monthly load profile [W]: energy [Wh] of the first year, per month
            hours = _profile_hours(a.size)
            per_year = 8760 // hours
            year = f[:per_year]
            ok = np.isfinite(year)
            energy = np.where(ok, year, 0.0) * hours
            pos, neg = energy[energy > 0].sum(), energy[energy < 0].sum()
            if hours == 24:
                months = np.add.reduceat(energy, np.cumsum((0,) + _MONTH_DAYS[:-1]))
                unit = "day"
            else:
                months = energy
                unit = "month"
            out.append(f"{indent}  {'daily' if hours == 24 else 'monthly'} values ({hours} h each), "
                       f"{a.size // per_year} year(s); first year in Wh: positive {_num(pos)}, negative "
                       f"{_num(neg)}" + (f"; min at {unit} {int(np.argmin(np.where(ok, year, np.inf)))}, "
                                         f"max at {unit} {int(np.argmax(np.where(ok, year, -np.inf)))}"
                                         if ok.any() else ""))
            out.append(f"{indent}  monthly energy [Wh] {[float(_num(m)) for m in months]}")
    return out


def _geometry_lines(g) -> list:
    try:
        from shapely import wkt as _wkt

        parts = len(getattr(g, "geoms", [g]))
        coords = 0
        for p in getattr(g, "geoms", [g]):
            ext = getattr(p, "exterior", None)
            coords += len(ext.coords) if ext is not None else len(getattr(p, "coords", []))
            coords += sum(len(r.coords) for r in getattr(p, "interiors", []))
        line = (f"{g.geom_type}, {parts} part(s), {coords} coords, area {_num(g.area)}, "
                f"bounds {[float(_num(b)) for b in g.bounds]}, valid {g.is_valid}")
        out = [line]
        if coords <= 200:
            out.append("  " + _wkt.dumps(g, rounding_precision=3))
        return out
    except Exception as exc:
        return [f"{type(g).__name__} ({exc})"]


def dump(obj: Any, indent: str = "", skip: Iterable[str] = ()) -> list:
    """Readable lines for a config value: dataclasses, dicts, arrays, geometries, scalars."""
    skip = set(skip)
    lines: list = []

    def scalar(v):
        if isinstance(v, (np.generic,)):
            v = v.item()
        return repr(v)          # floats: shortest exact form (inputs must not be rounded)

    def walk(key: str, v, ind: str):
        label = f"{ind}{key}: " if key else ind
        if v is None or isinstance(v, (str, int, float, bool, np.generic)):
            lines.append(label + scalar(v))
        elif isinstance(v, np.ndarray):
            arr = _array_lines(v, ind, key)
            lines.append(label + arr[0])
            lines.extend(arr[1:])
        elif _is_geometry(v):
            geo = _geometry_lines(v)
            lines.append(label + geo[0])
            lines.extend(ind + x for x in geo[1:])
        elif dataclasses.is_dataclass(v) and not isinstance(v, type):
            lines.append(label + type(v).__name__)
            for f in dataclasses.fields(v):
                if f.name in skip:
                    lines.append(f"{ind}  {f.name}: (below)")
                    continue
                walk(f.name, getattr(v, f.name), ind + "  ")
        elif isinstance(v, dict):
            if not v:
                lines.append(label + "{}")
                return
            child = ind + "  " if key else ind
            if key:
                lines.append(f"{ind}{key}:")
            for k, item in v.items():
                if str(k) in skip:
                    lines.append(f"{child}{k}: (below)")
                    continue
                walk(str(k), item, child)
        elif isinstance(v, (list, tuple)):
            flat = all(x is None or isinstance(x, (str, int, float, bool, np.generic)) for x in v)
            if flat and len(v) <= 12:
                lines.append(label + "[" + ", ".join(scalar(x) for x in v) + "]")
            elif flat and all(isinstance(x, (int, float, np.generic)) for x in v):
                arr = _array_lines(np.asarray(v, float), ind)
                lines.append(label + "list " + arr[0])
                lines.extend(arr[1:])
            elif flat:
                lines.append(label + f"{len(v)} items: " + ", ".join(scalar(x) for x in v[:12]) + ", ...")
            else:
                lines.append(label + f"{len(v)} items")
                for i, item in enumerate(v):
                    walk(f"[{i}]", item, ind + "  ")
        else:
            lines.append(label + f"{type(v).__name__}: {str(v)[:200]}")

    walk("", obj, indent)
    return lines


def _plain(v):
    """JSON-friendly copy of small values (progress dicts, metadata)."""
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, np.ndarray):
        return v.tolist() if v.size <= 12 else f"array{v.shape}"
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def _safe(method):
    """A log method that writes its own failure into the log instead of raising."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except Exception:
            try:
                self._write(f"[log error in {method.__name__}]\n{traceback.format_exc()}")
            except Exception:
                pass
            return None

    return wrapper


# --------------------------------------------------------------------------- #
# The log
# --------------------------------------------------------------------------- #
class RunLog:
    """One run's log file.  Thread-safe; all methods are no-ops after :meth:`close`."""

    def __init__(self, path: str, kind: str, name: str = "") -> None:
        self.path = path
        self.kind = kind
        self.name = name
        self.status: Optional[str] = None
        self.closed = False
        self.system_labels: list = []
        self._lock = threading.RLock()
        self._t0 = time.perf_counter()
        self._partial: dict = {}
        self._snapshot: Optional[bytes] = None
        self._sidecar: Optional[str] = None
        self._f = open(path, "x", encoding="utf-8", newline="\n", buffering=1)

    # --- creation -----------------------------------------------------------
    @classmethod
    def create(cls, kind: str, name: str = "", folder: Optional[str] = None) -> "RunLog":
        folder = folder or log_dir()
        os.makedirs(folder, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in (name or "")).strip("-")
        base = f"{stamp}_{kind}" + (f"_{safe[:40]}" if safe else "")
        n = 1
        while True:
            path = os.path.join(folder, base + (f"_{n}" if n > 1 else "") + ".log")
            try:
                log = cls(path, kind, name)
                break
            except FileExistsError:
                n += 1
        now = datetime.now().astimezone()
        log._write(f"OptiGeoS run log: {kind}" + (f" - {name}" if name else "") + "\n")
        log._write(f"started {now.isoformat(timespec='seconds')} "
                   f"(UTC {now.astimezone(timezone.utc).isoformat(timespec='seconds')})\n")
        return log

    # --- low level ----------------------------------------------------------
    def _write(self, text: str) -> None:
        with self._lock:
            if not self.closed:
                self._f.write(text)

    def _stamp(self) -> str:
        return f"[{datetime.now().strftime('%H:%M:%S')} +{time.perf_counter() - self._t0:7.1f} s]"

    def _console(self, s: str, label: str) -> None:
        """Text a routed thread wrote to stdout/stderr; written line by line."""
        try:
            with self._lock:
                buf = self._partial.get(label, "") + s
                *done, rest = buf.split("\n")
                self._partial[label] = rest
                for line in done:
                    self._write(f"{self._stamp()} {label}| {line.rstrip()}\n")
        except Exception:
            pass

    def _flush_console(self) -> None:
        with self._lock:
            for label, rest in list(self._partial.items()):
                if rest.strip():
                    self._write(f"{self._stamp()} {label}| {rest.rstrip()}\n")
            self._partial.clear()

    # --- sections -----------------------------------------------------------
    @_safe
    def section(self, title: str) -> None:
        self._write(f"\n== {title} ==\n")

    @_safe
    def event(self, message: str) -> None:
        text = str(message).rstrip().replace("\n", "\n" + " " * 4)
        self._write(f"{self._stamp()} {text}\n")

    @_safe
    def lines(self, lines: Iterable[str]) -> None:
        self._write("".join(f"{line}\n" for line in lines))

    @_safe
    def header(self, project: Optional[dict] = None, plants: Optional[list] = None,
               extra: Optional[dict] = None) -> None:
        """Environment, project and plants of the run."""
        env = environment()
        self.section("Environment")
        mod = env["modified"]
        out = [f"app: {env['app']}"
               + ("" if mod is None else (", no uncommitted changes" if not mod
                                          else f", {len(mod)} modified file(s)")),
               ]
        out += [f"  modified: {m}" for m in (mod or [])[:25]]
        if mod and len(mod) > 25:
            out.append(f"  ... {len(mod) - 25} more")
        out += [f"core: {env['core']}", f"python: {env['python']}", f"os: {env['os']}",
                "packages: " + ", ".join(f"{k} {v}" for k, v in env["packages"].items()),
                f"app folder: {env['app_folder']}", f"code state taken: {env['taken']}"]
        for k, v in (extra or {}).items():
            out.append(f"{k}: {v}")
        self.lines(out)
        if project:
            self.section("Project")
            self.lines(dump(project))
        if plants:
            self.section("BHE systems in this run")
            self.lines(dump(plants))

    @_safe
    def notes(self, title: str, notes: Optional[Iterable[str]]) -> None:
        """The notes in English (a technical record, batch T3): a language-neutral note
        (``backend.i18n.UiText``) renders in English, a plain text stays as it is."""
        notes = list(notes or [])
        self.section(f"{title} ({len(notes)})")
        self.lines([f"- {in_english(n)}" for n in notes] or ["(none)"])

    @_safe
    def config(self, cfg: Any) -> None:
        """The configuration handed to the solver, plus the SI values it is converted to.

        A final simulation (``FinalSimulationRequest``) writes what it simulates
        first, then the simulation's own configuration.
        """
        if callable(getattr(cfg, "simulation_config", None)):
            self._final_request(cfg)
            try:
                cfg = cfg.simulation_config()
            except Exception as exc:
                self.lines([f"(simulation configuration not available: {type(exc).__name__}: {exc})"])
                return
        self.section(f"Configuration ({type(cfg).__name__})")
        systems = getattr(cfg, "systems", None)
        if systems:
            self.system_labels = [f"{getattr(s, 'name', '?')} ({getattr(s, 'role', '?')})" for s in systems]
        skip = ("systems", "metadata") if systems else ("metadata",)
        self.lines(dump(cfg, skip=skip))
        if not systems and hasattr(cfg, "fluid_reference"):
            # where T_min / T_max apply (batch P1, OW-01)
            self.lines([f"  {_limits_point_line(cfg.fluid_reference)}"])
        for prop in ("kind", "n_boreholes", "start_year", "years", "end_year"):
            if prop in {f.name for f in dataclasses.fields(cfg)}:
                continue
            try:
                self.lines([f"  {prop} (derived): {_num(getattr(cfg, prop))}"])
            except Exception:
                pass
        try:
            self.lines([f"  demand steps (derived): {len(cfg.build_full_demand())}"])
        except Exception:
            pass
        try:       # the step the run is calculated at: the coarser of setting and profile
            if systems:
                line = (f"  time step (derived): {_num(cfg.step_hours)} h for every BHE system; "
                        + ", ".join(
                            f"{getattr(s, 'name', '?')}: setting {_num(s.setting_hours)} h, "
                            f"profile {_num(s.profile_resolution()[0])} h per value, own step "
                            f"{_num(s.step_hours)} h"
                            for s in systems))
            else:
                line = (f"  time step (derived): {_num(cfg.step_hours)} h (setting {_num(cfg.setting_hours)} h, "
                        f"profile {_num(cfg.profile_resolution()[0])} h per value)")
            self.lines([line])
        except Exception:
            pass
        meta = dict(getattr(cfg, "metadata", None) or {})
        meta.pop("notes", None)            # printed as set-up notes
        meta.pop("systems", None)          # duplicates the systems below
        if meta:
            self.lines(["  metadata:"] + dump(meta, indent="    "))
        if systems:
            for s in systems:
                self.section(f"System {getattr(s, 'index', '?')}: {getattr(s, 'name', '')} "
                             f"({getattr(s, 'role', '?')})")
                params = dict(getattr(s, "parameters", None) or {})
                if getattr(cfg, "soil", None) is not None and "soil" in params:
                    params["soil"] = "(replaced by the shared soil above)"
                self.lines(dump(s, skip=("parameters",)))
                if hasattr(s, "fluid_reference"):
                    # where its T_min / T_max apply (batch P1, OW-01)
                    self.lines([f"  {_limits_point_line(s.fluid_reference)}"])
                self.lines(["  parameters:"] + dump(params, indent="    "))
        self._flat(cfg)

    def _final_request(self, request) -> None:
        """What a final-simulation job simulates: the final design of a finished optimization."""
        self.section("Final simulation")
        positions = np.asarray(getattr(request, "positions", np.zeros((0, 2))), dtype=float)
        self.lines([
            "the final layout of an optimization, simulated as a job of its own",
            f"optimization log: {getattr(request, 'optimization_log', None) or '-'}",
            f"optimization run folder: {getattr(request, 'run_dir', None) or '-'}",
            f"model: {getattr(request, 'model', '?')}",
            f"design: {len(positions)} x {_num(getattr(request, 'length', None))} m",
        ])
        self.lines(["positions:"] + dump(positions, indent="  "))

    def _flat(self, cfg) -> None:
        """SI values as the core sees them (shows unit mistakes)."""
        try:
            from ..adapters import params_builder

            systems = getattr(cfg, "systems", None)
            if systems:
                from ..services.multi_system_service import _flat_of, run_soil_depths

                depths = run_soil_depths(cfg)  # each system's own soil during the run
                flats = [(f"system {s.index}", _flat_of(s, cfg, d))
                         for s, d in zip(systems, depths)]
            else:
                flats = [("", params_builder.flatten_parameters(cfg.parameters))]
        except Exception as exc:
            self.lines([f"(SI values not available: {type(exc).__name__}: {exc})"])
            return
        for label, flat in flats:
            self.section("SI values" + (f", {label}" if label else ""))
            out = []
            for k, v in flat.items():
                if isinstance(v, np.ndarray):
                    v = np.round(v.astype(float), 9).tolist() if v.size <= 6 else f"array{v.shape}"
                elif isinstance(v, (float, np.floating)):
                    v = repr(float(v))
                out.append(f"  {k} = {v}")
            self.lines(out)

    @_safe
    def progress(self, p: Any) -> None:
        """One line per progress event."""
        if hasattr(p, "stage"):
            self.event(f"{p.stage:<11} {100 * float(p.fraction):5.1f} %  {p.message}")
            return
        parts = [f"it {getattr(p, 'iteration', '?'):>3}"]
        if getattr(p, "phase", None) == "length_correction":
            # an evaluation of the length correction after the optimizer (not an iterate)
            parts[0] = "corr " + parts[0]
        systems = getattr(p, "systems", None) or []
        if not systems:      # a joint run's top-level values repeat its first optimized plant
            parts.append(f"L {_num(getattr(p, 'length', None))} m")
            if getattr(p, "t_out_min", None) is not None or getattr(p, "t_out_max", None) is not None:
                parts.append(f"T {_num(p.t_out_min)}..{_num(p.t_out_max)} C")
            if getattr(p, "soil_dt", None) is not None:
                parts.append(f"soil {_num(p.soil_dt)} K")
        for i, s in enumerate(systems):
            label = self.system_labels[i] if i < len(self.system_labels) else f"system {i + 1}"
            parts.append(f"| {label}: L {_num(s.get('length'))} T {_num(s.get('t_out_min'))}.."
                         f"{_num(s.get('t_out_max'))} soil {_num(s.get('soil_dt'))}")
        if getattr(p, "hull_dt", None) is not None:
            parts.append(f"| hull {_num(p.hull_dt)} K")
        change = getattr(p, "change", None)
        if change:      # since the previous accepted iterate (convergence thresholds)
            parts.append(f"| dL {_num(change.get('length'))} m"
                         + (f" dp {_num(change.get('position'))} m"
                            if change.get("position") is not None else ""))
        solver = getattr(p, "solver", None)
        if solver:
            parts.append("| " + " ".join(f"{k} {_num(v)}" for k, v in solver.items()))
        self.event("  ".join(parts))

    @_safe
    def result(self, res: Any) -> None:
        """Summary of a SimulationResult, MultiSimulationResult, OptimizationResult or
        FinalSimulationResult."""
        self.section("Result")
        if res is None:
            self.lines(["(no result)"])
            return
        from ..models.results import FinalSimulationResult

        if isinstance(res, FinalSimulationResult):
            self.lines([f"type: {type(res).__name__}", f"status: {res.status}",
                        f"runtime_seconds: {_num(res.runtime_seconds)}",
                        f"optimization run folder: {res.run_dir or '-'}"]
                       + ([f"note: {res.note}"] if res.note else []))
            self.section("Final simulation")
            if res.simulation is not None:
                self._simulation(res.simulation)
            else:
                self.lines([f"(no simulation: {res.status})"])
            self._recheck(res)
            return
        out = [f"type: {type(res).__name__}"]
        for k in ("success", "message", "n_iterations", "optimal_length", "n_boreholes", "length",
                  "years", "start_year", "runtime_seconds", "run_dir"):
            if hasattr(res, k):
                v = getattr(res, k)
                out.append(f"{k}: {repr(float(v)) if isinstance(v, (float, np.floating)) else v}")
        for k in ("min_mean_fluid_temperature", "max_mean_fluid_temperature"):
            try:
                out.append(f"outlet {k[:3]}: {_num(getattr(res, k))} C")
            except Exception:
                pass
        peak_line = _peak_line(res)
        if peak_line:
            out.append(peak_line)
        inlet_line = _inlet_line(res)
        if inlet_line:
            out.append(inlet_line)
        checked_line = _checked_line(res)
        if checked_line:
            out.append(checked_line)
        flow_line = _flow_line(res)
        if flow_line:
            out.append(flow_line)
        hist = getattr(res, "length_history", None)
        if isinstance(hist, np.ndarray) and hist.size:
            out.append(f"length history: {hist.size} entries, first {_num(hist[0])}, last {_num(hist[-1])}")
        raw = getattr(res, "raw_result", None)
        if raw is not None:
            fields = {k: _plain(getattr(raw, k, None)) for k in
                      ("status", "nit", "nfev", "constr_violation", "optimality", "execution_time", "message")}
            out.append("solver: " + ", ".join(f"{k} {_num(v) if isinstance(v, float) else v}"
                                              for k, v in fields.items() if v is not None))
        soil = getattr(res, "soil_field", None) or getattr(res, "final_soil_field", None)
        if soil is not None:
            try:
                grid = np.asarray(soil.temp_grid, float)
                base = float(soil.t_soil_base)
                out.append(f"soil field: grid {grid.shape}, {int(np.isfinite(grid).sum())} points "
                           f"in the map, base {_num(base)}, "
                           f"max |dT| {_num(np.nanmax(np.abs(grid - base)))} K")
            except Exception:
                out.append("soil field: present")
        self.lines(out)
        meta = dict(getattr(res, "metadata", None) or {})
        notes = meta.pop("notes", None)
        sim = meta.pop("simulation", None)
        systems = meta.pop("systems", None)
        if meta:
            self.lines(["metadata:"] + dump(_plain_meta(meta), indent="  "))
        if systems:
            self.section("Result per system")
            for s in systems:
                s = dict(s)
                pos = s.pop("positions", None)
                self.lines([", ".join(f"{k} {_num(v) if isinstance(v, float) else v}" for k, v in s.items())])
                if pos is not None:
                    self.lines(dump(np.asarray(pos, float), indent="  "))
        pos = getattr(res, "optimal_positions", None)
        if pos is not None and not systems:
            self.lines(["optimal positions:"] + dump(np.asarray(pos, float), indent="  "))
        if getattr(res, "systems", None) and getattr(res, "indices", None):
            self._plants(res)
        if sim is not None:
            self.section("Final simulation")
            if getattr(sim, "indices", None) is not None:
                self._plants(sim)
            else:
                self._simulation(sim)
        if notes is not None:
            self.notes("Run notes", notes)

    def _simulation(self, sim) -> None:
        """The simulation of a single plant's final design."""
        out = [f"{sim.n_boreholes} x {_num(sim.length)} m, {sim.years} years, "
               f"step {_num(sim.step_hours)} h, runtime {_num(sim.runtime_seconds)} s"]
        try:
            out.append(f"outlet min/max: {_num(sim.min_mean_fluid_temperature)} / "
                       f"{_num(sim.max_mean_fluid_temperature)} C")
        except Exception:
            pass
        inlet_line = _inlet_line(sim)
        if inlet_line:
            out.append(inlet_line)
        checked_line = _checked_line(sim)
        if checked_line:
            out.append(checked_line)
        peak_line = _peak_line(sim)
        if peak_line:
            out.append(peak_line)
        flow_line = _flow_line(sim)
        if flow_line:
            out.append(flow_line)
        soil = getattr(sim, "soil_field", None)
        if soil is not None:
            try:
                grid = np.asarray(soil.temp_grid, float)
                out.append(f"soil field: grid {grid.shape}, {int(np.isfinite(grid).sum())} points "
                           f"in the map, base {_num(float(soil.t_soil_base))}, "
                           f"max |dT| {_num(np.nanmax(np.abs(grid - float(soil.t_soil_base))))} K")
            except Exception:
                out.append("soil field: present")
        self.lines(out)

    def _recheck(self, res) -> None:
        """A final simulation's limit check and its record in the optimization's run folder."""
        verdict = getattr(res, "verdict", None)
        self.section("Limits checked again with the simulated outlet and soil")
        if verdict is None:
            self.lines(["(not checked: the optimization result is not known to this job)"])
        else:
            violations = verdict.get("violations") or []
            out = [f"success: {verdict.get('success')}", f"message: {verdict.get('message')}",
                   "final readings: " + (", ".join(f"{k} {_num(v)}" for k, v in
                                                   (verdict.get("final_readings") or {}).items()) or "-"),
                   f"violations: {len(violations)}"]
            out += ["  " + ", ".join(f"{k} {_num(v) if isinstance(v, float) else v}" for k, v in d.items())
                    for d in violations]
            self.lines(out)
        files = getattr(res, "files", None) or []
        if not getattr(res, "run_dir", None):
            record = ["run folder: none (no run folder)"]
        else:
            manifest = ("manifest.json updated" if getattr(res, "manifest_updated", False) else
                        f"manifest.json not updated ({getattr(res, 'manifest_error', None) or 'not written'})")
            record = [f"run folder: {len(files)} file(s) in final_simulation/, {manifest}"]
        record += [f"  {f}" for f in files]
        if getattr(res, "record_error", None):
            record.append(f"record error: {res.record_error}")
        self.lines(record)

    def _plants(self, res) -> None:
        out = []
        boundary = (getattr(res, "metadata", None) or {}).get("boundary")
        for i, n, r in zip(res.indices, res.names, res.systems):
            try:
                tmin, tmax = r.min_mean_fluid_temperature, r.max_mean_fluid_temperature
            except Exception:
                tmin = tmax = None
            out.append(f"{n} (system {i}): {r.n_boreholes} x {_num(r.length)} m, outlet "
                       f"{_num(tmin)}..{_num(tmax)} C, window {(r.metadata or {}).get('window')}")
            checked_line = _checked_line(r)
            if checked_line:
                out.append(f"  {checked_line}")
            peak_line = _peak_line(r)
            if peak_line:
                out.append(f"  {peak_line}")
            flow_line = _flow_line(r)
            if flow_line:
                out.append(f"  {flow_line}")
                inlet_line = _inlet_line(r) if getattr(r, "flow_rate", None) is not None else None
                if inlet_line:
                    out.append(f"  {inlet_line}")
        if boundary:
            out.append("soil dT at the boundaries: " + ", ".join(f"{k} {_num(v)}" for k, v in boundary.items()))
        self.lines(out)

    @_safe
    def error(self, exc: Optional[BaseException] = None, where: str = "run") -> None:
        """The full traceback (with the chain of causes)."""
        self.section(f"Error during {where}")
        if exc is None:
            text = traceback.format_exc()
        else:
            text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self._write(text.rstrip() + "\n")

    @_safe
    def set_snapshot(self, project: Any) -> None:
        """Keep a copy of the project state; written at the end of the log.

        Until the log is closed, the same state also sits next to it as a project
        file (``<log name>.optigeos``), so a crash or a killed app keeps it.
        """
        raw = json.dumps(project, ensure_ascii=False, default=str).encode("utf-8")
        self._snapshot = zlib.compress(raw, 6)
        sidecar = os.path.splitext(self.path)[0] + ".optigeos"
        with open(sidecar, "wb") as f:
            f.write(raw)
        self._sidecar = sidecar
        self.lines([f"(project snapshot: {os.path.basename(sidecar)} until the run ends, "
                    f"then at the end of this log)"])

    # --- capture ------------------------------------------------------------
    @contextlib.contextmanager
    def capture(self):
        """Route this thread's stdout/stderr, warnings and log records into the log."""
        try:
            _install()
            _reset_warning_registry()
        except Exception:
            self.error(where="log set-up")
        ident = threading.get_ident()
        previous = _routes.get(ident)
        _routes[ident] = self
        try:
            yield self
        finally:
            if previous is None:
                _routes.pop(ident, None)
            else:
                _routes[ident] = previous
            try:
                self._flush_console()
            except Exception:
                pass

    # --- end ------------------------------------------------------------------
    @_safe
    def close(self, status: str, *, timeout: Optional[float] = None, **info) -> bool:
        """Write the End section (``status`` and ``info``) and close the file; later calls do nothing.

        ``timeout`` [s]: wait at most this long for a write of another thread (at
        interpreter exit); returns False when the log was not closed in that time.
        """
        # one locked block: an event() from another thread (cancel) lands before End or not at all
        if not self._lock.acquire(timeout=-1 if timeout is None else max(0.0, float(timeout))):
            return False
        try:
            if self.closed:
                return True
            try:
                self._flush_console()
                self.status = status
                self.section("End")
                lines = [f"status: {status}", f"elapsed: {time.perf_counter() - self._t0:.1f} s",
                         f"finished: {datetime.now().astimezone().isoformat(timespec='seconds')}"]
                lines += [f"{k}: {v}" for k, v in info.items() if v is not None]
                self.lines(lines)
                if self._snapshot is not None:
                    b64 = base64.b64encode(self._snapshot).decode("ascii")
                    self._write(f"\nProject snapshot at the start of the run ({len(self._snapshot)} bytes "
                                f"compressed). Extract with:\n"
                                f"  python -m backend.io.run_log extract \"{os.path.basename(self.path)}\" "
                                f"OUT.optigeos\n")
                    self._write(SNAPSHOT_BEGIN + "\n")
                    self._write("".join(b64[i:i + 76] + "\n" for i in range(0, len(b64), 76)))
                    self._write(SNAPSHOT_END + "\n")
                    if self._sidecar:
                        try:
                            os.remove(self._sidecar)
                        except OSError:
                            pass
            finally:
                self.closed = True
                try:
                    self._f.close()
                except Exception:
                    pass
        finally:
            self._lock.release()
        return True

    def __del__(self):
        try:
            if not self.closed:
                self._f.close()
        except Exception:
            pass


def _plain_meta(meta: dict) -> dict:
    out = {}
    for k, v in meta.items():
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            out[k] = type(v).__name__
        elif isinstance(v, np.ndarray) and v.size > 12:
            out[k] = v
        else:
            out[k] = _plain(v)
    return out


# --------------------------------------------------------------------------- #
# Snapshot extraction
# --------------------------------------------------------------------------- #
def read_snapshot(log_path: str) -> dict:
    """The project snapshot stored at the end of a log."""
    text = open(log_path, encoding="utf-8").read()
    try:
        body = text.split(SNAPSHOT_BEGIN, 1)[1].split(SNAPSHOT_END, 1)[0]
    except IndexError:
        raise ValueError(f"no project snapshot in {log_path}") from None
    return json.loads(zlib.decompress(base64.b64decode("".join(body.split()))).decode("utf-8"))


def _main(argv: list) -> int:
    if len(argv) != 3 or argv[0] != "extract":
        print("usage: python -m backend.io.run_log extract LOGFILE OUT.optigeos")
        return 2
    project = read_snapshot(argv[1])
    with open(argv[2], "w", encoding="utf-8") as f:
        json.dump(project, f, indent=2, ensure_ascii=False)
    print(f"project written: {argv[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
