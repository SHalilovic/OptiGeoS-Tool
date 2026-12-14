# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the limit forms and the run plumbing of batch P1 (unit U7; offscreen,
under 1 min).

    python -B test/checks/limit_forms_check.py                 # every part
    python -B test/checks/limit_forms_check.py --part forms,bhe

Items OW-01 / V-03 (GUI, storage, plumbing), V-23 (plumbing), V-05b /
V-10a (run_cache rules), PE-05 / PE-06 / ROB-14 / ROB-16 / B-09 (BHE form marks), V-19 (BHE
hint text) and ROB-06 (the overlap distance passed to the System configuration).

Parts:

* ``forms``: the Simulation parameters and the Optimization parameters of S1 system 1, opened
  and saved through a system page (``ArrayDashboardDialog``, its save handlers): saved
  unchanged, nothing is written (no ``fluid_limits``); "BHE inlet" chosen in one form is
  shown by the other after Save, with the captions of T_min / T_max of the point
  (``backend.models.fluid_reference.label``); no base-load fields (batch P3: removed); back
  at the default, an entry that was stored is written again (and counts like none in the
  run key).
* ``adapter``: ``gui_adapter.plant_limits`` and the built SimulationConfig (S1),
  OptimizationConfig (S2_length) and SystemSpec (S3_multi_simulation) carry the point; the
  defaults give "outlet" / None and the notes of before; the base-load keys of a batch P1
  entry (even 'abc') are ignored silently (batch P3).
* ``freecool``: ``free_cooling`` = {limit_c, mode, share_entered, cooling_w} only for a
  building load with "passive" or "mixed" and a free-cooling temperature (the cooling series
  >= 0, one value per load value); none for "active", "none", a ground load or a blank
  temperature; on the OptimizationConfig (attribute) and per SystemSpec.
* ``cache``: ``run_cache.inputs_key`` of every test/**/*.optigeos equals that of the committed
  ``run_cache`` (``git show HEAD:``); a default fluid-limit entry counts like none, "inlet"
  does count, a stored base-load key does not; cooling type "none" gets another key than
  "passive";
  ``peak_dhw_included`` counts only when True with hot water on and a heating peak; the
  free-cooling temperature does not count.
* ``bhe``: the BHE window of S1: 'asd' in the grout heat capacity is red with "Not a number"
  as its note and tooltip, the footer counts it; '2,0' is accepted (2.0); a blank grout λ
  stays marked ("Value is missing") after the field is left; the volume flow 'asd' / '0' /
  '-1' is red with "Enter the volume flow per borehole in m³/h (greater than 0)", blank is red
  with "Volume flow is empty. Please enter a value (template value: …)" (decision 17a); Save
  stores the state but keeps the page open while fields need
  attention, and closes it when none does; 'xx' in the wall thickness stores
  ``geometry_valid`` False; the freezing-point note names the summary (V-19); decision 17a:
  each blank grout c / ρ and fluid field is red with "… is empty. Please enter a value
  (template value: …)." and counted, filled again unmarked.
* ``overlap``: the system page passes ``limits["overlap"]`` (the borehole diameter in m,
  ``input_rules.borehole_diameter_m``) to the System configuration, next to d_min.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import glob
import importlib.util
import os
import subprocess
import sys
import tempfile
import time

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
# own folders: the check never reads or changes the user's settings, logs or runs
TMP = tempfile.mkdtemp(prefix="optigeos_limit_forms_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ[_key] = os.path.join(TMP, _sub)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")

PARTS = ("forms", "adapter", "freecool", "cache", "bhe", "overlap")
STAGE = os.path.join(ROOT, "test", "stage_checks")
FAILED = []
KEEP = []  # pages and forms stay alive until the end


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==")


_APP = []


def _app():
    """The QApplication, the database and the settings (once; run_checks' set-up), with the
    question boxes answered without a window."""
    if not _APP:
        import run_checks
        from PySide6.QtWidgets import QMessageBox

        _APP.append(run_checks._setup())  # pylint: disable=protected-access
        yes = QMessageBox.StandardButton.Yes
        ok = QMessageBox.StandardButton.Ok
        QMessageBox.question = staticmethod(lambda *a, **k: yes)
        QMessageBox.warning = staticmethod(lambda *a, **k: ok)
        QMessageBox.information = staticmethod(lambda *a, **k: ok)
        QMessageBox.critical = staticmethod(lambda *a, **k: ok)
    return _APP[0]


def _settle(rounds=6):
    for _ in range(rounds):
        _app().processEvents()


def _load(path):
    import run_checks

    return run_checks._load_project(path)  # pylint: disable=protected-access


def _plant_states(project, key):
    import run_checks

    return run_checks._plant_states(project, key)  # pylint: disable=protected-access


def _stage(name):
    return _load(os.path.join(STAGE, f"{name}.optigeos"))


def _s1():
    """System 1 of S1_simulation as the run reads it (the shared subsurface merged in)."""
    return _plant_states(_stage("S1_simulation"), "1")


def _raises(func, *args, **kwargs):
    """The ValueError ``func`` raises, else None."""
    try:
        func(*args, **kwargs)
    except ValueError as exc:
        return exc
    return None


def _labels(ref):
    from backend.models import fluid_reference

    return str(fluid_reference.label(ref, "min")), str(fluid_reference.label(ref, "max"))


# ---------------------------------------------------------------------------
# forms
# ---------------------------------------------------------------------------
def _dashboard(states):
    """A system page of ``states`` whose forms are shown as windows (no project window)."""
    from gui.dialogs.array_dashboard_dialog import ArrayDashboardDialog

    dash = ArrayDashboardDialog("BHE system 1", states, None, 1)
    dash._open_form = lambda dialog: dialog.show()  # pylint: disable=protected-access
    KEEP.append(dash)
    return dash


def _sim_form(dash):
    dash.open_simparams_dialog()
    dlg = dash.simparams_dialog
    KEEP.append(dlg)
    _settle()
    return dlg


def _opt_form(dash):
    dash.open_optimization_dialog()
    dlg = dash._opt_dialog  # pylint: disable=protected-access
    KEEP.append(dlg)
    _settle()
    return dlg


def _choose(dlg, ref):
    combo = dlg.fluid_block.cmb_reference
    combo.setCurrentIndex(combo.findData(ref))
    _settle(2)


def part_forms():
    section("forms: 'Limits apply to' in both limit forms")
    from gui.core import gui_adapter, run_cache

    states = copy.deepcopy(_s1())
    states.pop(gui_adapter.FLUID_LIMITS_KEY, None)
    dash = _dashboard(states)
    outlet, inlet, mean = _labels("outlet"), _labels("inlet"), _labels("mean")

    sim = _sim_form(dash)
    combo = sim.fluid_block.cmb_reference
    check([combo.itemData(i) for i in range(combo.count())] == ["outlet", "inlet", "mean"]
          and combo.currentData() == "outlet",
          f"Simulation parameters: the choices {[combo.itemText(i) for i in range(combo.count())]}, "
          "the BHE outlet selected")
    check((sim.lbl_tmin.text(), sim.lbl_tmax.text()) == outlet,
          f"captions at the outlet: {sim.lbl_tmin.text()!r} / {sim.lbl_tmax.text()!r}")
    tip = sim.fluid_block.tip_reference.note()
    check(tip.startswith("The fluid temperature limits T_min and T_max are checked at this point")
          and "inlet = outlet" in tip, "the (i) of 'Limits apply to'")
    check(not hasattr(sim.fluid_block, "inp_min_base"), "no base-load fields (batch P3)")
    sim.save_and_close()
    _settle()
    check(gui_adapter.FLUID_LIMITS_KEY not in states and sim.result() == 1,
          "Simulation parameters saved unchanged: no fluid_limits written")

    sim = _sim_form(dash)
    _choose(sim, "inlet")
    check((sim.lbl_tmin.text(), sim.lbl_tmax.text()) == inlet,
          f"captions follow 'BHE inlet': {sim.lbl_tmin.text()!r}")
    check("point chosen under" in sim.tip_tmin.note() and "15 to 20 K" in sim.tip_tmax.note(),
          "the notes of T_min / T_max follow the point")
    check(sim.form_dirty(), "the choice makes the form dirty (Back asks)")
    sim.save_and_close()
    _settle()
    entry = states.get(gui_adapter.FLUID_LIMITS_KEY)
    check(entry == {"reference": "inlet"}, f"saved through the system page: {entry}")

    opt = _opt_form(dash)
    check(opt.fluid_block.reference() == "inlet"
          and (opt.lbl_tmin.text(), opt.lbl_tmax.text()) == inlet,
          f"Optimization parameters show 'BHE inlet' after the Save of the other form "
          f"({opt.lbl_tmin.text()!r})")
    check("point chosen under" in opt.tip_tmin.note() and "15 to 20 K" in opt.tip_tmax.note(),
          "Optimization parameters: the notes follow the point")
    _choose(opt, "mean")
    opt.save_and_close()
    _settle()
    entry = states.get(gui_adapter.FLUID_LIMITS_KEY)
    check(opt.result() == 1 and entry == {"reference": "mean"},
          f"Optimization parameters saved through the system page: {entry}")

    # a batch P1 entry with base-load keys: they are ignored and not written again
    states[gui_adapter.FLUID_LIMITS_KEY] = {"reference": "mean", "t_min_base": "0,5",
                                            "t_max_base": "abc"}
    sim = _sim_form(dash)
    check(sim.fluid_block.reference() == "mean" and sim.lbl_tmin.text() == mean[0],
          "Simulation parameters show the point of the other form")
    check(not sim.form_dirty(), "... and are not dirty when opened")
    _choose(sim, "outlet")
    sim.save_and_close()
    _settle()
    entry = states.get(gui_adapter.FLUID_LIMITS_KEY)
    check(entry == {"reference": "outlet"},
          f"back at the default: the stored entry is written again, without the base-load keys "
          f"({entry})")
    without = {k: v for k, v in states.items() if k != gui_adapter.FLUID_LIMITS_KEY}
    check(run_cache.inputs_key({"arrays": {"1": states}})
          == run_cache.inputs_key({"arrays": {"1": without}}),
          "... and counts like no entry in the run key")
    for dlg in (sim, opt):
        dlg.leave_without_asking()


# ---------------------------------------------------------------------------
# adapter
# ---------------------------------------------------------------------------
def part_adapter():
    section("adapter: plant_limits and the built configurations")
    from gui.core import gui_adapter

    states = copy.deepcopy(_s1())
    lim = gui_adapter.plant_limits(states, "sim")
    check(lim["reference"] == "outlet" and "t_min_base" not in lim,
          "plant_limits without the entry: outlet, no base-load keys")
    cfg, notes = gui_adapter.build_simulation_config_for_array(1, states, years=2)
    texts = [str(n) for n in notes]
    check(cfg.fluid_reference == "outlet" and not hasattr(cfg, "base_load_limits")
          and cfg.free_cooling is None, "S1 default: outlet, no base load, no free cooling")
    check(any(t.startswith("Limits checked: borehole outlet") for t in texts)
          and not any("Base-load" in t for t in texts), "S1 default: the limits note of before")

    # a batch P1 entry: its base-load keys (even one that is not a number) are ignored
    states[gui_adapter.FLUID_LIMITS_KEY] = {"reference": "inlet", "t_min_base": "abc",
                                            "t_max_base": "18"}
    for role in ("sim", "opt"):
        lim = gui_adapter.plant_limits(states, role)
        check(lim["reference"] == "inlet" and "t_min_base" not in lim,
              f"plant_limits ({role}): reference {lim['reference']}, no base-load keys")
    cfg, notes = gui_adapter.build_simulation_config_for_array(1, states, years=2)
    texts = [str(n) for n in notes]
    check(cfg.fluid_reference == "inlet" and not hasattr(cfg, "base_load_limits"),
          f"SimulationConfig: {cfg.fluid_reference}, the base-load keys ignored")
    check(any(t.startswith("Limits checked: BHE inlet (heat pump outlet)") for t in texts)
          and not any("Base-load" in t or "Base load" in t for t in texts),
          "the set-up notes name the point, nothing on a base load")

    # an optimization (S2_length): the point of the final check
    s2 = _plant_states(_stage("S2_length"), "1")
    started = time.perf_counter()
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, copy.deepcopy(s2), years=2)
    check(cfg.fluid_reference == "outlet" and not hasattr(cfg, "base_load_limits")
          and getattr(cfg, "free_cooling", "x") is None,
          f"S2_length default: outlet, no base load, no free cooling "
          f"({time.perf_counter() - started:.1f} s)")
    s2[gui_adapter.FLUID_LIMITS_KEY] = {"reference": "inlet", "t_min_base": "",
                                        "t_max_base": "17"}
    cfg, notes = gui_adapter.build_optimization_config_for_array(1, s2, years=2)
    texts = [str(n) for n in notes]
    check(cfg.fluid_reference == "inlet" and any("apply to the BHE inlet" in t for t in texts),
          f"OptimizationConfig: {cfg.fluid_reference}, with the note")

    # a joint simulation (S3_multi_simulation): per system
    import run_checks

    project = _stage("S3_multi_simulation")
    plants = run_checks._run_plants(project)  # pylint: disable=protected-access
    cfg, _notes = gui_adapter.build_multi_system_config(copy.deepcopy(plants))
    check(all(s.fluid_reference == "outlet" and s.free_cooling is None for s in cfg.systems),
          f"S3 joint default: every SystemSpec outlet / None ({len(cfg.systems)} systems)")
    plants = copy.deepcopy(plants)
    plants[1]["states"][gui_adapter.FLUID_LIMITS_KEY] = {"reference": "mean",
                                                         "t_min_base": "abc", "t_max_base": ""}
    cfg, notes = gui_adapter.build_multi_system_config(plants)
    specs = {s.index: s for s in cfg.systems}
    one, two = specs[int(plants[0]["index"])], specs[int(plants[1]["index"])]
    check(one.fluid_reference == "outlet" and two.fluid_reference == "mean"
          and not hasattr(two, "base_load_limits"),
          f"SystemSpec per system: {one.fluid_reference}, {two.fluid_reference} (base-load keys "
          "ignored)")
    check(any("mean fluid temperature" in str(n) for n in notes),
          "the joint limits note names the mean of that system")


# ---------------------------------------------------------------------------
# freecool
# ---------------------------------------------------------------------------
def _building(states, **keys):
    out = copy.deepcopy(states)
    demand = out["demand"]
    demand.update({"source": "building", "cop": "4", "eer": "5"})
    for key, value in keys.items():
        if value is None:
            demand.pop(key, None)
        else:
            demand[key] = value
    return out


def part_freecool():
    section("freecool: the free-cooling check input (V-23 plumbing)")
    from gui.core import demand_model, gui_adapter

    base = _s1()
    states = _building(base, cooling_mode="passive", limit_temperature="16")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(1, states, years=2)
    fc = cfg.free_cooling
    demand, _ = gui_adapter.demand_from_state(states, 2)
    values = np.asarray(states["demand"]["profile_values"], dtype=float)
    split = gui_adapter.profile_split(states["demand"], values.size)
    expected = demand_model.building_parts(states["demand"], values, split).cool_w
    ok = isinstance(fc, dict) and set(fc) == {"limit_c", "mode", "share_entered", "cooling_w"}
    check(ok and fc["limit_c"] == 16.0 and fc["mode"] == "passive" and fc["share_entered"] is None,
          f"passive, 16 °C: {None if not ok else {k: fc[k] for k in ('limit_c', 'mode', 'share_entered')}}")
    cooling = np.asarray(fc["cooling_w"]) if ok else np.zeros(0)
    check(ok and cooling.size == np.asarray(demand).size and cooling.min() >= 0.0
          and cooling.size >= expected.size
          and np.allclose(cooling[: expected.size], expected) and cooling.sum() > 0,
          f"cooling_w: {cooling.size} values >= 0 like the load ({np.asarray(demand).size}), "
          f"the building's cooling {cooling.sum() / 1e6:.1f} MW·step")
    states = _building(base, cooling_mode="mixed", limit_temperature="15,5", free_cooling_share="30")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(1, states, years=2)
    fc = cfg.free_cooling or {}
    check(fc.get("mode") == "mixed" and fc.get("limit_c") == 15.5 and fc.get("share_entered") == 30.0,
          f"mixed, 15,5 °C, share 30 %: {fc.get('mode')}, {fc.get('limit_c')}, {fc.get('share_entered')}")
    for label, case in (
        ("active", _building(base, cooling_mode="active", limit_temperature="16")),
        ("none", _building(base, cooling_mode="none", limit_temperature="16")),
        ("no cooling type (before T2)", _building(base, cooling_mode=None, limit_temperature="16")),
        ("passive, blank temperature", _building(base, cooling_mode="passive", limit_temperature="")),
        ("ground load", {**copy.deepcopy(base), "demand": {**base["demand"], "cooling_mode": "passive",
                                                            "limit_temperature": "16"}}),
    ):
        cfg, _notes = gui_adapter.build_simulation_config_for_array(1, case, years=2)
        check(cfg.free_cooling is None, f"{label}: no free-cooling check")

    s2 = _building(_plant_states(_stage("S2_length"), "1"), cooling_mode="passive",
                   limit_temperature="16")
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, s2, years=2)
    fc = getattr(cfg, "free_cooling", None)
    check(isinstance(fc, dict) and fc["limit_c"] == 16.0
          and np.asarray(fc["cooling_w"]).size == np.asarray(cfg.demand_w).size,
          "OptimizationConfig (final simulation): free_cooling as an attribute, aligned with the load")

    import run_checks

    plants = copy.deepcopy(run_checks._run_plants(_stage("S3_multi_simulation")))  # pylint: disable=protected-access
    plants[0]["states"] = _building(plants[0]["states"], cooling_mode="passive",
                                    limit_temperature="16")
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    specs = {s.index: s for s in cfg.systems}
    one, two = specs[int(plants[0]["index"])], specs[int(plants[1]["index"])]
    check(isinstance(one.free_cooling, dict) and one.free_cooling["limit_c"] == 16.0
          and two.free_cooling is None, "joint: free_cooling per SystemSpec")


# ---------------------------------------------------------------------------
# cache
# ---------------------------------------------------------------------------
def _head_module(rel, name):
    """The committed version (``git show HEAD:``) of ``rel`` as module ``gui.core.<name>``."""
    source = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=ROOT, capture_output=True,
                            check=True).stdout.decode("utf-8")
    path = os.path.join(TMP, f"{name}.py")
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(source)
    spec = importlib.util.spec_from_file_location(f"gui.core.{name}", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def part_cache():
    section("cache: run_cache.inputs_key rules")
    from gui.core import gui_adapter, run_cache

    old_cache = _head_module("gui/core/run_cache.py", "_run_cache_head_u7")
    files = sorted(glob.glob(os.path.join(ROOT, "test", "**", "*.optigeos"), recursive=True))
    changed = [os.path.relpath(p, ROOT) for p in files
               if run_cache.inputs_key(_load(p)) != old_cache.inputs_key(_load(p))]
    check(files and not changed,
          f"inputs_key of {len(files)} test projects equals the committed run_cache {changed}")

    def key(states):
        return run_cache.inputs_key({"arrays": {"1": states}})

    s1 = _s1()
    plain = key(s1)
    for entry, same, what in (
        ({"reference": "outlet", "t_min_base": "", "t_max_base": ""}, True, "outlet, blank fields"),
        ({"reference": "outlet"}, True, "outlet only"),
        ({}, True, "empty entry"),
        ({"reference": "inlet", "t_min_base": "", "t_max_base": ""}, False, "inlet"),
        ({"reference": "mean"}, False, "mean"),
        ({"reference": "outlet", "t_min_base": "0", "t_max_base": ""}, True,
         "a stored base-load field (batch P1; ignored)"),
    ):
        got = key({**s1, gui_adapter.FLUID_LIMITS_KEY: entry}) == plain
        check(got == same, f"fluid_limits {what}: {'same key' if same else 'another key'}")
    check(key({**s1, gui_adapter.FLUID_LIMITS_KEY: {"reference": "inlet", "t_min_base": " 0 "}})
          == key({**s1, gui_adapter.FLUID_LIMITS_KEY: {"reference": "inlet"}}),
          "a stored base-load field does not count")

    building = _building(s1, cooling_mode="passive", limit_temperature="16")
    passive = key(building)
    none = key(_building(s1, cooling_mode="none", limit_temperature="16"))
    absent = key(_building(s1, cooling_mode=None, limit_temperature="16"))
    check(none != passive and none != absent,
          "cooling type 'none' gets another key than 'passive' (and than no type)")
    check(key(_building(s1, cooling_mode="passive", limit_temperature="20")) == passive,
          "the free-cooling temperature does not count (display only)")

    peaks = {"heat": {"1": {"power_w": 13500.0, "hours": 6}}, "cool": {}}
    dhw = {"dhw": True, "dhw_total": "15", "dhw_cop": "3.2"}
    with_peak = _building(s1, cooling_mode="passive", monthly_peaks=peaks, **dhw)
    base_key = key(with_peak)
    check(key({**with_peak, "demand": {**with_peak["demand"], "peak_dhw_included": True}})
          != base_key, "peak_dhw_included True, hot water on, a heating peak: counts")
    check(key({**with_peak, "demand": {**with_peak["demand"], "peak_dhw_included": False}})
          == base_key, "peak_dhw_included False: left out")
    no_dhw = _building(s1, cooling_mode="passive", monthly_peaks=peaks)
    check(key({**no_dhw, "demand": {**no_dhw["demand"], "peak_dhw_included": True}})
          == key(no_dhw), "peak_dhw_included True without hot water: left out")
    no_peak = _building(s1, cooling_mode="passive", **dhw)
    check(key({**no_peak, "demand": {**no_peak["demand"], "peak_dhw_included": True}})
          == key(no_peak), "peak_dhw_included True without a heating peak: left out")
    cool_only = _building(s1, cooling_mode="passive",
                          monthly_peaks={"heat": {}, "cool": {"7": {"power_w": 9000.0}}}, **dhw)
    check(key({**cool_only, "demand": {**cool_only["demand"], "peak_dhw_included": True}})
          == key(cool_only), "… nor with only a cooling peak")


# ---------------------------------------------------------------------------
# bhe
# ---------------------------------------------------------------------------
def part_bhe():
    section("bhe: the BHE window marks wrong and blank fields at once")
    from PySide6.QtWidgets import QWidget

    from gui.dialogs.bhe_dialog import BHEDialog, _number

    states = copy.deepcopy(_s1())
    page = QWidget()
    page.array_states = states
    KEEP.append(page)
    dlg = BHEDialog(page, initial_data=copy.deepcopy(states["ews"]))
    KEEP.append(dlg)
    dlg.show()
    _settle()
    check(dlg.attention_count() == 0 and dlg.lbl_attention.isHidden(),
          "S1 as saved: no field needs attention, the footer note is hidden")
    saved = []
    dlg.data_saved.connect(saved.append)

    cp = dlg.inputs_grout["Wärmekapazität"]
    cp.setText("asd")
    _settle(2)
    check(cp.property("state") == "error" and cp._field_note.text() == "Not a number"  # pylint: disable=protected-access
          and cp.toolTip() == "Not a number",
          f"'asd' in the grout heat capacity: red, note and tooltip {cp.toolTip()!r}")
    check(dlg.attention_count() == 1 and not dlg.lbl_attention.isHidden()
          and dlg.lbl_attention.text() == "1 field needs attention",
          f"the footer: {dlg.lbl_attention.text()!r}")

    lam = dlg.inputs_grout["Wärmeleitfähigkeit"]
    lam.setText("2,0")
    _settle(2)
    check(lam.property("state") in ("", None) and _number("2,0") == 2.0
          and dlg.collect_state()["grout"]["Wärmeleitfähigkeit"] == "2,0",
          "'2,0' in the grout λ is accepted (2.0), stored as typed")

    # a blank required field stays marked after it is left
    other = dlg.inputs_grout["Dichte"]
    lam.setFocus()
    _settle(2)
    lam.setText("")
    other.setFocus()
    _settle(3)
    lam.editingFinished.emit()
    _settle(2)
    note = lam._field_note.text()  # pylint: disable=protected-access
    check(lam.property("state") == "warn" and note == "Value is missing"
          and not lam._field_note.isHidden(),  # pylint: disable=protected-access
          f"blank grout λ after focus out: yellow, {note!r}")
    check(dlg.attention_count() == 2 and dlg.lbl_attention.text() == "2 fields need attention",
          f"the footer: {dlg.lbl_attention.text()!r}")

    # Save stores, the page stays open while fields need attention
    dlg.save_and_close()
    _settle(2)
    check(len(saved) == 1 and saved[0]["grout"]["Wärmekapazität"] == "asd"
          and dlg.isVisible() and dlg.result() != 1 and not dlg.form_dirty(),
          "Save stores the inputs; the page stays open, not dirty (Back does not ask)")

    message = "Enter the volume flow per borehole in m³/h (greater than 0)"
    for text in ("asd", "0", "-1"):
        dlg.inp_vol.setText(text)
        _settle(1)
        check(dlg.inp_vol.property("state") == "error"
              and dlg.inp_vol._field_note.text() == message  # pylint: disable=protected-access
              and dlg.inp_vol.toolTip() == message,
              f"volume flow {text!r}: red, {dlg.inp_vol.toolTip()!r}")
    dlg.rad_pro_anlage.setChecked(True)
    dlg.inp_vol.setText("0")
    _settle(1)
    check(dlg.inp_vol.property("state") == "error"
          and "borehole field" in dlg.inp_vol.toolTip(),
          f"per borehole field, 0: {dlg.inp_vol.toolTip()!r}")
    dlg.rad_pro_sonde.setChecked(True)
    dlg.inp_vol.setText("")
    _settle(1)
    # decision 17a: a blank volume flow is an error that gives the template value
    want = "Volume flow is empty. Please enter a value (template value: 1.45 m³/h per borehole)."
    check(dlg.inp_vol.property("state") == "error" and dlg.inp_vol.toolTip() == want
          and dlg.attention_count() == 3,
          f"blank volume flow: red, counted, {dlg.inp_vol.toolTip()!r}")

    # correct the fields: Save closes the page
    dlg.inp_vol.setText("1,2")
    cp.setText("1500")
    lam.setText("2,0")
    _settle(2)
    check(dlg.attention_count() == 0 and dlg.lbl_attention.isHidden(),
          "corrected: no field needs attention")
    dlg.save_and_close()
    _settle(2)
    check(dlg.result() == 1 and len(saved) == 2, "Save closes the page when nothing needs attention")

    # the wall thickness 'xx': geometry_valid False (before: True)
    dlg2 = BHEDialog(page, initial_data=copy.deepcopy(states["ews"]))
    KEEP.append(dlg2)
    dlg2.inputs_ews["Wandstärke"].setText("xx")
    _settle(1)
    state = dlg2.collect_state()
    check(state["geometry_valid"] is False
          and dlg2.inputs_ews["Wandstärke"].property("state") == "error",
          "'xx' in the wall thickness: red, geometry_valid False")
    dlg2.inputs_ews["Wandstärke"].setText("20")
    _settle(1)
    check(dlg2.inputs_ews["Wandstärke"].property("state") == "error"
          and "half the outside diameter" in dlg2.inputs_ews["Wandstärke"].toolTip(),
          "a wall of half the outside diameter: red")
    note = dlg2.tip_freezing.note()
    check("the summary" in note and "project summary" not in note,
          f"V-19: the freezing-point note names the summary ({note[:45]!r}…)")
    fp = dlg2.inputs_fluid["Gefrierpunkt"]
    fp.setText("5")
    _settle(1)
    check(fp.property("state") == "error" and fp.toolTip().startswith("Must be between"),
          f"freezing point 5 °C: red ({fp.toolTip()!r})")
    fp.setText("")
    _settle(1)
    check(fp.property("state") in ("", None) and fp.toolTip() == dlg2._base_tooltip(fp),  # pylint: disable=protected-access
          "blank freezing point: unmarked, its own tooltip back")

    # decision 17a: a blank grout c / ρ or fluid field is red, with the template value as a
    # hint, and counted; filled again it is unmarked
    dlg3 = BHEDialog(page, initial_data=copy.deepcopy(states["ews"]))
    KEEP.append(dlg3)
    blanks = (
        ("grout", "Wärmekapazität", "Grout heat capacity is empty. Please enter a value (template value: c · ρ = 3.9 MJ/(m³·K))."),
        ("grout", "Dichte", "Grout density is empty. Please enter a value (template value: c · ρ = 3.9 MJ/(m³·K))."),
        ("fluid", "Wärmeleitfähigkeit", "Fluid thermal conductivity is empty. Please enter a value (template value: 0.468 W/(m·K))."),
        ("fluid", "Wärmekapazität", "Fluid heat capacity is empty. Please enter a value (template value: 4019 J/(kg·K))."),
        ("fluid", "Dichte", "Fluid density is empty. Please enter a value (template value: 1026 kg/m³)."),
        ("fluid", "Viskosität", "Fluid viscosity is empty. Please enter a value (template value: 3.37 mPa·s)."),
    )
    for count, (part, key, want) in enumerate(blanks, start=1):
        edit = (dlg3.inputs_grout if part == "grout" else dlg3.inputs_fluid)[key]
        edit.setText("")
        _settle(1)
        check(edit.property("state") == "error" and edit.toolTip() == want
              and dlg3.attention_count() == count,
              f"blank {part} {key}: red, counted ({dlg3.attention_count()}), {edit.toolTip()!r}")
    check(dlg3.lbl_attention.toolTip().startswith("Fields marked red are empty"),
          f"the footer's tooltip names empty fields: {dlg3.lbl_attention.toolTip()[:40]!r}")
    for part, key, _want in blanks:
        section_state = states["ews"][part]
        (dlg3.inputs_grout if part == "grout" else dlg3.inputs_fluid)[key].setText(section_state[key])
    _settle(2)
    check(dlg3.attention_count() == 0
          and all((dlg3.inputs_grout if p == "grout" else dlg3.inputs_fluid)[k].property("state")
                  != "error" for p, k, _w in blanks),
          "filled again: unmarked, nothing counted")
    for d in (dlg, dlg2, dlg3):
        d.leave_without_asking()


# ---------------------------------------------------------------------------
# overlap
# ---------------------------------------------------------------------------
class _Captured(Exception):
    pass


def part_overlap():
    section("overlap: the borehole diameter goes to the System configuration (ROB-06)")
    from gui.dialogs import array_dashboard_dialog as module

    seen = {}

    def fake_config(*_args, **kwargs):
        seen.update(kwargs)
        raise _Captured()

    real = module.ConfigDialog
    module.ConfigDialog = fake_config
    try:
        for diameter, expected in (("152", 0.152), ("130", 0.13), ("", None)):
            states = copy.deepcopy(_s1())
            states["ews"]["ews"]["Bohrlochdurchmesser"] = diameter
            dash = _dashboard(states)
            seen.clear()
            try:
                dash.open_config_dialog()
            except _Captured:
                pass
            limits = seen.get("limits") or {}
            if expected is None:
                from gui.core import input_rules

                expected = input_rules.borehole_diameter_m({})
            check(set(limits) == {"d_min", "source", "overlap"}
                  and abs(float(limits.get("overlap", -1)) - expected) < 1e-12,
                  f"borehole diameter {diameter or 'blank'!r} mm: limits {limits}")
    finally:
        module.ConfigDialog = real


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--part", default=",".join(PARTS))
    args = parser.parse_args()
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        print(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
        sys.stdout.flush()
        os._exit(2)
    started = time.perf_counter()
    _app()
    for name in parts:
        try:
            globals()[f"part_{name}"]()
        except Exception as exc:  # pylint: disable=broad-exception-caught  # report, go on
            import traceback

            traceback.print_exc(file=sys.stdout)
            check(False, f"part {name} raised {type(exc).__name__}: {exc}")
    print(f"\n{len(FAILED)} failed check(s) in {time.perf_counter() - started:.1f} s")
    for what in FAILED:
        print("  FAIL", what)
    sys.stdout.flush()
    # delete the windows before leaving: with forms still alive, os._exit sometimes ends in
    # an access violation while Qt unloads (seen with the BHE window of HEAD as well), which
    # would turn the exit code into 139
    from PySide6.QtCore import QEvent

    for widget in KEEP:
        try:
            widget.close()
            widget.deleteLater()
        except (AttributeError, RuntimeError):
            pass
    for _ in range(5):
        _app().sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _app().processEvents()
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
