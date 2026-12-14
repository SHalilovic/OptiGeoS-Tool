# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fixed-spread variable flow and the laminar warning (the soil and flow batch).

The pump holds a fixed temperature spread every hour (:class:`backend.models.flow.
FlowControl`): ``m(t) = clip(|q(t)| / (c_p dT(t)), f_min m_d, m_d)`` with the heating
spread for a ground load q > 0 and the cooling spread for q < 0; hours without a ground
load (``|q| <= 1e-6 max|q|``) count as pump off (m = 0) and are left out of the limit
checks.  ``m_d`` is the design flow (``flat["flow_rate_fluid"]``, the total of the field).

The fluid temperatures of a variable flow are those of the run at the constant design
flow plus a quasi-steady correction of the uniform-flux model (:func:`variable_flow_delta`):

* flow classes ``m_k`` between the smallest pump-on flow and ``m_d``
  (:func:`flow_nodes`: the flows where a channel's Re per pipe is 2300 or 1e4 are always
  nodes; in the transition range the nodes are geometric in Nu, elsewhere in m, ratio
  <= :data:`NODE_RATIO`);
* per class the uniform :class:`BHEFieldSolver` outlet ``T_k(t)`` [K] and ``psi_k``
  (``_psi_func(L)``), the ground part ``G_k = T_k + (psi_k - 1) q / (m_k c_p)``;
* PCHIP in ln m per piece between the kinks (linear for two nodes) for G and psi, the
  fluid term exact: ``T_u(t; m) = G(m) - (psi(m) - 1) q / (m c_p)``;
* ``delta(t) = T_u(t; m(t)) - T_u(t; m_d)`` on pump-on hours, 0 otherwise (0 at m_d).

The reported outlet is the model's outlet at m_d plus delta, the inlet
``T_out - q / (m c_p)`` when the pump runs, else ``T_out`` (:func:`inlet_of`).  The soil
side does not change.  The layered ground temperature reaches delta through
``flat["geothermal_profile"]``.

Re per pipe (``flow_per_bhe`` ṁ_b, d_i the inner diameter of the pipe):
1U ``4 ṁ_b / (π d_i μ)``, 2U ``2 ṁ_b / (π d_i μ)``, coaxial the smaller of the centre
pipe ``4 ṁ_b / (π d_i,c μ)`` and the annulus ``4 ṁ_b / (π μ (d_i,o + d_o,c))``.

:func:`flow_info` gives ``metadata["flow"]`` (plain JSON) and :func:`flow_notes` /
:func:`laminar_note` the run notes (texts through :func:`backend.i18n.ui_text`).
"""
from __future__ import annotations

import math
import time
from typing import Callable, Optional

import numpy as np

from ..i18n import ui_text
from ..models.flow import FlowControl
from ..models.peaks import design_loads_w
from ..models.timestep import resolution_label, step_label

LAMINAR_RE = 2300.0
TURBULENT_RE = 1.0e4
NODE_RATIO = 1.5
PUMP_OFF_REL = 1e-6
TRANSIT_NOTE_MIN = 60.0      # [min] longer transit at the minimum flow: note N4
_NU_LAMINAR = 4.364          # ThermalPhysics.get_nusselt below Re 2300


class FlowCancelled(Exception):
    """``should_cancel`` returned True during :func:`variable_flow_delta`."""


# ---------------------------------------------------------------------------
# pump and flow series
# ---------------------------------------------------------------------------
def pump_on(load_w) -> np.ndarray:
    """(N,) bool: the pump runs, ``|q| > PUMP_OFF_REL * max|q|`` (all off without a load)."""
    q = np.asarray(load_w, dtype=float).ravel()
    finite = np.isfinite(q)
    if not finite.any():
        return np.zeros(q.size, dtype=bool)
    peak = float(np.max(np.abs(q[finite])))
    with np.errstate(invalid="ignore"):
        return np.abs(q) > PUMP_OFF_REL * peak


def flow_series(load_w, design_flow, cp, fc: FlowControl) -> np.ndarray:
    """The total mass flow of every step [kg/s] of a fixed-spread variable flow, 0 = pump off.

    ``m = clip(|q| / (cp dT), fc.min_fraction * design_flow, design_flow)`` on pump-on
    steps (:func:`pump_on`), dT the heating spread for q > 0, the cooling spread for q < 0.
    """
    q = np.asarray(load_w, dtype=float).ravel()
    on = pump_on(q)
    m_d = float(design_flow)
    spread = np.where(q > 0.0, float(fc.spread_heat_k), float(fc.spread_cool_k))
    m = np.zeros(q.size, dtype=float)
    m[on] = np.clip(np.abs(q[on]) / (float(cp) * spread[on]), float(fc.min_fraction) * m_d, m_d)
    return m


def inlet_of(outlet_c, load_w, flow, design_flow, cp) -> np.ndarray:
    """The borehole inlet [°C or K, as ``outlet_c``]: ``T_out - q / (m cp)`` where the pump
    runs (``flow`` > 0), ``T_out`` where it is off; ``flow`` None: the constant
    ``design_flow`` every step (``T_out - q / (design_flow cp)``, as the services did)."""
    t_out = np.asarray(outlet_c, dtype=float).ravel()
    q = np.asarray(load_w, dtype=float).ravel()
    if flow is None:
        return t_out - q / (float(design_flow) * float(cp))
    m = np.asarray(flow, dtype=float).ravel()
    on = m > 0.0
    out = t_out.copy()
    out[on] = t_out[on] - q[on] / (m[on] * float(cp))
    return out


def applicability(fc: Optional[FlowControl], step_h, profile_h,
                  convention: str = "per_borehole") -> Optional[str]:
    """Why a variable flow is not used (None: it is used, or there is none to use).

    "profile": the load profile is not hourly; "step": the time step is longer than 1 h;
    "convention": a joint run with a legacy flow convention (only "per_borehole" works).
    Call it for ``fc.variable``; without a flow control or with ``variable`` False it is
    None.
    """
    if fc is None or not fc.variable:
        return None
    try:
        if profile_h is None or float(profile_h) != 1.0:
            return "profile"
        if step_h is None or float(step_h) != 1.0:
            return "step"
    except (TypeError, ValueError):
        return "profile"
    if convention != "per_borehole":
        return "convention"
    return None


# ---------------------------------------------------------------------------
# Reynolds number and transit time
# ---------------------------------------------------------------------------
def _unknown_type(bhe_type) -> Exception:
    """The InputError of a BHE type the flow cannot be computed for."""
    from ..errors import InputError

    return InputError(ui_text("The borehole type {bhe_type} is not known (possible: 1U, 2U, CXA, "
                              "CXC).").format(bhe_type=str(bhe_type)))


def _channels(flat: dict, bhe_type: str) -> list:
    """``[(c, d_h)]`` per flow channel of one BHE: Re per pipe = c * flow per BHE [kg/s],
    d_h the channel's hydraulic diameter [m]."""
    mu = float(flat["viscosity_fluid"])
    do = float(flat["outer_diameter_pipe_in"])
    di = do - 2.0 * float(flat["pipe_wall_thickness_in"])
    if bhe_type == "1U":
        return [(4.0 / (math.pi * di * mu), di)]
    if bhe_type == "2U":
        return [(2.0 / (math.pi * di * mu), di)]
    if bhe_type in ("CXA", "CXC"):
        doc = float(flat["outer_diameter_pipe_out"])
        dic = doc - 2.0 * float(flat["pipe_wall_thickness_out"])
        return [(4.0 / (math.pi * dic * mu), dic), (4.0 / (math.pi * mu * (di + doc)), di - doc)]
    raise _unknown_type(bhe_type)


def pipe_reynolds(flat: dict, bhe_type: str, flow_per_bhe):
    """The smallest Re per pipe of the BHE's channels at ``flow_per_bhe`` [kg/s per BHE]
    (a float for a number, an array for an array)."""
    m = np.asarray(flow_per_bhe, dtype=float)
    re = np.min([c * m for c, _d in _channels(flat, bhe_type)], axis=0)
    return float(re) if np.ndim(re) == 0 else re


def laminar_flow_per_bhe(flat: dict, bhe_type: str) -> float:
    """The flow per BHE [kg/s] below which a channel's Re per pipe is under 2300 (the largest
    over the channels)."""
    return float(max(LAMINAR_RE / c for c, _d in _channels(flat, bhe_type)))


def _fluid_area(flat: dict, bhe_type: str) -> float:
    """The fluid cross-section of one BHE [m²] (both legs of every U)."""
    do = float(flat["outer_diameter_pipe_in"])
    di = do - 2.0 * float(flat["pipe_wall_thickness_in"])
    a_i = math.pi * di ** 2 / 4.0
    if bhe_type == "1U":
        return 2.0 * a_i
    if bhe_type == "2U":
        return 4.0 * a_i
    if bhe_type in ("CXA", "CXC"):
        doc = float(flat["outer_diameter_pipe_out"])
        dic = doc - 2.0 * float(flat["pipe_wall_thickness_out"])
        return math.pi * dic ** 2 / 4.0 + math.pi * (di ** 2 - doc ** 2) / 4.0
    raise _unknown_type(bhe_type)


def transit_minutes(flat: dict, bhe_type: str, length, flow_per_bhe) -> float:
    """The time the fluid needs to pass through one BHE [min]: ``ρ V_f / ṁ_b``, V_f the fluid
    volume (L · 2 A_i for 1U, L · 4 A_i for 2U, L · (A_c + A_ann) coaxial); inf at no flow."""
    m = float(flow_per_bhe)
    if not m > 0.0:
        return float("inf")
    rho = float(flat["density_fluid"])
    return rho * float(length) * _fluid_area(flat, bhe_type) / m / 60.0


# ---------------------------------------------------------------------------
# flow classes
# ---------------------------------------------------------------------------
def _prandtl(flat: dict) -> float:
    return (float(flat["viscosity_fluid"]) * float(flat["specific_heat_capacity_fluid"])
            / float(flat["thermal_conductivity_fluid"]))


def flow_nodes(m_lo, m_hi, flat: dict, bhe_type: str, nb, length,
               ratio: float = NODE_RATIO) -> tuple:
    """``(nodes, kinks)``: the flow classes [kg/s, total] between ``m_lo`` and ``m_hi``.

    ``kinks``: the flows strictly between them where a channel's Re per pipe is 2300 or
    1e4.  ``m_lo``, ``m_hi`` and the kinks are always nodes.  A piece between them whose
    mid-Re (geometric mean) lies in (2300, 1e4) gets nodes geometric in Nu
    (``ThermalPhysics.get_nusselt``, the channel needing the most), mapped back with
    ``Re = 2300 + (Nu - 4.364) / (Nu(1e4) - 4.364) * 7700``; the other pieces nodes
    geometric in m; in both the ratio of neighbours is at most ``ratio``.  (A coaxial
    annulus uses ``get_nusselt`` with its hydraulic diameter here: only the placement
    of the nodes.)
    """
    from optigeos_v2.src.FLS_classes import ThermalPhysics

    m_lo, m_hi, nb, length = float(m_lo), float(m_hi), int(nb), float(length)
    channels = _channels(flat, bhe_type)
    pr = _prandtl(flat)
    kinks = sorted({re * nb / c for c, _d in channels for re in (LAMINAR_RE, TURBULENT_RE)
                    if m_lo < re * nb / c < m_hi})
    nodes = {m_lo, m_hi, *kinks}
    edges = [m_lo, *kinks, m_hi]
    log_r = math.log(float(ratio))
    for a, b in zip(edges[:-1], edges[1:]):
        if not b > a:
            continue
        best = None
        for c, d_h in channels:
            re_mid = c * math.sqrt(a * b) / nb
            if LAMINAR_RE < re_mid < TURBULENT_RE:
                nu_a = ThermalPhysics.get_nusselt(c * a / nb, pr, d_h, length)
                nu_b = ThermalPhysics.get_nusselt(c * b / nb, pr, d_h, length)
                n = max(1, int(math.ceil(math.log(nu_b / nu_a) / log_r)))
                if best is None or n > best[0]:
                    best = (n, c, d_h, nu_a, nu_b)
        if best is not None:
            n, c, d_h, nu_a, nu_b = best
            nu_t = ThermalPhysics.get_nusselt(TURBULENT_RE, pr, d_h, length)
            for v in np.geomspace(nu_a, nu_b, n + 1)[1:-1]:
                re = LAMINAR_RE + (v - _NU_LAMINAR) / (nu_t - _NU_LAMINAR) * (TURBULENT_RE
                                                                              - LAMINAR_RE)
                nodes.add(float(re * nb / c))
        else:
            n = max(1, int(math.ceil(math.log(b / a) / log_r)))
            nodes.update(float(v) for v in np.geomspace(a, b, n + 1)[1:-1])
    return np.array(sorted(nodes), dtype=float), [float(k) for k in kinks]


def _flat_fingerprint(flat: dict) -> tuple:
    """The scalar parameters of ``flat`` but the flow, length and borehole count (the
    resistances of two flats with the same fingerprint, flow and length agree)."""
    skip = ("flow_rate_fluid", "length", "number_of_boreholes")
    items = []
    for k, v in flat.items():
        if k in skip:
            continue
        if isinstance(v, (bool, int, float, np.integer, np.floating)):
            items.append((str(k), float(v)))
    return tuple(sorted(items))


def _pchip_at(xn: np.ndarray, y: np.ndarray, xt: np.ndarray) -> np.ndarray:
    """Column j of ``y`` (n_nodes, n_cols) interpolated at ``xt[j]`` (PCHIP; linear for two
    nodes).  ``y`` may be (n_nodes,): one curve for every ``xt``."""
    i = np.clip(np.searchsorted(xn, xt) - 1, 0, len(xn) - 2)
    one = y.ndim == 1
    cols = np.zeros(xt.size, dtype=np.int64) if one else np.arange(xt.size)
    y2 = y[:, None] if one else y
    if len(xn) == 2:
        w = (xt - xn[i]) / (xn[i + 1] - xn[i])
        return (1.0 - w) * y2[i, cols] + w * y2[i + 1, cols]
    from scipy.interpolate import PchipInterpolator

    c = PchipInterpolator(xn, y2, axis=0).c
    dx = xt - xn[i]
    return ((c[0, i, cols] * dx + c[1, i, cols]) * dx + c[2, i, cols]) * dx + c[3, i, cols]


def variable_flow_delta(flat: dict, positions, load_w, time_sec, bhe_type: str, flow, length, *,
                        should_cancel: Optional[Callable[[], bool]] = None,
                        progress: Optional[Callable[[int, int], None]] = None,
                        res_cache: Optional[dict] = None) -> tuple:
    """``(delta, stats)``: the change of the outlet [K] of the variable ``flow`` against the
    constant design flow ``flat["flow_rate_fluid"]`` (the module notes).

    ``flow``: the total flow per step [kg/s] (:func:`flow_series`), 0 where the pump is
    off (delta 0 there).  When every pump-on flow is the design flow, delta is 0 without a
    class (``stats["classes"]`` 0).  ``should_cancel()`` is asked before every class
    (:class:`FlowCancelled`), ``progress(k, n)`` told after every class.  ``res_cache``:
    the resistance sets of a run, by (the flat's other parameters, node, round(L, 6)); a
    node of laminar flow in every channel shares one set ("laminar").  ``stats``:
    ``{"classes", "resistance_sets", "seconds"}``.
    """
    from optigeos_v2.src.FLS_classes import (BHEAnalyticalSolution, BHEFieldSolver,
                                             per_borehole_params)

    from .simulation_service import build_resistances

    t0 = time.perf_counter()
    q = np.asarray(load_w, dtype=float).ravel()
    m = np.asarray(flow, dtype=float).ravel()
    pos = np.asarray(positions, dtype=float).reshape(-1, 2)
    nb = len(pos)
    length = float(length)
    m_d = float(flat["flow_rate_fluid"])
    cp = float(flat["specific_heat_capacity_fluid"])
    on = m > 0.0
    delta = np.zeros(q.size, dtype=float)
    if not on.any() or np.all(np.abs(m[on] - m_d) <= 1e-12 * m_d):
        return delta, {"classes": 0, "resistance_sets": 0,
                       "seconds": time.perf_counter() - t0}
    m_lo = float(np.min(m[on]))
    m_hi = max(m_d, float(np.max(m[on])))
    nodes, kinks = flow_nodes(m_lo, m_hi, flat, bhe_type, nb, length)
    if not np.any(nodes == m_d):
        nodes = np.unique(np.append(nodes, m_d))
    k_d = int(np.flatnonzero(nodes == m_d)[0])
    cache = res_cache if res_cache is not None else {}
    finger = (bhe_type, nb, _flat_fingerprint(flat))
    channels = _channels(flat, bhe_type)
    used = set()
    g_rows, psi = [], []
    t_design = None
    n = int(nodes.size)
    for k, m_k in enumerate(nodes):
        if should_cancel is not None and should_cancel():
            raise FlowCancelled()
        m_k = float(m_k)
        f = dict(flat, flow_rate_fluid=m_k, number_of_boreholes=nb, length=length)
        laminar = max(c * m_k / nb for c, _d in channels) < LAMINAR_RE
        node_key = "laminar" if laminar else round(m_k / nb, 12)
        key = (finger, node_key, round(length, 6))
        used.add(key)
        if key not in cache:
            cache[key] = build_resistances(f, bhe_type, nb, length)
        solution = BHEAnalyticalSolution(per_borehole_params(f, nb), cache[key])
        solver = BHEFieldSolver(q, f, None, solution, output_celsius=False)
        out = solver.calculate_avg_outlet_fluid(length, pos, time_sec)
        t_k = np.asarray(getattr(out, "magnitude", out), dtype=float).ravel()
        psi_k = float(solver._psi_func(length))
        if k == k_d:
            t_design = t_k
        g_rows.append(t_k + (psi_k - 1.0) * q / (m_k * cp))
        psi.append(psi_k)
        if progress is not None:
            try:
                progress(k + 1, n)
            except Exception:
                pass
    g = np.array(g_rows)
    psi = np.array(psi)
    lx = np.log(nodes)
    m_t = np.where(on, m, m_d)
    x = np.log(m_t)
    g_hat = np.zeros(q.size)
    psi_hat = np.ones(q.size)
    edges = [lx[0]] + [math.log(kk) for kk in kinks] + [lx[-1]]
    for a, b in zip(edges[:-1], edges[1:]):
        sn = (lx >= a - 1e-12) & (lx <= b + 1e-12)
        st = on & (x >= a - 1e-12) & (x <= b + 1e-12)
        if not st.any() or sn.sum() < 2:
            continue
        xn, xt = lx[sn], x[st]
        g_hat[st] = _pchip_at(xn, g[sn][:, st], xt)
        psi_hat[st] = _pchip_at(xn, psi[sn], xt)
    t_var = g_hat - (psi_hat - 1.0) * q / (m_t * cp)
    delta[on] = t_var[on] - t_design[on]
    delta[on & (m == m_d)] = 0.0
    return delta, {"classes": n, "resistance_sets": len(used),
                   "seconds": time.perf_counter() - t0}


# ---------------------------------------------------------------------------
# metadata["flow"] and the notes
# ---------------------------------------------------------------------------
def _plain(value):
    if value is None:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    value = float(value)
    return value if math.isfinite(value) else None


def _extremes(series, mask=None) -> tuple:
    """``(min, max)`` of the finite values of ``series`` (where ``mask``); (None, None)."""
    if series is None:
        return None, None
    if isinstance(series, (tuple, list)) and len(series) == 2 and np.ndim(series[0]) == 0:
        return _plain(series[0]), _plain(series[1])
    v = np.asarray(series, dtype=float).ravel()
    keep = np.isfinite(v)
    if mask is not None and np.size(mask) == v.size:
        keep &= np.asarray(mask, dtype=bool)
    if not keep.any():
        return None, None
    return float(np.min(v[keep])), float(np.max(v[keep]))


def flow_info(flat: dict, bhe_type: str, nb, load_w, *, length, fc: Optional[FlowControl] = None,
              flow=None, rb=None, stats: Optional[dict] = None, reason: Optional[str] = None,
              outlet_constant=None, outlet=None, peaks=None, step_h=None,
              profile_h=None) -> dict:
    """``metadata["flow"]`` of a run (plain JSON).

    ``flat``: the run's flat parameters (``flow_rate_fluid`` the total design flow);
    ``nb``: boreholes; ``load_w``: the ground load per step [W]; ``fc``: the flow control
    (None: a constant flow); ``flow``: the variable flow per step (:func:`flow_series`;
    None: the constant design flow); ``rb``: the borehole resistance at the design flow
    [m·K/W]; ``stats``: of :func:`variable_flow_delta`; ``reason``: of
    :func:`applicability` when ``fc.variable`` is not used.  ``outlet_constant``: the
    outlet [°C] at the constant design flow (a series or ``(min, max)``); ``outlet``: the
    reported outlet [°C] of the variable flow; ``peaks``: the peak loads of a monthly
    profile (the spreads at the peaks of a constant flow); ``step_h`` / ``profile_h``: the
    run's step and the profile's resolution [h] (the note of a variable flow not used).

    Keys: "mode" ("constant", "variable", "variable_not_applied"), "reason",
    "design_kg_s", "per_borehole_kg_s", "re_design", "rb_design", "laminar",
    "spread_heat_k", "spread_cool_k", "spread_at_heat_peak_k", "spread_at_cool_peak_k";
    variable only: "min_fraction", "min_kg_s" (total), "pump_on_share", "at_min_share"
    and "laminar_share" (of the pump-on steps), "re_min", "laminar_below_kg_s" (per
    BHE), "transit_min_minutes", "classes", "resistance_sets", "seconds",
    "outlet_constant_min", "outlet_constant_max", "outlet_min", "outlet_max" (pump-on);
    "variable_not_applied" also "step_h" and "profile_h".  "laminar": Re per pipe < 2300
    at the design flow (constant), in any pump-on step (variable).
    """
    m_d = float(flat["flow_rate_fluid"])
    cp = float(flat["specific_heat_capacity_fluid"])
    nb = max(1, int(nb))
    per = m_d / nb
    re_d = float(pipe_reynolds(flat, bhe_type, per))
    q = np.asarray(load_w, dtype=float).ravel()
    variable_on = fc is not None and fc.variable
    if flow is not None:
        mode = "variable"
    elif variable_on:
        mode = "variable_not_applied"
    else:
        mode = "constant"
    m = np.asarray(flow, dtype=float).ravel() if flow is not None else None

    # the spread at the largest heating and cooling load
    spread_heat_peak = spread_cool_peak = None
    if q.size and np.isfinite(q).any():
        qf = np.where(np.isfinite(q), q, 0.0)
        if m is not None and m.size == q.size:
            k_h, k_c = int(np.argmax(qf)), int(np.argmin(qf))
            if qf[k_h] > 0.0 and m[k_h] > 0.0:
                spread_heat_peak = qf[k_h] / (m[k_h] * cp)
            if qf[k_c] < 0.0 and m[k_c] > 0.0:
                spread_cool_peak = -qf[k_c] / (m[k_c] * cp)
        else:
            heat, cool = design_loads_w(qf, peaks)
            if (heat > 0.0 or cool > 0.0) and not m_d * cp > 0.0:
                # (a ZeroDivisionError before batch P1)
                from ..errors import InputError

                raise InputError(ui_text("The volume flow must be greater than 0."))
            if heat > 0.0:
                spread_heat_peak = heat / (m_d * cp)
            if cool > 0.0:
                spread_cool_peak = cool / (m_d * cp)
    info = {
        "mode": mode,
        "reason": reason if mode == "variable_not_applied" else None,
        "design_kg_s": m_d,
        "per_borehole_kg_s": per,
        "re_design": re_d,
        "rb_design": _plain(rb),
        "laminar": bool(re_d < LAMINAR_RE),
        "spread_heat_k": None if fc is None else float(fc.spread_heat_k),
        "spread_cool_k": None if fc is None else float(fc.spread_cool_k),
        "spread_at_heat_peak_k": _plain(spread_heat_peak),
        "spread_at_cool_peak_k": _plain(spread_cool_peak),
    }
    if mode == "variable_not_applied":
        info["step_h"] = _plain(step_h)
        info["profile_h"] = _plain(profile_h)
    if mode != "variable":
        return info
    fraction = float(fc.min_fraction) if fc is not None else float("nan")
    m_min = fraction * m_d
    on = m > 0.0
    stats = stats or {}
    info.update(min_fraction=_plain(fraction), min_kg_s=_plain(m_min),
                pump_on_share=float(np.mean(on)) if on.size else 0.0)
    if on.any():
        m_on = m[on]
        re_on = np.asarray(pipe_reynolds(flat, bhe_type, m_on / nb), dtype=float)
        lowest = float(np.min(m_on))
        info.update(
            at_min_share=float(np.mean(m_on <= m_min * (1.0 + 1e-12))),
            laminar_share=float(np.mean(re_on < LAMINAR_RE)),
            re_min=float(pipe_reynolds(flat, bhe_type, lowest / nb)),
            transit_min_minutes=_plain(transit_minutes(flat, bhe_type, length, lowest / nb)),
        )
    else:
        info.update(at_min_share=0.0, laminar_share=0.0, re_min=None, transit_min_minutes=None)
    lo0, hi0 = _extremes(outlet_constant)
    lo, hi = _extremes(outlet, on)
    info.update(
        laminar_below_kg_s=laminar_flow_per_bhe(flat, bhe_type),
        classes=int(stats.get("classes") or 0),
        resistance_sets=int(stats.get("resistance_sets") or 0),
        seconds=_plain(stats.get("seconds")),
        outlet_constant_min=lo0, outlet_constant_max=hi0,
        outlet_min=lo, outlet_max=hi,
    )
    info["laminar"] = bool(info["laminar_share"] > 0.0)
    return info


def _not_applied_what(info: dict) -> str:
    reason = info.get("reason")
    if reason == "convention":
        return ui_text("the legacy flow convention of the joint run")
    if reason == "step":
        step = info.get("step_h")
        if step is None:
            return ui_text("a time step longer than 1 h")
        return ui_text("a {step} time step").format(step=step_label(step))
    profile = info.get("profile_h")
    if profile is None:
        return ui_text("a load profile without hourly values")
    return resolution_label(int(round(float(profile))))


def flow_notes(info: Optional[dict]) -> list:
    """The run notes of ``metadata["flow"]``: the variable flow (N2, and N4 when the fluid
    needs longer than :data:`TRANSIT_NOTE_MIN` through a borehole at the minimum flow), or
    why it is not used (N3); [] for a constant flow."""
    if not info:
        return []
    mode = info.get("mode")
    if mode == "variable_not_applied":
        return [ui_text("Variable flow needs an hourly load profile and a 1-h time step. This run "
                        "uses {what}, so it keeps the constant design flow of {flow:.3f} "
                        "kg/s.").format(what=_not_applied_what(info),
                                        flow=float(info.get("design_kg_s") or 0.0))]
    if mode != "variable":
        return []
    per_min = float(info.get("min_fraction") or 0.0) * float(info.get("per_borehole_kg_s") or 0.0)
    note = ui_text("Variable flow at a fixed spread: the pump runs in {on:.0%} of the hours, "
                   "{atmin:.0%} of them at the minimum flow ({mmin:.3f} kg/s per borehole). "
                   "Hours without a ground load count as pump off and are not checked against "
                   "the limits.").format(on=float(info.get("pump_on_share") or 0.0),
                                         atmin=float(info.get("at_min_share") or 0.0),
                                         mmin=per_min)
    values = [info.get(k) for k in ("outlet_min", "outlet_max", "outlet_constant_min",
                                    "outlet_constant_max")]
    if all(v is not None for v in values):
        note += " " + ui_text("Borehole outlet {lo:.2f} … {hi:.2f} °C; with the constant design "
                              "flow it would be {lo0:.2f} … {hi0:.2f} °C.").format(
            lo=values[0], hi=values[1], lo0=values[2], hi0=values[3])
    notes = [note]
    transit = info.get("transit_min_minutes")
    if transit is not None and float(transit) > TRANSIT_NOTE_MIN:
        notes.append(ui_text("At the minimum flow the fluid needs about {t:.0f} min to pass "
                             "through a borehole, longer than the 1-h step: the temperatures at "
                             "the minimum flow are approximate (the model treats the borehole as "
                             "steady within each hour).").format(t=float(transit)))
    return notes


def laminar_note(info: Optional[dict]) -> Optional[str]:
    """The laminar warning of ``metadata["flow"]`` (N5 for a constant flow with Re per pipe
    < 2300, N6 for a variable flow with laminar pump-on hours); None otherwise."""
    if not info:
        return None
    if info.get("mode") == "variable":
        share = float(info.get("laminar_share") or 0.0)
        if share <= 0.0:
            return None
        re_min = info.get("re_min")
        return ui_text("Laminar flow in the borehole pipes in {share:.0%} of the pump-on hours: "
                       "below {lam:.3f} kg/s per borehole the Reynolds number per pipe is under "
                       "2300 (Re {red:.0f} at the design flow, {remin:.0f} at the minimum flow). "
                       "The borehole resistance is then that of laminar flow.").format(
            share=share, lam=float(info.get("laminar_below_kg_s") or 0.0),
            red=float(info.get("re_design") or 0.0),
            remin=float(re_min if re_min is not None else 0.0))
    re_d = info.get("re_design")
    if re_d is None or not float(re_d) < LAMINAR_RE:
        return None
    per = float(info.get("per_borehole_kg_s") or 0.0)
    rb = info.get("rb_design")
    if rb is None:
        return ui_text("Laminar flow in the borehole pipes: Re = {re:.0f} per pipe at {per:.3f} "
                       "kg/s per borehole (turbulent from about 2300). The borehole resistance is "
                       "that of laminar flow; a higher flow gives turbulent flow and better heat "
                       "transfer.").format(re=float(re_d), per=per)
    return ui_text("Laminar flow in the borehole pipes: Re = {re:.0f} per pipe at {per:.3f} kg/s "
                   "per borehole (turbulent from about 2300). The borehole resistance is that of "
                   "laminar flow (Rb = {rb:.3f} m·K/W); a higher flow gives turbulent flow and "
                   "better heat transfer.").format(re=float(re_d), per=per, rb=float(rb))


__all__ = [
    "LAMINAR_RE", "TURBULENT_RE", "NODE_RATIO", "PUMP_OFF_REL", "TRANSIT_NOTE_MIN",
    "FlowCancelled", "pump_on", "flow_series", "pipe_reynolds", "laminar_flow_per_bhe",
    "transit_minutes", "flow_nodes", "variable_flow_delta", "inlet_of", "applicability",
    "flow_info", "flow_notes", "laminar_note",
]
