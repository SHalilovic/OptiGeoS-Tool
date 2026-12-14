# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of where the fluid limits apply (batch P1, OW-01 / V-03; about 1.5 min).

    python test/checks/fluid_reference_check.py            # every part
    python test/checks/fluid_reference_check.py s1 core    # some parts
    python test/checks/fluid_reference_check.py --design   # + S2_systemdesign with "inlet"

T_min / T_max apply to the BHE outlet ("outlet", the default and the behaviour before),
the BHE inlet ("inlet") or the mean fluid temperature ("mean"):
``T_checked = T_out - w q / (m c_p)`` (``backend.models.fluid_reference``).  Parts:

* ``labels`` (7): the label texts of the three references (B-07b), ``short`` / ``point``,
  ``normalise`` / ``weight``, the reference-aware violation texts (the "invalid" entry
  kept), the length-search message;
* ``s1`` (1, 2): S1_simulation simulated with each reference: the inlet identity
  ``T_out - shift_series(q, m c_p, "inlet") == T_in`` exactly, ``checked`` (the mean is the
  average), the variable-flow shift against ``flow_control.inlet_of``; ``_check_limits``
  readings = min/max of the matching series, ``metadata["limits"]["fluid_reference"]``;
* ``s5`` (2): S5_monthly_peaks (190 peak events): the readings include the peaks of the
  matching temperature;
* ``record`` (6): result records keep the reference and the exact extremes of the checked
  temperature (also with a variable flow); a record without the key decodes as "outlet";
  an outlet record is the one of before;
* ``core`` (4): the core's critical index on S1 is 343 for the outlet and 342 for the inlet
  (``CoupledOptimizationManager._find_peak_index``, ``OptimizationManager``,
  ``helpers.find_critical_temperature_indices``, ``multipop.critical_indices``; E-space with
  events); the bounds per row; the coupled-1D length search of S2_length bit-identical with
  ``fluid_shift`` None / no argument / zeros;
* ``length`` (3): S2_length with "inlet": the final inlet max <= T_max + LIMIT_TOL_K and
  L >= 55 m (prototype 55 m); with "outlet" L equals expected.json; with "mean" the length
  lies between (PL-LIMIT: outlet <= mean <= inlet);
* ``joint`` (5): S3_multi_simulation and S3_multi_length with one system at the outlet and
  one at the inlet: the per-system readings are those of the right series;
* ``--design``: S2_systemdesign (coupled 1D, NLP with shifted bounds and the exchange of
  critical hours) with "inlet": no limit broken at the inlet (about 40 s more).

Exit code 1 on a failed check.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import time
import types

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
os.chdir(ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
TMP = tempfile.mkdtemp(prefix="optigeos_fluid_reference_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)

PARTS = ("labels", "s1", "s5", "record", "core", "length", "joint")
STAGE = os.path.join(ROOT, "test", "stage_checks")
FAILED = []
_CACHE = {}


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==", flush=True)


def _project(name):
    return run_checks._load_project(os.path.join(STAGE, name + ".optigeos"))


def _sim_config(name, ref, soil_field=False):
    """The simulation configuration of stage project ``name`` as the app builds it, with
    ``fluid_reference`` ``ref`` (no soil map: faster)."""
    from gui.core import gui_adapter

    project = _project(name)
    states = run_checks._plant_states(project, "1")
    start, years, operate, plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants)
    cfg.compute_soil_field = soil_field
    cfg.fluid_reference = ref
    return cfg


def _simulate(name, ref):
    from backend.services.simulation_service import run_simulation

    key = (name, ref)
    if key not in _CACHE:
        cfg = _sim_config(name, ref)
        t = time.perf_counter()
        res = run_simulation(cfg)
        print(f"      ({name}, {ref}: {time.perf_counter() - t:.1f} s)", flush=True)
        _CACHE[key] = (cfg, res)
    return _CACHE[key]


def _opt_config(name, ref):
    from gui.core import gui_adapter

    project = _project(name)
    states = run_checks._plant_states(project, "1")
    _s, _y, operate, _p = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    cfg.fluid_reference = ref
    return cfg


def _mcp(cfg):
    from backend.adapters import params_builder

    flat = params_builder.flatten_parameters(cfg.parameters)
    return float(flat["flow_rate_fluid"]) * float(flat["specific_heat_capacity_fluid"]), flat


def _series(res, ref):
    """The matching series of a result, independently of fluid_reference.checked."""
    out = np.asarray(res.outlet_temperature, float)
    inl = np.asarray(res.inlet_temperature, float)
    return {"outlet": out, "inlet": inl, "mean": 0.5 * (out + inl)}[ref]


def _peaks(res, ref):
    p = res.peaks
    return {"outlet": p.outlet, "inlet": p.inlet, "mean": 0.5 * (p.outlet + p.inlet)}[ref]


# --------------------------------------------------------------------------- labels
def part_labels():
    section("(7) labels, violation texts")
    from backend.i18n import in_english
    from backend.models import fluid_reference as fr
    from backend.services import optimization_service as osvc

    want = {
        ("outlet", "min"): "Min. fluid temperature at the BHE outlet (heat pump inlet)",
        ("outlet", "max"): "Max. fluid temperature at the BHE outlet (heat pump inlet)",
        ("outlet", "plain"): "Fluid temperature at the BHE outlet (heat pump inlet)",
        ("inlet", "min"): "Min. fluid temperature at the BHE inlet (heat pump outlet)",
        ("inlet", "max"): "Max. fluid temperature at the BHE inlet (heat pump outlet)",
        ("inlet", "plain"): "Fluid temperature at the BHE inlet (heat pump outlet)",
        ("mean", "min"): "Min. mean fluid temperature",
        ("mean", "max"): "Max. mean fluid temperature",
        ("mean", "plain"): "Mean fluid temperature",
    }
    bad = [(k, in_english(fr.label(*k))) for k, v in want.items() if in_english(fr.label(*k)) != v]
    check(not bad, f"label(ref, kind): the 9 English texts as specified {bad or ''}")
    bad = [k for k, v in want.items()
           if in_english(fr.label(*k, peaks=True)) != v + " (incl. peak loads)"]
    check(not bad, f"label(..., peaks=True) appends ' (incl. peak loads)' {bad or ''}")
    check([in_english(fr.short(r)) for r in fr.REFERENCES] == ["BHE outlet", "BHE inlet", "mean fluid"],
          "short(): 'BHE outlet' / 'BHE inlet' / 'mean fluid'")
    check([in_english(fr.point(r)) for r in fr.REFERENCES]
          == ["BHE outlet (heat pump inlet)", "BHE inlet (heat pump outlet)", "Mean fluid temperature"],
          "point(): the three choices")
    check(fr.label(None, "min") == fr.label("outlet", "min") and fr.label("bogus", "max")
          == fr.label("outlet", "max"), "label of None / an unknown reference: the outlet's")
    check([fr.normalise(v) for v in (None, "", "INLET", " mean ", "x", 3)]
          == ["outlet", "outlet", "inlet", "mean", "outlet", "outlet"], "normalise()")
    check([fr.weight(r) for r in ("outlet", "inlet", "mean", None)] == [0.0, 1.0, 0.5, 0.0],
          "weight(): 0 / 1 / 0.5 (None: 0)")
    check(fr.of_metadata({}) == "outlet" and fr.of_metadata({"limits": {"t_min": 0}}) == "outlet"
          and fr.of_metadata({"limits": {"fluid_reference": "inlet"}}) == "inlet",
          "of_metadata(): a result without the key is the outlet")
    try:
        fr.label("inlet", "middle")
        ok = False
    except ValueError:
        ok = True
    check(ok, "label(kind='middle') raises ValueError")

    con = {"T_min": 273.15 - 3.0, "T_max": 273.15 + 40.0, "Delta_T_max_border": 3.0}
    r = {"t_out_min": -4.0, "t_out_max": 41.0}
    v_out = osvc.limit_violations(r, con, soil=False)
    v_in = osvc.limit_violations(r, con, soil=False, reference="inlet")
    v_mean = osvc.limit_violations(r, con, soil=False, reference="mean")
    check([d["kind"] for d in v_in] == ["T_min", "T_max"] and all(d.get("reference") == "inlet" for d in v_in)
          and not any("reference" in d for d in v_out),
          "limit_violations: 'reference' only on entries of the inlet / mean")
    t_out = in_english(osvc.violations_text(v_out))
    t_in = in_english(osvc.violations_text(v_in))
    t_mean = in_english(osvc.violations_text(v_mean))
    check(t_out == "Outlet temperature -4.00 °C < T_min -3 °C; Outlet temperature 41.00 °C > T_max 40 °C",
          f"violations_text, outlet as before: {t_out!r}")
    check(t_in == ("Fluid temperature at the BHE inlet -4.00 °C < T_min -3 °C; "
                   "Fluid temperature at the BHE inlet 41.00 °C > T_max 40 °C"),
          f"violations_text, inlet: {t_in!r}")
    check(t_mean == "Mean fluid temperature -4.00 °C < T_min -3 °C; Mean fluid temperature 41.00 °C > T_max 40 °C",
          f"violations_text, mean: {t_mean!r}")
    v_nan = osvc.limit_violations({"t_out_min": float("nan"), "t_out_max": 10.0}, con, soil=False,
                                  reference="inlet")
    check(len(v_nan) == 1 and v_nan[0]["kind"] == "invalid" and v_nan[0]["limit"] is None,
          "a NaN reading stays an 'invalid' entry (U2) with the reference")
    stop = osvc._LengthStop(150.0, "infeasible", 1.5, 150.0, "Tmax", 3, (50.0, 150.0))
    msg_in = in_english(osvc._length_message(stop, {"L_min": 50, "L_max": 150}, "inlet"))
    msg_out = in_english(osvc._length_message(stop, {"L_min": 50, "L_max": 150}))
    check("(BHE inlet)" in msg_in and "outlet" in msg_out and "BHE inlet" not in msg_out,
          f"length-search message names the point: {msg_in!r}")


# --------------------------------------------------------------------------- S1
def part_s1():
    section("(1)(2) S1_simulation with each reference")
    from backend.models import fluid_reference as fr
    from backend.services.flow_control import inlet_of

    cfg, res = _simulate("S1_simulation", "outlet")
    check(bool(cfg.check_limits), "S1 as the app builds it checks the limits")
    q = cfg.build_full_demand()
    mcp, flat = _mcp(cfg)
    out = np.asarray(res.outlet_temperature, float)
    inl = np.asarray(res.inlet_temperature, float)
    s_in = fr.shift_series(q, mcp, "inlet")
    d = float(np.max(np.abs(out - s_in - inl)))
    check(d == 0.0, f"T_out - shift_series(q, m c_p, 'inlet') == T_in exactly (max |diff| {d:g} K)")
    print(f"      shift q/(m c_p): {s_in.min():.3f} ... {s_in.max():.3f} K "
          f"(m c_p {mcp / 1000:.2f} kW/K; analysis -4.20 ... +1.95 K)")
    check(fr.shift_series(q, mcp, "outlet") is None, "shift_series of the outlet: None")
    check(fr.checked(out, inl, "outlet") is out and fr.checked(out, inl, "inlet") is inl,
          "checked(): the outlet / the inlet itself")
    mean = fr.checked(out, inl, "mean")
    check(np.array_equal(mean, 0.5 * (out + inl)), "checked(..., 'mean') == (T_out + T_in) / 2")
    dm = float(np.max(np.abs(out - fr.shift_series(q, mcp, "mean") - mean)))
    check(dm < 1e-12, f"T_out - shift_series(q, m c_p, 'mean') == the mean (max |diff| {dm:.1e} K)")
    # the variable flow: w q / (m(t) c_p) on the pump-on steps, 0 elsewhere
    rng = np.random.default_rng(3)
    m_d, cp = float(flat["flow_rate_fluid"]), float(flat["specific_heat_capacity_fluid"])
    flow = np.where(rng.random(q.size) < 0.2, 0.0, m_d * rng.uniform(0.3, 1.0, q.size))
    sv = fr.shift_series(q, m_d * cp, "inlet", flow=flow, cp=cp)
    sv2 = fr.shift_series(q, m_d * cp, "inlet", flow=flow, design_flow=m_d)
    ref_in = inlet_of(out, q, flow, m_d, cp)
    on = flow > 0
    check(np.array_equal((out - sv)[on], ref_in[on]) and np.all(sv[~on] == 0.0),
          "variable flow: T_out - shift == flow_control.inlet_of on pump-on steps, shift 0 elsewhere")
    check(np.allclose(sv, sv2, rtol=1e-12, atol=1e-15),
          "variable flow: cp from the design flow gives the same shift")
    sm = fr.shift_series(q, m_d * cp, "mean", flow=flow, cp=cp)
    check(np.allclose(sm, 0.5 * sv, rtol=0, atol=1e-15), "variable flow: the mean's shift is half")

    for ref in ("outlet", "inlet", "mean"):
        _cfg, r = _simulate("S1_simulation", ref)
        meta = r.metadata
        rd = meta.get("final_readings") or {}
        series = _series(r, ref)
        lo, hi = float(np.min(series)), float(np.max(series))
        check(r.fluid_reference == ref and rd.get("t_out_min") == lo and rd.get("t_out_max") == hi,
              f"{ref}: readings = min/max of the {ref} series ({lo:.3f} / {hi:.3f} °C)")
        has = "fluid_reference" in (meta.get("limits") or {})
        check(has == (ref != "outlet") and fr.of_metadata(meta) == ref,
              f"{ref}: metadata['limits']['fluid_reference'] "
              f"{'= ' + ref if ref != 'outlet' else 'absent (the outlet)'}")
        if ref == "outlet":
            check(rd["t_out_min"] == r.min_mean_fluid_temperature
                  and rd["t_out_max"] == r.max_mean_fluid_temperature
                  and np.array_equal(r.outlet_temperature, res.outlet_temperature),
                  "outlet: readings = min/max_mean_fluid_temperature, as before")
        else:
            check(np.array_equal(r.outlet_temperature, res.outlet_temperature)
                  and r.min_mean_fluid_temperature == res.min_mean_fluid_temperature,
                  f"{ref}: the outlet series and its KPIs are unchanged")
    _c, r_in = _simulate("S1_simulation", "inlet")
    i_out, i_in = int(np.argmin(out)), int(np.argmin(r_in.inlet_temperature))
    check((i_out, i_in) == (343, 342), f"S1: argmin outlet = {i_out} (343), argmin inlet = {i_in} (342)")


# --------------------------------------------------------------------------- S5
def part_s5():
    section("(2) S5_monthly_peaks: the readings include the peak loads")
    for ref in ("outlet", "inlet", "mean"):
        _cfg, r = _simulate("S5_monthly_peaks", ref)
        rd = r.metadata.get("final_readings") or {}
        series, at_peaks = _series(r, ref), _peaks(r, ref)
        lo = float(min(np.nanmin(series), np.nanmin(at_peaks)))
        hi = float(max(np.nanmax(series), np.nanmax(at_peaks)))
        check(rd.get("t_out_min") == lo and rd.get("t_out_max") == hi
              and r.min_checked_temperature == lo and r.max_checked_temperature == hi,
              f"{ref}: readings = min/max over the series and the {len(r.peaks)} peaks "
              f"({lo:.3f} / {hi:.3f} °C)")
        check(np.array_equal(r.peaks.checked(ref), at_peaks), f"{ref}: PeakResult.checked")
        if ref == "inlet":
            print(f"      inlet at the peaks {np.nanmin(at_peaks):.3f} ... {np.nanmax(at_peaks):.3f} °C "
                  f"(analysis 7.318 ... 25.531 °C)")


# --------------------------------------------------------------------------- records
def part_record():
    section("(6) result records")
    from backend.io import result_record as rr
    from backend.models.results import SimulationResult

    _cfg, r_out = _simulate("S1_simulation", "outlet")
    enc_out = rr.encode_simulation(r_out)
    check("reference" not in enc_out["series"] and "checked_min" not in enc_out["series"],
          "outlet: no 'reference' / 'checked_*' in the series")
    plain = rr.encode_series(r_out.time_years, r_out.inlet_temperature, r_out.outlet_temperature)
    check(json.dumps(plain, sort_keys=True) == json.dumps(enc_out["series"], sort_keys=True),
          "outlet: the series is the one encode_series wrote before (no reference argument)")
    dec = rr.decode_simulation(json.loads(json.dumps(enc_out)))
    check(dec.fluid_reference == "outlet"
          and dec.min_mean_fluid_temperature == r_out.min_mean_fluid_temperature,
          "outlet: decodes as 'outlet', the outlet KPIs bit-identical")
    for ref in ("inlet", "mean"):
        _cfg, r = _simulate("S1_simulation", ref)
        enc = json.loads(json.dumps(rr.encode_simulation(r)))
        dec = rr.decode_simulation(enc)
        check(enc["series"].get("reference") == ref and dec.fluid_reference == ref,
              f"{ref}: the record keeps the reference")
        check(dec.min_checked_series == r.min_checked_series
              and dec.max_checked_series == r.max_checked_series
              and dec.min_mean_fluid_temperature == r.min_mean_fluid_temperature
              and dec.max_mean_fluid_temperature == r.max_mean_fluid_temperature,
              f"{ref}: checked and outlet extremes bit-identical after decoding "
              f"({dec.min_checked_series:.6f} / {dec.max_checked_series:.6f} °C, "
              f"{len(rr.unpack(enc['series']['t']))} of {r.outlet_temperature.size} samples)")
        old = copy.deepcopy(enc)
        for key in ("reference", "checked_min", "checked_max"):
            old["series"].pop(key, None)
        old_dec = rr.decode_simulation(old)
        check(old_dec.fluid_reference == "outlet" and rr.series_reference(old["series"]) == "outlet",
              f"{ref}: a record without the key decodes as 'outlet'")
    # a variable flow (pump-off steps), synthetic: the checked extremes over pump-on steps only
    rng = np.random.default_rng(7)
    n = 20000
    t = np.arange(n) / 8760.0
    out = 10.0 + 5.0 * np.sin(np.arange(n) / 300.0) + rng.normal(0, 0.3, n)
    q = 20000.0 * np.sin(np.arange(n) / 300.0 + 0.4)
    flow = np.where(np.abs(q) < 3000.0, 0.0, 2.0 + rng.random(n))
    inl = out.copy()
    on = flow > 0
    inl[on] = out[on] - q[on] / (flow[on] * 4000.0)
    inl[~on] = -50.0     # a pump-off value far outside: never an extreme
    for ref in ("inlet", "mean"):
        r = SimulationResult(time_years=t, inlet_temperature=inl, outlet_temperature=out,
                             positions=np.zeros((1, 2)), length=100.0, years=3, n_boreholes=1,
                             soil_field=None, run_dir=None, runtime_seconds=0.0, metadata={},
                             flow_rate=flow, fluid_reference=ref)
        dec = rr.decode_simulation(json.loads(json.dumps(rr.encode_simulation(r))))
        check(dec.min_checked_series == r.min_checked_series
              and dec.max_checked_series == r.max_checked_series
              and dec.min_outlet_series == r.min_outlet_series,
              f"variable flow, {ref}: checked extremes bit-identical (pump-on steps only)")


# --------------------------------------------------------------------------- core
class _StubSolver:
    """A field solver whose outlet is a given series (the critical-index paths)."""

    def __init__(self, T):
        self.T = np.asarray(T, float)

    def calculate_avg_outlet_fluid(self, L, positions, time_sec):
        return self.T.copy()


def part_core():
    section("(4) core: critical indices on T - s, bounds, bit-identical with None")
    from backend.models import fluid_reference as fr
    from optigeos_v2.gradients.coupled_optimization_manager import (CoupledOptimizationManager,
                                                                    LengthOnlyOptimizer)
    from optigeos_v2.multipop import multipop_optimization as mpo
    from optigeos_v2.src.helpers import find_critical_temperature_indices
    from optigeos_v2.src.optimization_manager import OptimizationManager

    cfg, res = _simulate("S1_simulation", "outlet")
    q = cfg.build_full_demand()
    mcp, _flat = _mcp(cfg)
    T = np.asarray(res.outlet_temperature, float) + 273.15
    s = fr.shift_series(q, mcp, "inlet")
    pos = np.zeros((2, 2))
    stub = _StubSolver(T)
    host = types.SimpleNamespace(time_sec=np.arange(T.size))
    factory = lambda L, p: stub  # noqa: E731
    a = CoupledOptimizationManager._find_peak_index(host, factory, 100.0, pos)
    b = CoupledOptimizationManager._find_peak_index(host, factory, 100.0, pos, None, None)
    c = CoupledOptimizationManager._find_peak_index(host, factory, 100.0, pos, None, s)
    check(a == b and a[0] == 343 and c[0] == 342,
          f"CoupledOptimizationManager._find_peak_index: outlet {a} (None {b}), inlet {c}")
    om = types.SimpleNamespace(solver=stub, time_sec=host.time_sec,
                               geo=types.SimpleNamespace(positions=pos), peaks=None, fluid_shift=None)
    OptimizationManager._find_peak_index(om)
    o1 = (om.min_index, om.max_index)
    om.fluid_shift = s
    OptimizationManager._find_peak_index(om)
    check(o1[0] == 343 and om.min_index == 342,
          f"OptimizationManager._find_peak_index: outlet {o1}, inlet ({om.min_index}, {om.max_index})")
    h0 = find_critical_temperature_indices(stub.calculate_avg_outlet_fluid, 1, 100, pos, None)
    h1 = find_critical_temperature_indices(stub.calculate_avg_outlet_fluid, 1, 100, pos, None, shift=s)
    check(int(h0[0]) == 343 and int(h1[0]) == 342, f"helpers.find_critical_temperature_indices: {h0} / {h1}")
    m0 = mpo.critical_indices(T[None, :])
    m1 = mpo.critical_indices(T[None, :], shift=None)
    m2 = mpo.critical_indices(T[None, :], shift={0: s})
    m3 = mpo.critical_indices(T[None, :], shift={1: s})     # another system: ignored
    check(m0 == m1 == m3 and m0[0][0] == 343 and m2[0][0] == 342,
          f"multipop.critical_indices: outlet {m0}, inlet {m2}")
    # E-space: a peak event becomes critical only on T - s
    Tn = np.array([[280.0, 279.0, 281.0, 283.0]])
    ev = {0: np.array([279.5, 284.0])}
    sE = np.array([0.0, 0.0, 0.0, 0.0, 1.0, -0.5])
    e0 = mpo.critical_indices(Tn, events=ev)
    e1 = mpo.critical_indices(Tn, events=ev, shift={0: sE})
    check(e0 == [[1, 5]] and e1 == [[4, 5]], f"multipop.critical_indices in E-space: {e0} -> {e1}")
    lb, ub = mpo._fluid_row_bounds([[4, 5], [], [1]], {0: (270.0, 300.0), 2: (271.0, 301.0)}, {0: sE})
    check(np.array_equal(lb, [271.0, 269.5, 271.0]) and np.array_equal(ub, [301.0, 299.5, 301.0]),
          f"multipop bounds per row: lb {lb.tolist()}, ub {ub.tolist()}")
    try:
        mpo.critical_indices(Tn, events=ev, shift={0: sE[:4]})
        ok = False
    except ValueError:
        ok = True
    check(ok, "a shift of the wrong length raises ValueError")

    # the coupled-1D length search of S2_length: None / no argument / zeros bit-identical
    from backend.callbacks.progress import OptimizationCallback
    from backend.services import optimization_service as osvc

    ocfg = _opt_config("S2_length", "outlet")
    flat = osvc.params_builder.flatten_parameters(ocfg.parameters)
    con = osvc._constraints(flat)
    demand = ocfg.build_full_demand()
    time_sec = ocfg.build_time_seconds(len(demand))
    run = osvc._Run(ocfg, flat, con, demand, time_sec, "coupled1d", "fixed", OptimizationCallback())
    src = ocfg.fixed_positions if ocfg.fixed_positions is not None else ocfg.start_positions
    if src is None:     # (S2_length has its table; a 5 x 5 grid otherwise)
        src = [(6.0 * i, 6.0 * j) for i in range(5) for j in range(5)]
    positions = np.asarray(src, float).reshape(-1, 2)
    fac = run._coupled1d_factory(len(positions), 100.0)
    shift_in = fr.shift_series(demand, run._mcp(), "inlet")
    t = time.perf_counter()
    out = {}
    for label, kw in (("no argument", {}), ("None", {"fluid_shift": None}),
                      ("zeros", {"fluid_shift": np.zeros(demand.size)}),
                      ("inlet", {"fluid_shift": shift_in})):
        lo = LengthOnlyOptimizer(fac, positions, time_sec, con, verbose=False, **kw)
        out[label] = [lo.residual_and_derivative(L) for L in (60.0, 80.0)]
    print(f"      ({time.perf_counter() - t:.1f} s)")
    same = all(out[k] == out["no argument"] for k in ("None", "zeros"))
    check(same, f"LengthOnlyOptimizer: R, dR/dL at 60 / 80 m bit-identical with None / zeros "
                f"{out['no argument']}")
    check(all(out["inlet"][i][0] > out["no argument"][i][0] and np.isfinite(out["inlet"][i][1])
              for i in range(2)),
          f"LengthOnlyOptimizer with the inlet: R larger (the inlet is hotter in cooling and "
          f"colder in heating), dR/dL finite {out['inlet']}")
    check(run.shift is None, "_Run.shift of the outlet: None (every path as before)")
    run_in = osvc._Run(_opt_config("S2_length", "inlet"), flat, con, demand, time_sec, "coupled1d",
                       "fixed", OptimizationCallback())
    check(run_in.shift is not None and np.array_equal(run_in.shift, shift_in),
          "_Run.shift of the inlet: q / (m c_p) of every step")


# --------------------------------------------------------------------------- length
def _length_run(ref):
    from backend.services.optimization_service import run_optimization

    cfg = _opt_config("S2_length", ref)
    t = time.perf_counter()
    res = run_optimization(cfg)
    print(f"      (S2_length, {ref}: L = {res.optimal_length:.2f} m, {time.perf_counter() - t:.1f} s)",
          flush=True)
    return cfg, res


def part_length():
    section("(3) S2_length: the length search, the final check and the correction")
    from backend.models import fluid_reference as fr
    from backend.services.final_check import LIMIT_TOL_K

    with open(os.path.join(STAGE, "expected.json"), encoding="utf-8") as fh:
        expected = json.load(fh)["S2_length"]["length_m"]
    lengths = {}
    for ref in ("outlet", "inlet", "mean"):
        cfg, res = _length_run(ref)
        meta = res.metadata
        sim = meta.get("simulation")
        lengths[ref] = float(res.optimal_length)
        t_max = float(meta["limits"]["t_max"])
        t_min = float(meta["limits"]["t_min"])
        check(sim is not None and sim.fluid_reference == ref and fr.of_metadata(meta) == ref,
              f"{ref}: the final simulation and metadata['limits'] carry the reference")
        if sim is None:
            continue
        series = _series(sim, ref)
        hi, lo = float(np.max(series)), float(np.min(series))
        rd = meta.get("final_readings") or {}
        check(hi <= t_max + LIMIT_TOL_K and lo >= t_min - LIMIT_TOL_K and not meta.get("violations"),
              f"{ref}: final {ref} {lo:.3f} ... {hi:.3f} °C within {t_min:g} ... {t_max:g} °C "
              f"(+ {LIMIT_TOL_K} K), no violation")
        check(abs(rd.get("t_out_max", np.nan) - hi) < 0.05,
              f"{ref}: final readings are the {ref} ({rd.get('t_out_max', float('nan')):.3f} °C)")
        if ref == "outlet":
            check(lengths[ref] == expected, f"outlet: L = {lengths[ref]:g} m = expected.json ({expected:g} m)")
        if ref == "inlet":
            check(lengths[ref] >= 55.0 - 1e-6, f"inlet: L = {lengths[ref]:g} m >= 55 m (prototype 55 m)")
            corr = meta.get("length_correction") or {}
            print(f"      length correction: {corr.get('from')} -> {corr.get('to')} m "
                  f"({corr.get('status')})")
    check(lengths["outlet"] <= lengths["mean"] <= lengths["inlet"],
          f"PL-LIMIT: outlet {lengths['outlet']:g} <= mean {lengths['mean']:g} <= inlet "
          f"{lengths['inlet']:g} m")


# --------------------------------------------------------------------------- joint
def _multi_config(name, refs):
    from gui.core import gui_adapter

    plants = run_checks._run_plants(_project(name))
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    cfg.compute_soil_field = False
    for s, ref in zip(cfg.systems, refs):
        s.fluid_reference = ref
    return cfg


def _window_values(r, ref):
    v = _series(r, ref)
    on = np.asarray(r.pump_on, bool) & np.isfinite(v)
    return float(np.min(v[on])), float(np.max(v[on]))


def part_joint():
    section("(5) joint runs: one system at the outlet, one at the inlet")
    from backend.models import fluid_reference as fr
    from backend.services.final_check import LIMIT_TOL_K
    from backend.services.multi_system_service import run_multi

    cfg = _multi_config("S3_multi_simulation", ["outlet", "inlet"])
    t = time.perf_counter()
    res = run_multi(cfg)
    print(f"      (S3_multi_simulation: {time.perf_counter() - t:.1f} s)")
    for X, ref in enumerate(("outlet", "inlet")):
        p = res.systems[X]
        lo, hi = _window_values(p, ref)
        rd = p.metadata.get("final_readings") or {}
        check(p.fluid_reference == ref and rd.get("t_out_min") == lo and rd.get("t_out_max") == hi
              and fr.of_metadata(p.metadata) == ref,
              f"simulation, system {X + 1} ({ref}): readings = its {ref} series "
              f"({lo:.3f} / {hi:.3f} °C), limits name the reference")

    cfg = _multi_config("S3_multi_length", ["inlet", "outlet"])
    last = {}

    def sink(progress):
        if getattr(progress, "iteration", None) is not None and getattr(progress, "systems", None):
            last["systems"] = progress.systems

    t = time.perf_counter()
    res = run_multi(cfg, progress_cb=sink)
    print(f"      (S3_multi_length: {time.perf_counter() - t:.1f} s, lengths "
          f"{[round(s['length'], 2) for s in res.metadata['systems']]} m; outlet-only: 50 / 100 m)")
    sim = res.metadata["simulation"]
    for X, ref in enumerate(("inlet", "outlet")):
        p = sim.systems[X]
        row = res.metadata["systems"][X]
        lo, hi = _window_values(p, ref)
        check(p.fluid_reference == ref and row["t_out_min"] == lo and row["t_out_max"] == hi,
              f"optimization, system {X + 1} ({ref}): per-system readings = its {ref} series "
              f"({lo:.3f} / {hi:.3f} °C)")
        check(("fluid_reference" in row["limits"]) == (ref != "outlet"),
              f"optimization, system {X + 1}: limits['fluid_reference'] "
              f"{'= ' + ref if ref != 'outlet' else 'absent'}")
    p1 = res.metadata["systems"][0]
    check(not res.metadata.get("violations") and p1["t_out_max"] <= p1["limits"]["t_max"] + LIMIT_TOL_K,
          f"optimization: no violation, system 1 inlet max {p1['t_out_max']:.3f} °C <= "
          f"T_max {p1['limits']['t_max']:g} °C")
    rows = last.get("systems") or []
    if rows:
        print(f"      last live readings: system 1 {rows[0].get('t_out_min')} / {rows[0].get('t_out_max')}, "
              f"system 2 {rows[1].get('t_out_min')} / {rows[1].get('t_out_max')}")


# --------------------------------------------------------------------------- design
def part_design():
    section("(--design) S2_systemdesign with 'inlet' (coupled 1D NLP, exchange of hours)")
    from backend.services.final_check import LIMIT_TOL_K
    from backend.services.optimization_service import run_optimization

    cfg = _opt_config("S2_systemdesign", "inlet")
    t = time.perf_counter()
    res = run_optimization(cfg)
    meta = res.metadata
    sim = meta.get("simulation")
    print(f"      (L = {res.optimal_length:.2f} m, {res.n_iterations} iterations, "
          f"{time.perf_counter() - t:.1f} s)")
    lo, hi = _window_values(sim, "inlet")
    check(sim.fluid_reference == "inlet" and hi <= meta["limits"]["t_max"] + LIMIT_TOL_K
          and lo >= meta["limits"]["t_min"] - LIMIT_TOL_K and not meta.get("violations"),
          f"final inlet {lo:.3f} ... {hi:.3f} °C within the limits, no violation")
    notes = [n for n in meta.get("notes") or [] if "BHE inlet" in str(n)]
    print(f"      notes naming the inlet: {len(notes)}")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    unknown = [a for a in args if a not in PARTS]
    if unknown:
        print(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
        sys.stdout.flush()
        os._exit(2)
    t0 = time.perf_counter()
    run_checks._setup()
    parts = args or list(PARTS)
    for name in PARTS:
        if name in parts:
            try:
                globals()[f"part_{name}"]()
            except Exception:   # noqa: BLE001 - a crashing part is a failed part
                import traceback

                traceback.print_exc()
                check(False, f"part {name} raised")
    if "--design" in sys.argv:
        try:
            part_design()
        except Exception:   # noqa: BLE001
            import traceback

            traceback.print_exc()
            check(False, "part design raised")
    print(f"\n{'FAILED: ' + str(len(FAILED)) if FAILED else 'all passed'} "
          f"({time.perf_counter() - t0:.0f} s)", flush=True)
    for f in FAILED:
        print("  - " + f)
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
