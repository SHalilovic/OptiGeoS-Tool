# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The final check of an optimized design and the length correction (the soil and flow batch).

The optimizer sizes a design with the soil averaged down to the reference depth (else the
start length) and the constant design flow.  The final check simulates the final design
with the soil averaged down to the final length and, when the BHE system has one, the
variable flow.  The length correction after the optimizer (``optimization_service`` and
``multi_system_service``) checks the final design with the final check's physics and
moves its length, the positions kept, to the shortest length on the rounding grid that
keeps every limit (:func:`grid_length_search`).

This module holds what both services share: the tolerances, the limit margin
(:func:`limit_margin`), the 1-D grid search, the run notes of the correction and the
warning of a limit that only the final check breaks (:func:`final_check_warning`).  It
is a leaf module: ``optimization_service`` imports it (and re-exports ``LIMIT_TOL_K``
and ``final_check_warning`` for old callers), never the other way round at module level
(``violations_text`` is imported inside the functions that need it).

numpy only (texts through :func:`backend.i18n.ui_text`).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Optional

from ..i18n import ui_join, ui_text
from ..models.soil_profile import average_layers, effective_velocity

_KELVIN = 273.15

LIMIT_TOL_K = 0.02               # a final value beyond its limit by more than this breaks it
BIND_TOL_K = 0.1                 # [K] optimizer readings this close to a limit: the limit binds
CORRECTION_STEP_M = 0.1          # [m] grid when the length is not rounded
CORRECTION_SLOPE_K_PER_M = 0.5   # [K/m] first step only (stage checks: 0.36-0.5 K/m)
CORRECTION_MAX_EVALS = 12        # per 1-D search, r0 included
JOINT_MAX_STATES = 20            # evaluated length vectors of one joint correction

#: statuses of :class:`GridSearch`
SEARCH_STATUSES = ("kept", "lengthened", "shortened", "at_max", "max_evals", "cancelled")


class CorrectionCancelled(Exception):
    """The run was cancelled during the length correction (raised by a residual)."""


# ---------------------------------------------------------------------------
# limits
# ---------------------------------------------------------------------------
def _finite(value) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def limit_margin(readings: dict, con: dict, *, fluid=True, soil=True) -> float:
    """How far the readings lie beyond their limits [K] (> 0: broken, <= 0: kept).

    ``max(t_out_max - (T_max - 273.15), (T_min - 273.15) - t_out_min,
    soil_dt - Delta_T_max_border)`` over the checked readings that are present and
    finite (``readings``: ``t_out_min`` / ``t_out_max`` [°C], ``soil_dt`` [K]; ``con``:
    ``T_min`` / ``T_max`` [K], ``Delta_T_max_border`` [K]); -inf when none is.

    Batch P1 (OW-01): ``t_out_min`` / ``t_out_max`` are the fluid temperature the limits
    apply to (the BHE outlet, the BHE inlet or the mean fluid temperature,
    :mod:`backend.models.fluid_reference`); the callers pass the checked readings, so the
    margin and the tolerances (:data:`LIMIT_TOL_K`, :data:`BIND_TOL_K`) are the same for
    every reference.
    """
    readings = readings or {}
    con = con or {}
    terms = []
    if fluid:
        t_max, t_min = _finite(con.get("T_max")), _finite(con.get("T_min"))
        hi, lo = _finite(readings.get("t_out_max")), _finite(readings.get("t_out_min"))
        if hi is not None and t_max is not None:
            terms.append(hi - (t_max - _KELVIN))
        if lo is not None and t_min is not None:
            terms.append((t_min - _KELVIN) - lo)
    if soil:
        dt, bound = _finite(readings.get("soil_dt")), _finite(con.get("Delta_T_max_border"))
        if dt is not None and bound is not None:
            terms.append(dt - bound)
    return max(terms) if terms else float("-inf")


def _velocity_differs(x, y) -> bool:
    """Two effective velocities [m/s] differ (relative 1e-12 of the larger one)."""
    x, y = float(x or 0.0), float(y or 0.0)
    return abs(x - y) > 1e-12 * max(abs(x), abs(y))


def soil_changed(profile, depth_opt, depth) -> bool:
    """The soil of ``profile`` averaged down to ``depth_opt`` and down to ``depth`` differ in
    conductivity or heat capacity (relative 1e-12, :func:`average_layers`), or, batch P2, in
    the effective groundwater velocity (groundwater in the aquifer layers only,
    :func:`~backend.models.soil_profile.effective_velocity`); False without a profile or a
    depth.  (The layered ground temperature does not depend on the depth.)"""
    if not profile or depth_opt is None or depth is None:
        return False
    layers = profile.get("layers") if isinstance(profile, dict) else None
    a = average_layers(layers, float(depth_opt))
    b = average_layers(layers, float(depth))
    if a is None or b is None:
        return False
    for x, y in ((a.conductivity, b.conductivity), (a.heat_capacity, b.heat_capacity)):
        x, y = float(x or 0.0), float(y or 0.0)
        if abs(x - y) > 1e-12 * max(1.0, abs(x)):
            return True
    v_a = effective_velocity(profile, float(depth_opt))
    v_b = effective_velocity(profile, float(depth))
    return v_a is not None and v_b is not None and _velocity_differs(v_a, v_b)


# ---------------------------------------------------------------------------
# the 1-D length search
# ---------------------------------------------------------------------------
def correction_grid(step, l_min, l_max) -> tuple:
    """``(D, lo, hi)`` of a length correction: ``D`` = ``step`` (the rounding step) or
    :data:`CORRECTION_STEP_M`, ``lo`` = the smallest multiple of D not below L_min
    (``D*ceil((l_min - 1e-3)/D)``), ``hi`` = L_max."""
    d = float(step) if step else CORRECTION_STEP_M
    if not d > 0.0:
        d = CORRECTION_STEP_M
    lo = _grid_value(d, math.ceil((float(l_min) - 1e-3) / d))
    return d, lo, float(l_max)


def _grid_value(step: float, k) -> float:
    """``k * step``, rounded to 1e-9 m (no 70.70000000000002 from a 0.1 m grid)."""
    return float(round(int(k) * step, 9))


@dataclass
class GridSearch:
    """The result of :func:`grid_length_search`."""

    length: float
    status: str        # "kept" | "lengthened" | "shortened" | "at_max" | "max_evals" | "cancelled"
    residual: float    # R at length (nan if never evaluated)
    evaluations: list = field(default_factory=list)  # [(L, R)] in order, r0 included


class _Cap(Exception):
    """The evaluation budget of a search is used up."""


def grid_length_search(residual: Callable[[float], float], l0, lo, hi, step, *, r0=None,
                       shorten=False, keep_tol=LIMIT_TOL_K,
                       max_evals=CORRECTION_MAX_EVALS) -> GridSearch:
    """The shortest grid length in [lo, hi] with ``residual(L) <= 0``, starting from ``l0``.

    ``residual(L)`` [K] falls with L (> 0: a limit is broken).  The grid is the multiples
    of ``step`` (``up`` / ``down`` snap to it, within [lo, hi]).  ``r0`` is
    ``residual(l0)`` when the caller has it (it counts as the first evaluation).

    * ``0 < r0 <= keep_tol``: "kept" (l0).
    * ``r0 > keep_tol``: lengthening.  Secant steps from l0 (first slope
      :data:`CORRECTION_SLOPE_K_PER_M`) until R <= 0, then a bracket refinement
      (Illinois); "lengthened", or "at_max" with ``hi`` when R(hi) > 0.
    * ``shorten`` and ``r0 < 0`` and ``l0 - step >= lo``: shortening.  Secant steps down
      until R > 0 (or ``lo``), then the bracket refinement (also when the first step
      overshot); "shortened", or "kept" when no grid length below l0 keeps every limit.
    * otherwise "kept".

    At most ``max_evals`` evaluations (r0 included): beyond them "max_evals" with the
    shortest good length found, else the last length evaluated.  A
    :class:`CorrectionCancelled` raised by ``residual`` gives "cancelled" with the
    shortest good length found, else l0.
    """
    d = float(step)
    lo, hi = float(lo), float(hi)
    l0 = float(l0)
    evaluations: list = []

    def up(x):
        return min(hi, max(lo, _grid_value(d, math.ceil(x / d - 1e-9))))

    def down(x):
        return max(lo, _grid_value(d, math.floor(x / d + 1e-9)))

    def above(x):      # the smallest grid length > x
        return _grid_value(d, math.floor(x / d + 1e-9) + 1)

    def below(x):      # the largest grid length < x
        return _grid_value(d, math.ceil(x / d - 1e-9) - 1)

    def f(length):
        if len(evaluations) >= int(max_evals):
            raise _Cap()
        r = float(residual(length))
        evaluations.append((float(length), r))
        return r

    def best_good():
        good = [L for L, r in evaluations if r <= 0.0]
        return min(good) if good else None

    def result(length, status):
        r = float("nan")
        for L, rr in evaluations:
            if L == length:
                r = rr
        return GridSearch(float(length), status, r, list(evaluations))

    try:
        if r0 is None:
            r0 = f(l0)
        else:
            r0 = float(r0)
            evaluations.append((l0, r0))
        s = CORRECTION_SLOPE_K_PER_M
        if 0.0 < r0 <= keep_tol:
            return result(l0, "kept")
        if r0 > keep_tol:
            # lengthening
            if l0 >= hi - 1e-9:
                return result(l0, "at_max")
            bad, r_bad = l0, r0
            l1 = up(l0 + max(d, r0 / s))
            while True:
                r1 = f(l1)
                if r1 <= 0.0:
                    good, r_good = l1, r1
                    break
                if l1 >= hi - 1e-9:
                    return result(hi, "at_max")
                s = max((r_bad - r1) / (l1 - bad), 1e-3)
                bad, r_bad = l1, r1
                l1 = up(l1 + max(d, r1 / s))
            status = "lengthened"
        elif shorten and r0 < 0.0 and l0 - d >= lo - 1e-9:
            # shortening
            good, r_good = l0, r0
            l1 = down(l0 - max(d, -r0 / s))
            while True:
                r1 = f(l1)
                if r1 > 0.0:
                    bad, r_bad = l1, r1
                    break
                l_prev, r_prev = good, r_good
                good, r_good = l1, r1
                if l1 <= lo + 1e-9:
                    return result(lo, "shortened")
                s = max((r1 - r_prev) / (l_prev - l1), 1e-3)   # secant on the good side
                l1 = down(l1 - max(d, -r1 / s))
            # also when the first step overshot (good == l0): the refinement below tries
            # the grid lengths between bad and l0; "kept" only if none of them holds
            status = "shortened"
        else:
            return result(l0, "kept")
        # bracket refinement (Illinois): a grid length lies strictly between bad and good
        side = 0
        while above(bad) <= below(good) + 1e-9:
            x = bad + r_bad * (good - bad) / (r_bad - r_good)
            lm = min(below(good), max(above(bad), up(x)))
            rm = f(lm)
            if rm > 0.0:
                bad, r_bad = lm, rm
                if side == -1:
                    r_good *= 0.5
                side = -1
            else:
                good, r_good = lm, rm
                if side == 1:
                    r_bad *= 0.5
                side = 1
        if status == "shortened" and good >= l0 - 1e-9:
            status = "kept"
        return result(good, status)
    except _Cap:
        best = best_good()
        last = evaluations[-1][0] if evaluations else l0
        return result(best if best is not None else last, "max_evals")
    except CorrectionCancelled:
        best = best_good()
        return result(best if best is not None else l0, "cancelled")


# ---------------------------------------------------------------------------
# soil averaging
# ---------------------------------------------------------------------------
def averaging_changed(info: Optional[dict]) -> bool:
    """The final check uses other soil values than the optimization did
    (``metadata["soil_averaging"]`` of one BHE system: ``{"optimization", "final"}``); batch
    P2: also another effective groundwater velocity (``gw_effective``, when both have it)."""
    if not info:
        return False
    used, final = info.get("optimization"), info.get("final")
    if not used or not final:
        return False
    for key in ("conductivity", "heat_capacity"):
        a, b = float(used.get(key) or 0.0), float(final.get(key) or 0.0)
        if abs(a - b) > 1e-12 * max(1.0, abs(a)):
            return True
    if "gw_effective" in used and "gw_effective" in final:
        return _velocity_differs(used.get("gw_effective"), final.get("gw_effective"))
    return False


# ---------------------------------------------------------------------------
# run notes
# ---------------------------------------------------------------------------
def correction_basis(soil: bool, flow: bool) -> list:
    """What the correction checks with: ``["soil"]``, ``["flow"]`` or ``["soil", "flow"]``
    (``[]`` for neither)."""
    return (["soil"] if soil else []) + (["flow"] if flow else [])


def basis_text(basis) -> str:
    """The basis of a correction in a note ("the soil averaged down to the final length",
    ...), in the app language."""
    basis = list(basis or [])
    soil, flow = "soil" in basis, "flow" in basis
    if soil and flow:
        return ui_text("the soil averaged down to the final length and the variable flow of "
                       "the final check")
    if flow:
        return ui_text("the variable flow of the final check")
    return ui_text("the soil averaged down to the final length")


def _limits_text(violations) -> str:
    from .optimization_service import violations_text   # (circular at the top)

    return violations_text(violations or [])


def _flow_note(basis) -> list:
    if "flow" in (basis or []):
        return [ui_text("The optimizer used the constant design flow; the length correction "
                        "and the final check use the variable flow.")]
    return []


def _m(value) -> float:
    """A length for ``:g`` (71.0 -> "71", 70.4 -> "70.4")."""
    return float(round(float(value), 6))


def _optimizer_text(limits: str, converged) -> str:
    if converged is False:
        return ui_text("The optimizer stopped (not converged) on a layout that already breaks a "
                       "limit with the optimization's own values: {limits}.").format(limits=limits)
    return ui_text("The optimizer's result already breaks a limit with the optimization's own "
                   "values: {limits}.").format(limits=limits)


def _lengthened(entry: Optional[dict]) -> bool:
    """The correction moved the length up (``entry["to"] > entry["from"]``)."""
    l_from, l_to = _finite((entry or {}).get("from")), _finite((entry or {}).get("to"))
    return l_from is not None and l_to is not None and l_to > l_from + 1e-9


def optimizer_sentence(info: Optional[dict]) -> str:
    """The sentence of a correction that lengthened a layout whose optimizer result already
    broke a limit with the optimization's own values ("" when it did not, the length did
    not grow, or it is not known).

    Reads ``info["optimizer_broken"]`` (:func:`limit_violations` of the optimizer's last
    readings, at its own soil and flow), ``info["optimizer_converged"]`` (False: the
    optimizer stopped without converging) and ``info["from"]`` / ``info["to"]``."""
    broken = (info or {}).get("optimizer_broken")
    if not broken or not _lengthened(info):
        return ""
    return _optimizer_text(_limits_text(broken), info.get("optimizer_converged"))


def _optimizer_joint_sentence(joint: Optional[dict], converged, systems) -> str:
    """The same for the joint limits of a joint run: the hull (``joint["optimizer_hull_dt"]``
    against ``joint["limit"]``) and the fluid limits of the simulated BHE systems
    (``joint["optimizer_broken"]``); "" when the optimizer kept them or no optimized BHE
    system grew."""
    if not any(_lengthened(s) for s in systems or []):
        return ""
    parts = []
    hull, limit = _finite((joint or {}).get("optimizer_hull_dt")), _finite((joint or {}).get("limit"))
    if hull is not None and limit is not None and hull - limit > LIMIT_TOL_K:
        parts.append(ui_text("Soil ΔT on the hull of all areas {v:.2f} K > {l:g} K")
                     .format(v=hull, l=limit))
    if (joint or {}).get("optimizer_broken"):
        parts.append(_limits_text(joint["optimizer_broken"]))
    return _optimizer_text(ui_join("; ", parts), converged) if parts else ""


def length_correction_notes(info: Optional[dict]) -> list:
    """The run notes of a single run's ``metadata["length_correction"]`` ([] for None).

    Reads "status", "basis", "from", "to", "below", "lambda_from", "lambda_to",
    "velocity_from", "velocity_to" (batch P2, when present),
    "broken_at_from", "evaluations" and, for "at_max", "broken_at_to" when present (the
    limits broken at the reported length; else "broken_at_from") and "l_max" (else "to").
    """
    if not info:
        return []
    status = info.get("status")
    basis = info.get("basis") or []
    text = basis_text(basis)
    l_from, l_to = info.get("from"), info.get("to")
    notes = []
    if status == "lengthened":
        note = (ui_text("Length corrected for {basis}: {from_m:g} m → {to_m:g} m (positions "
                        "kept).").format(basis=text, from_m=_m(l_from), to_m=_m(l_to))
                + " "
                + ui_text("At {from_m:g} m the layout breaks: {limits}; {to_m:g} m is the "
                          "shortest length that keeps every limit.").format(
                    from_m=_m(l_from), to_m=_m(l_to),
                    limits=_limits_text(info.get("broken_at_from"))))
        if "soil" in basis and info.get("lambda_from") is not None \
                and info.get("lambda_to") is not None:
            note += " " + ui_text("Soil values averaged down to {from_m:g} m: λ = {lam_from:.3f} "
                                  "W/(m·K); down to {to_m:g} m: λ = {lam_to:.3f} W/(m·K).").format(
                from_m=_m(l_from), to_m=_m(l_to), lam_from=float(info["lambda_from"]),
                lam_to=float(info["lambda_to"]))
        # batch P2: groundwater in the aquifer layers only (v_eff = v · h_aq / L)
        v_from, v_to = info.get("velocity_from"), info.get("velocity_to")
        if "soil" in basis and v_from is not None and v_to is not None \
                and _velocity_differs(v_from, v_to):
            note += " " + ui_text("Effective groundwater velocity at {from_m:g} m: {v_from:.3g} "
                                  "m/s; at {to_m:g} m: {v_to:.3g} m/s.").format(
                from_m=_m(l_from), to_m=_m(l_to), v_from=float(v_from), v_to=float(v_to))
        extra = optimizer_sentence(info)
        if extra:
            note += " " + extra
        notes.append(note)
    elif status == "shortened":
        note = ui_text("Length corrected for {basis}: {from_m:g} m → {to_m:g} m (positions "
                       "kept).").format(basis=text, from_m=_m(l_from), to_m=_m(l_to))
        if info.get("below") is not None:
            note += " " + ui_text("With it the layout keeps every limit at {to_m:g} m, not at "
                                  "{below_m:g} m.").format(to_m=_m(l_to),
                                                           below_m=_m(info["below"]))
        else:
            note += " " + ui_text("With it the layout keeps every limit at {to_m:g} m.").format(
                to_m=_m(l_to))
        notes.append(note)
    elif status == "kept":
        notes.append(ui_text("Length checked with {basis} ({to_m:g} m): every limit holds, the "
                             "length stays.").format(basis=text, to_m=_m(l_to)))
    elif status == "at_max":
        broken = info.get("broken_at_to")
        if broken is None:
            broken = info.get("broken_at_from")
        l_max = info.get("l_max", l_to)
        note = ui_text("Length correction: no length up to L_max = {l_max:g} m keeps every "
                       "limit with {basis} (positions kept); {to_m:g} m is reported: "
                       "{limits}.").format(l_max=_m(l_max), basis=text, to_m=_m(l_to),
                                           limits=_limits_text(broken))
        extra = optimizer_sentence(info)
        notes.append(note + (" " + extra if extra else ""))
    elif status == "max_evals":
        n = len(info.get("evaluations") or [])
        note = ui_text("Length correction stopped after {n} checks: {to_m:g} m is the "
                       "shortest length found that keeps every limit with {basis}.").format(
            n=n, to_m=_m(l_to), basis=text)
        extra = optimizer_sentence(info)
        notes.append(note + (" " + extra if extra else ""))
    elif status == "cancelled":
        notes.append(ui_text("The length correction was cancelled: the length is the optimizer's "
                             "({from_m:g} m), not checked with {basis}.").format(
            from_m=_m(l_from), basis=text))
    return notes + _flow_note(basis)


def _joint_what(joint: dict) -> str:
    parts = []
    hull, limit = _finite(joint.get("hull_dt")), _finite(joint.get("limit"))
    if hull is not None and limit is not None and hull - limit > LIMIT_TOL_K:
        parts.append(ui_text("the soil limit on the hull of all areas (ΔT {v:.2f} K > {l:g} K)")
                     .format(v=hull, l=limit))
    names = [str(n) for n in (joint.get("systems") or [])]
    if names:
        parts.append(ui_text("the fluid limits of {names}").format(names=ui_join(", ", names)))
    if len(parts) == 2:
        return ui_text("{first} and {second}").format(first=parts[0], second=parts[1])
    return parts[0] if parts else ""


def _joint_items(systems) -> str:
    # the names kept as they were made (language-neutral notes, backend.i18n.ui_join)
    return ui_join(", ", [ui_join(" ", [str(s.get("name")),
                                        f"{_m(s.get('from')):g} → {_m(s.get('to')):g} m"])
                          for s in systems or []])


def joint_correction_notes(info: Optional[dict]) -> list:
    """The run notes of a joint run's ``metadata["length_correction"]`` ([] for None).

    One note per optimized BHE system corrected for its own limits, one for the joint
    limits (the hull, the fluid limits of simulated BHE systems), "every limit holds"
    when nothing changed, and the flow note.
    """
    if not info:
        return []
    status = info.get("status")
    basis = info.get("basis") or []
    text = basis_text(basis)
    if status == "cancelled":
        return [ui_text("The length correction was cancelled: the lengths are the "
                        "optimizer's.")] + _flow_note(basis)
    systems = info.get("systems") or []
    notes = []
    for s in systems:
        if s.get("reason") == "own" and s.get("status") in ("lengthened", "shortened", "at_max") \
                and _m(s.get("from")) != _m(s.get("to")):
            note = ui_text("{name}: length corrected for {basis}: {from_m:g} m → {to_m:g} m "
                           "(its own limits; positions kept).").format(
                name=s.get("name"), basis=text, from_m=_m(s.get("from")), to_m=_m(s.get("to")))
            extra = optimizer_sentence(s)
            notes.append(note + (" " + extra if extra else ""))
    joint = info.get("joint")
    if joint:
        what = _joint_what(joint)
        items = _joint_items(systems)
        if joint.get("status") == "at_max":
            note = ui_text("Length correction: even at L_max {what} is not kept: "
                           "{items}.").format(what=what, items=items)
        else:
            note = ui_text("Length correction for {what}: every optimized BHE system "
                           "lengthened by {percent:.1f} %: {items}.").format(
                what=what, percent=float(joint.get("percent") or 0.0), items=items)
        extra = _optimizer_joint_sentence(joint, info.get("optimizer_converged"), systems)
        notes.append(note + (" " + extra if extra else ""))
    if status == "max_evals":
        notes.append(ui_text("Length correction stopped after {n} checks with {basis}.").format(
            n=int(info.get("evaluations") or 0), basis=text))
    elif not notes:
        notes.append(ui_text("Lengths checked with {basis}: every limit holds, the lengths "
                             "stay.").format(basis=text))
    return notes + _flow_note(basis)


# ---------------------------------------------------------------------------
# the warning of a limit only the final check breaks
# ---------------------------------------------------------------------------
def final_check_warning(info: Optional[dict], violations, *, checked: bool = False,
                        flow: Optional[dict] = None) -> Optional[str]:
    """The warning of a limit that only the final check breaks (None: no such limit).

    ``info``: ``metadata["soil_averaging"]`` of the BHE system; ``violations``: the limits
    the final check breaks; ``checked``: the length correction ran with the final check's
    physics (then the soil averaging is no reason any more); ``flow``: the final check's
    ``metadata["flow"]`` (mode "variable": the final check used the variable flow).
    """
    if not violations:
        return None
    variable = flow is not None and flow.get("mode") == "variable"
    soil = not checked and averaging_changed(info)
    if soil:
        text = ui_text("Final check: with the soil averaged down to the final length ({final:g} m "
                       "instead of {opt:g} m during the optimization) the final layout breaks: "
                       "{limits}. Enter the expected length as the reference depth in the subsurface "
                       "form and optimize again.").format(
            final=info["final"]["depth"], opt=info["optimization"]["depth"],
            limits=_limits_text(violations))
        if variable:
            text += " " + ui_text("The final check also uses the variable flow (the optimizer "
                                  "used the constant design flow).")
        return text
    if variable:
        return ui_text("Final check: with the variable flow the final layout breaks: {limits}. "
                       "The optimizer sized it for the constant design flow.").format(
            limits=_limits_text(violations))
    return None


__all__ = [
    "LIMIT_TOL_K", "BIND_TOL_K", "CORRECTION_STEP_M", "CORRECTION_SLOPE_K_PER_M",
    "CORRECTION_MAX_EVALS", "JOINT_MAX_STATES", "SEARCH_STATUSES", "CorrectionCancelled",
    "limit_margin", "soil_changed", "correction_grid", "GridSearch", "grid_length_search",
    "averaging_changed", "correction_basis", "basis_text", "optimizer_sentence",
    "length_correction_notes",
    "joint_correction_notes", "final_check_warning",
]
