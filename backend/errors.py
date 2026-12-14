# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Errors for users: one place where any exception becomes a plain message (batch P1, PE-01).

A run, a set-up or a file operation can fail anywhere: in the services, in the vendored
core (``optigeos_v2``), in numpy / scipy.  The windows must not show the raw exception
("RuntimeError: length search: the model gives non-finite T at L = 50.000 m"): engineers
need to know what happened, which input it concerns and what to check.  :func:`explain`
turns any exception into an :class:`ErrorReport`: a code, a short title, the message, a
"Please check" hint and the technical text (type, message, traceback) for "Show details"
and the run log.

The backend raises the classes below where it knows the cause (they carry their own
message and hint); everything else is mapped by the rules of :func:`explain`.

Codes: ``E-INP`` (an input is not valid), ``E-NUM`` (the model produced invalid numbers or
cannot solve the case), ``E-LAY`` (the layout or the limits cannot be met), ``E-INT`` (an
internal error), ``E-MEM`` (not enough memory) and ``E-IO`` (a file could not be read or
written).  The windows show a code next to the message (runs list) and the run log records
it; treat it as an opaque short string.

Every text goes through :func:`backend.i18n.ui_text` (context "Backend"), so the message is
a :class:`~backend.i18n.UiText` (translatable, language-neutral when stored).  This module
is cheap to import (no numpy at import time, no Qt): the GUI uses it too.
"""
from __future__ import annotations

import math
import sys
import traceback
from dataclasses import dataclass
from typing import Optional

from .i18n import UiText, ui_text

INPUT = "E-INP"
NUMERICS = "E-NUM"
LAYOUT = "E-LAY"
INTERNAL = "E-INT"
MEMORY = "E-MEM"
FILE = "E-IO"

# message parts of the non-finite family (rule 4) and of the borehole-resistance geometry of
# optigeos_v2/src/bhe_resistances.py (rule 7)
_NON_FINITE_PARTS = ("infs or nans", "non-finite", "re-derived ga table", "march residual",
                     "gv_self")
_GEOMETRY_PARTS = ("sticks out of the borehole", "stick out of the borehole", "pipes overlap",
                   "overlap: d =", "pipe resistance exceeds", "r_p too large",
                   "r_p is too large", "rb <= r_p", "xi=")
# the cancel exceptions of the services and the core: (module below the package, class)
_CANCELS = (("services.simulation_service", "SimulationCancelled"),
            ("services.flow_control", "FlowCancelled"),
            ("services.final_check", "CorrectionCancelled"))
_PACKAGE = __name__.rsplit(".", 1)[0]


class UserError(Exception):
    """An error with a plain message for engineers.

    ``message`` (UiText): what happened and which input it concerns; ``check`` (UiText or
    None): what to check ("Please check: ..."); ``details``: technical text for "Show
    details" and the run log (e.g. the core's own message).  ``str(exc)`` is the message.
    """

    code = INTERNAL

    def __init__(self, message, check=None, *, details: str = "", code: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.check = check
        self.details = str(details or "")
        if code is not None:
            self.code = str(code)


class InputError(UserError, ValueError):
    """An input is not valid (E-INP); a ValueError, so older ``except ValueError`` still apply."""

    code = INPUT


class ModelNumericsError(UserError, ArithmeticError):
    """The model produced invalid numbers (NaN / inf) or cannot solve the case (E-NUM)."""

    code = NUMERICS


class LayoutError(UserError, ValueError):
    """The layout or the limits cannot be met with these inputs (E-LAY)."""

    code = LAYOUT


class InternalError(UserError, RuntimeError):
    """An internal error (E-INT): a state the program should never reach."""

    code = INTERNAL


@dataclass
class ErrorReport:
    """What a window shows of an error: ``code``, ``title`` (short), ``message`` (what
    happened), ``check`` (what to check, or None) and ``technical`` (type, message and
    traceback: "Show details" and the run log only)."""

    code: str
    title: str
    message: str
    check: Optional[str]
    technical: str

    def text(self) -> str:
        """The main text of a message box: the message and, when there is one, the hint
        ("Please check: ...") after a blank line.  A UiText when the parts are."""
        if not self.check:
            return self.message
        return self.message + "\n\n" + ui_text("Please check: {check}").format(check=self.check)


def title_of(code: str) -> str:
    """The short title of an error ``code`` (in the app language)."""
    if code == INPUT:
        return ui_text("Input not valid")
    if code == NUMERICS:
        return ui_text("Calculation not possible")
    if code == LAYOUT:
        return ui_text("Design not possible")
    if code == MEMORY:
        return ui_text("Not enough memory")
    if code == FILE:
        return ui_text("File error")
    return ui_text("Internal error")


def technical_text(exc: BaseException) -> str:
    """Type, message (and ``details`` of a :class:`UserError`) and the formatted traceback."""
    try:
        head = f"{type(exc).__name__}: {exc}"
        details = getattr(exc, "details", "") if isinstance(exc, UserError) else ""
        if details:
            head += "\n" + str(details)
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        return head + "\n\n" + tb.rstrip() + "\n"
    except Exception:  # pylint: disable=broad-exception-caught  # never in the way of a report
        return repr(exc)


def _number(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def numerics_cause(context: Optional[dict] = None) -> tuple:
    """``(message, check)`` of invalid numbers (NaN / inf) from the run's ``context``.

    ``context`` keys (all optional): ``velocity`` (groundwater velocity [m/s]),
    ``alpha`` (thermal diffusivity [m²/s], not used in the text), ``load_has_nan`` (bool),
    ``min_length`` (the smallest borehole length [m]).  The first cause that applies: a
    groundwater velocity of at least :data:`backend.validation.V_WARN`, invalid values in
    the load, a length of 0 or less, else a generic message.
    """
    from .validation import V_WARN

    context = context or {}
    v = _number(context.get("velocity"))
    if v is not None and math.isfinite(v) and abs(v) >= V_WARN:
        return (ui_text("The groundwater velocity of {v:g} m/s is very high for this borehole "
                        "field; the model cannot compute it reliably.").format(v=abs(v)),
                ui_text("the velocity and its unit in the Subsurface window (heat-transport "
                        "velocity in m/s, typically 1e-8 to 1e-5 m/s)"))
    if context.get("load_has_nan"):
        return (ui_text("The load profile contains invalid values."),
                ui_text("the load profile in the Heating / cooling demand window"))
    length = _number(context.get("min_length"))
    if length is not None and length <= 0.0:
        return (ui_text("A borehole length is zero or negative."),
                ui_text("the borehole depth and the min. / max. depth"))
    return (ui_text("The calculation produced invalid numbers."),
            ui_text("the inputs of this system; if they look right, send the project file and "
                    "the run log to the developers"))


def numerics_error(context: Optional[dict] = None, details: str = "") -> ModelNumericsError:
    """A :class:`ModelNumericsError` with the cause of :func:`numerics_cause` (``details``:
    the technical text, e.g. which value at which length)."""
    message, check = numerics_cause(context)
    return ModelNumericsError(message, check, details=details)


def run_context(config) -> dict:
    """The context of :func:`explain` for a run of ``config`` (a SimulationConfig,
    OptimizationConfig, MultiSystemConfig or a final-simulation request); ``{}`` when it
    cannot be read.  Flattens the parameters, so call it on a failure only."""
    try:
        return _run_context(config)
    except Exception:  # pylint: disable=broad-exception-caught  # a context is optional
        return {}


def _run_context(config) -> dict:
    import numpy as np

    from .adapters import params_builder

    config = getattr(config, "config", config)          # a FinalSimulationRequest
    out: dict = {}
    if hasattr(config, "systems"):                       # a MultiSystemConfig
        soil = getattr(config, "soil", None) or {}
        flat = params_builder.flatten_parameters({"soil": soil}) if soil else {}
        loads = [np.asarray(s.demand_w, dtype=float) for s in config.systems]
        lengths = [float(s.length) for s in config.systems]
    else:
        flat = params_builder.flatten_parameters(config.parameters)
        loads = [np.asarray(config.demand_w, dtype=float)]
        lengths = [float(flat["length"])] if "length" in flat else []
        if "L_min" in flat:
            lengths.append(float(flat["L_min"]))
    if flat.get("advection_velocity") is not None:
        out["velocity"] = abs(float(flat["advection_velocity"]))
    if flat.get("thermal_diffusivity_soil") is not None:
        out["alpha"] = float(flat["thermal_diffusivity_soil"])
    out["load_has_nan"] = any(not np.isfinite(q).all() for q in loads)
    if lengths:
        out["min_length"] = min(lengths)
    if "d_min" in flat:
        out["d_min"] = float(flat["d_min"])
    return out


def _is_cancel(exc: BaseException) -> bool:
    """``exc`` is a cancel of a service or of the core (only modules already imported can
    have raised one, so nothing is imported here)."""
    names = [(f"{_PACKAGE}.{module}", name) for module, name in _CANCELS]
    names.append(("optigeos_v2.cancel", "Cancelled"))
    for module, name in names:
        cls = getattr(sys.modules.get(module), name, None)
        if isinstance(cls, type) and isinstance(exc, cls):
            return True
    return False


def _log_place(context: dict) -> str:
    """The run log named in the internal-error hint: the log file, else the log folder."""
    log = context.get("log")
    if log:
        return str(log)
    try:
        from .io.run_log import log_dir

        return log_dir()
    except Exception:  # pylint: disable=broad-exception-caught
        return "logs"


def _report(code: str, message, check, exc: BaseException) -> ErrorReport:
    return ErrorReport(code=code, title=title_of(code), message=message, check=check,
                       technical=technical_text(exc))


def explain(exc: BaseException, context: Optional[dict] = None) -> Optional[ErrorReport]:
    """The :class:`ErrorReport` of ``exc``; None for a cancel (the caller says "cancelled").

    ``context`` (optional): ``velocity``, ``alpha``, ``load_has_nan``, ``min_length`` (see
    :func:`numerics_cause`; :func:`run_context` reads them from a run's configuration),
    ``d_min`` and ``given`` (an emptied borehole cell), ``log`` (the run log, named in the
    internal-error hint), ``setup`` (True: the exception comes from building a run's
    configuration in the app, where a ValueError carries a message for users).  Never raises.
    """
    try:
        return _explain(exc, dict(context or {}))
    except Exception:  # pylint: disable=broad-exception-caught  # a report must never fail
        return ErrorReport(code=INTERNAL, title=ui_text("Internal error"),
                           message=ui_text("An internal error occurred."), check=None,
                           technical=technical_text(exc))


def _explain(exc: BaseException, context: dict) -> Optional[ErrorReport]:
    # (1) raised for users: its own fields
    if isinstance(exc, UserError):
        return _report(exc.code, exc.message, exc.check, exc)
    # (2) a cancel: no report
    if _is_cancel(exc):
        return None
    text = str(exc)
    low = text.lower()
    first = exc.args[0] if getattr(exc, "args", None) else None
    # (3) a plain message already (the set-up messages of the app and the services)
    if isinstance(exc, (ValueError, RuntimeError)) and isinstance(first, UiText):
        return _report(INPUT, first, None, exc)
    # (4) invalid numbers (NaN / inf)
    if (isinstance(exc, (FloatingPointError, OverflowError))
            or any(part in low for part in _NON_FINITE_PARTS)):
        message, check = numerics_cause(context)
        return _report(NUMERICS, message, check, exc)
    # (5) a singular equation system
    if type(exc).__name__ == "LinAlgError":
        return _report(NUMERICS, ui_text("The equation system has no unique solution, for "
                                         "example because two boreholes are at the same "
                                         "place."),
                       ui_text("the borehole positions (two boreholes at one place)"), exc)
    # (6) a division by zero
    if isinstance(exc, ZeroDivisionError):
        return _report(INPUT, ui_text("A value that must be greater than zero is zero (flow "
                                      "rate, thermal conductivity or borehole length)."),
                       None, exc)
    # (7) the borehole-resistance geometry of the core
    if isinstance(exc, ValueError) and any(part in low for part in _GEOMETRY_PARTS):
        return _report(INPUT, ui_text("The pipes do not fit into the borehole."),
                       ui_text("borehole diameter, pipe diameter and pipe distance in the BHE "
                               "window"), exc)
    # (8) a borehole cell that vanished (too many boreholes for the area): every cell / buffer
    # message of the core and of backend.layout says "disappeared" (a bare "too large" of
    # numpy or scipy is no layout problem)
    if isinstance(exc, ValueError) and "disappeared" in low:
        from .services.optimization_service import cells_message

        message = cells_message(exc, context.get("d_min"), bool(context.get("given")))
        return _report(LAYOUT, message, None, exc)
    # (9) the limits cannot be met even at the longest borehole
    if "infeasible even at l_max" in low:
        return _report(LAYOUT, ui_text("The temperature limits are not met even at the maximum "
                                       "borehole length."),
                       ui_text("raise the maximum length, allow more boreholes or relax the "
                               "limits"), exc)
    # (10) the depth of the largest temperature change was not found
    if "depth search" in low:
        return _report(NUMERICS, ui_text("The depth of the largest ground temperature change "
                                         "could not be found."),
                       ui_text("choose a fixed depth for the soil limit in the optimization "
                               "settings"), exc)
    # (11) memory
    if isinstance(exc, MemoryError):
        return _report(MEMORY, ui_text("Not enough memory for this calculation."),
                       ui_text("fewer boreholes, fewer years or a coarser map"), exc)
    # (12) files
    if isinstance(exc, OSError):
        path = getattr(exc, "filename", None) or getattr(exc, "filename2", None)
        message = (ui_text("A file could not be read or written: {path}.").format(path=str(path))
                   if path else ui_text("A file could not be read or written."))
        return _report(FILE, message,
                       ui_text("that the file is not open in another program and that you may "
                               "write to its folder"), exc)
    # a set-up message of the app (a ValueError with a text for users, not a UiText)
    if context.get("setup") and isinstance(exc, ValueError) and text.strip():
        return _report(INPUT, text, None, exc)
    # (13) anything else
    return _report(INTERNAL, ui_text("An internal error occurred."),
                   ui_text("the inputs of this calculation; if they look right, please send "
                           "the project file and the run log ({log}) to the developers").format(
                       log=_log_place(context)), exc)


__all__ = ["UserError", "InputError", "ModelNumericsError", "LayoutError", "InternalError",
           "ErrorReport", "explain", "title_of", "technical_text", "numerics_cause",
           "numerics_error", "run_context", "INPUT", "NUMERICS", "LAYOUT", "INTERNAL", "MEMORY",
           "FILE"]
