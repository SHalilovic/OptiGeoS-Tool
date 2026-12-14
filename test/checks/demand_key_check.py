# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the demand window, its monthly table and the BHE window keys (batch 13,
the soil and flow batch, batch T2; about 60 s).

    python -B test/checks/demand_key_check.py

1. Project keys: for every ``.optigeos`` in ``test/`` and ``test/stage_checks/``, each
   system's demand goes through the demand window (``load_state`` -> ``collect_state``)
   and the project's ``inputs_key`` must stay the same.  The window has always written
   its COP / EER fields (4.5 / 5.2 by default); a demand saved without them by a script
   (the S4 stage projects) gets them, as before batch 13: reported, not a failure.
   Any other difference fails.  T2 (C22): the T2 keys the window writes for a stored
   demand are exactly those it was loaded with (none for every shipped project).
2. Monthly table: a typed 3.5 MWh becomes W and is shown as 3.5 again (no drift, the
   stored value stays when the same number is typed); a peak, its duration and its
   position are written and read back; each validation code once (red cells, the note,
   the raw peaks passed through).
3. An S5-like case (S1's hourly ground profile as a monthly table with peaks): saved and
   loaded unchanged, peaks edited, the chart markers (one year and the whole simulation),
   the Year row's energy (a new total scales its months), a template with peaks (skipped
   months; batch P1: a template replaces the peaks, an empty field gives none), an import
   removes the peaks (``apply_import`` returns True; "Import from file" says so), and the GUI
   adapter
   (``plant_peaks``, the simulation config, the flow at a fixed spread, the set-up texts,
   ``min_fluid_temperature``).
4. BHE window keys (the soil and flow batch): for every ``.optigeos`` in ``test/`` and
   ``test/stage_checks/``, each system's BHE state goes through the BHE window
   (``load_state`` -> ``collect_state``) and the project's ``inputs_key`` must stay the
   same: the new keys (cooling spread, variable flow, minimum flow) are written only when
   they differ from their defaults.  When the key changes for another reason, the
   ``thermo`` dicts must still be equal (reported).  Then the new keys round trip
   (written, read back, removed at their defaults), the enabling rules of the three flow
   options, the note on a load profile that is not hourly, and the Reynolds number per
   pipe of the form (S2 fluid, Double-U, 1.2 m³/h per borehole: 2126, laminar).
5. The T2 demand window: the view (show, resolution, period) never changes
   ``collect_state``; the resolutions and periods offered; the monthly view of hourly data
   equals ``_table_blocks``; the load table follows the view; an offscreen ``grab()`` of a
   building, a ground and an empty demand and of the three data dialogs; the import
   assistant on a generated German CSV (guesses, ``apply_import``, the stored keys, the
   choices of the last import used again); export of the table (CSV German and English,
   XLSX) and the chart (PNG, SVG, PDF); C22 (an empty demand set to building load starts
   with free cooling; a stored building demand without the key shows the chiller and the
   legacy note, a click on free cooling writes the key); the window validation (COP below
   1, a share outside 0-100 %, an EER of 0 with the chiller, hot water from the file that
   does not fit); monthly COP values; the worked example of demand.md 3.4 in the result
   line (free cooling, chiller, both); every translate / tr / bind call of the window's
   files on one line.
6. Batch P1 (the partners' feedback): the project partner's PE-11 sequence (template heating + cooling with
   500 kW peaks, saved and opened again, then a heating-only template without peak fields:
   no ``monthly_peaks``, ``peak_problem`` "", ``plant_peaks`` (None, []), the April cooling
   base load 0; a cooling field gives only cooling months); "No cooling" (V-10a: chosen
   after heating-only data, EER / share / temperature disabled, cooling columns grey and
   read-only, the note on cooling in the data, cooling peaks kept but unused, free cooling
   restores the ground load; V-10b texts, a stored demand not relabelled); heating peaks
   with hot water (V-05a / V-05b: the box, the key written only when ticked or loaded, the
   chart markers 15.21 / 11.68 kW and 13.5 / 10.35 kW, the header, the base load, the
   template's field); a load of zeros (ROB-08: a 0 without a profile creates nothing, the
   note, Save allowed, hot water alone is a load); monthly cells (ROB-14 / ROB-16: text
   that is no number red and not taken, an emptied cell not 0, Save refused until fixed,
   "2,5"); the template's monthly distribution (V-01a: untouched = the curve's profile bit
   for bit, January 30 % refused with the sum message, Scale to 100 % gives 30/109 x 2000
   MWh, the record keeps the distribution, ``inputs_key`` does not, another curve asks,
   Save as load template into a temporary library) and "MWh | %" (V-01b).

The data and log folders are temporary (batch P1).  Exit code 1 on a failed check.
"""

from __future__ import annotations

import ast
import copy
import glob
import json
import os
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# batch P1: run isolated (the template window can store a load template in the library)
_TMP = tempfile.mkdtemp(prefix="demand_key_check_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ.setdefault(_key, os.path.join(_TMP, _sub))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QWidget,
)

APP = QApplication.instance() or QApplication([])

from backend.models import peaks as peak_model  # noqa: E402
from gui.core import demand_export, demand_import, demand_model  # noqa: E402
from gui.core import gui_adapter, monthly_table, plausibility, run_cache  # noqa: E402
from gui.core import project as project_io  # noqa: E402
from gui.dialogs.bhe_dialog import BHEDialog  # noqa: E402
from gui.dialogs.demand_dialog import PERIOD_ALL, T2_KEYS, ThermalDemandDialog  # noqa: E402
from gui.dialogs.demand_import_dialog import (  # noqa: E402
    ImportAssistant,
    MonthlyCopDialog,
    TemplateDialog,
)
from gui.widgets import monthly_table_widget as mtw  # noqa: E402
from gui.dialogs import demand_import_dialog  # noqa: E402
from database import load_templates as load_templates_db  # noqa: E402

FAILED = []
NOTED = []
T2 = set(T2_KEYS)


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


class _Host(QWidget):
    """The system page the demand window asks for its operating years."""

    def __init__(self, years, index=1):
        super().__init__()
        self.array_index = index
        self.array_name = "System A"
        self._years = years

    def plant_years(self, _index):
        return self._years


def _load(path):
    """A project as the app loads it (``project.load_project`` without the recent list)."""
    with open(path, "r", encoding="utf-8") as f:
        project = json.load(f)
    project.setdefault("version", project_io.LEGACY_VERSION)
    project_io.migrate_legacy_defaults(project)
    project.setdefault("arrays", {"1": {}, "2": {}, "3": {}})
    return project


def _years(project, key):
    entry = (project.get("timeline") or {}).get(str(key)) or {}
    try:
        years = int(entry.get("end")) - int(entry.get("start"))
    except (TypeError, ValueError):
        return None
    return years if years >= 1 else None


_HOSTS = []


def _window(demand, years=None):
    """The demand window for ``demand`` (its host knows the operating ``years``)."""
    host = _Host(years)
    _HOSTS.append(host)
    dlg = ThermalDemandDialog(host, initial_data=copy.deepcopy(demand) if demand else None)
    return dlg


def _resaved(demand, years=None):
    dlg = _window(demand, years)
    state = dlg.collect_state()
    dlg.deleteLater()
    return state


def _set_combo(combo, data):
    index = combo.findData(data)
    if index < 0:
        raise AssertionError(f"no item {data!r}")
    combo.setCurrentIndex(index)


def _s1():
    return _load(os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))


# ---------------------------------------------------------------------------
# 1. project keys
# ---------------------------------------------------------------------------
_WINDOW_DEFAULTS = {"cop": "4.5", "eer": "5.2"}


def check_projects():
    paths = sorted(
        set(glob.glob(os.path.join(ROOT, "test", "*.optigeos")))
        | set(glob.glob(os.path.join(ROOT, "test", "stage_checks", "*.optigeos")))
    )
    check(len(paths) >= 10, f"{len(paths)} test projects found")
    t2_bad = []
    for path in paths:
        name = os.path.relpath(path, ROOT)
        project = _load(path)
        key = run_cache.inputs_key(project)
        again = copy.deepcopy(project)
        added = {}
        for k, states in (again.get("arrays") or {}).items():
            demand = (states or {}).get("demand")
            if not demand:
                continue  # the window was never saved for this system
            new = _resaved(demand, _years(project, k))
            if set(new) & T2 != set(demand) & T2:
                t2_bad.append(f"{name} #{k}: {sorted(set(new) & T2)}")
            old_in = run_cache._demand_inputs(demand)
            new_in = run_cache._demand_inputs(new)
            for field in set(old_in) | set(new_in):
                if old_in.get(field, "<none>") == new_in.get(field, "<none>"):
                    continue
                added.setdefault(k, {})[field] = (old_in.get(field, "<none>"),
                                                  new_in.get(field, "<none>"))
            states["demand"] = new
        new_key = run_cache.inputs_key(again)
        if new_key == key:
            check(True, f"{name}: inputs_key unchanged after load/save of the demand window")
            continue
        allowed = all(
            field in _WINDOW_DEFAULTS and old == "<none>" and new == _WINDOW_DEFAULTS[field]
            for diff in added.values()
            for field, (old, new) in diff.items()
        )
        detail = "; ".join(
            f"system {k}: " + ", ".join(f"{f} {o!r} -> {n!r}" for f, (o, n) in sorted(d.items()))
            for k, d in sorted(added.items())
        )
        if allowed:
            NOTED.append(f"{name}: {detail}")
            check(True, f"{name}: only the window's COP / EER defaults added ({detail})")
        else:
            check(False, f"{name}: inputs_key changed ({detail})")
    check(not t2_bad, f"C22: the T2 keys written equal those loaded (none) {t2_bad}")


# ---------------------------------------------------------------------------
# 2. monthly table: round trip, peaks, validation codes
# ---------------------------------------------------------------------------
def _cell(dlg, row, kind, field):
    return dlg.month_table.table.item(row, mtw.column(kind, field))


def check_round_trip():
    dlg = _window(None)
    table = dlg.month_table
    check(not dlg.btn_table.isChecked() and table.isHidden() and not dlg.chart_frame.isHidden(),
          "direct entry: the chart is shown by default, the table not")
    dlg.btn_table.setChecked(True)
    check(not table.isHidden() and dlg.chart_frame.isHidden(), "Table: only the table is shown")
    table.edit_cell(0, mtw.column("heat", mtw.ENERGY), "3.5")
    w = monthly_table.mean_w(3.5)
    check(dlg.imported_values is not None and dlg.imported_values.size == 12,
          "direct entry: the first energy creates 12 monthly values")
    check(dlg.imported_values[0] == w and dlg._profile_heat[0] == w,
          f"3.5 MWh stored as {w!r} W (heat and net)")
    check(_cell(dlg, 0, "heat", mtw.ENERGY).text() == "3.5", "3.5 MWh shown as 3.5")
    state = dlg.collect_state()
    check(state.get("resolution") == "monthly_1" and dlg._origin() == "table",
          "direct entry: monthly values for one year, typed in the table")
    check(state.get("import") == {"origin": "table", "kind": "building"},
          f"direct entry writes the record {state.get('import')}")
    check(state.get("profile_path") is None and len(state["profile_values"]) == 12
          and state["profile_heat"][0] == w and state["profile_cool"] == [0.0] * 12,
          "direct entry writes profile_values / profile_heat / profile_cool, no path")
    check(monthly_table.PEAKS_KEY not in state, "no monthly_peaks without a peak")
    check(state.get("total_heating") == "3.5", "the total follows the edit (3.5 MWh/a)")
    # the same number typed again keeps the stored float
    dlg.imported_values[0] = dlg._profile_heat[0] = w * (1 + 1e-13)
    table.set_view(**_view_of(dlg))
    table.edit_cell(0, mtw.column("heat", mtw.ENERGY), "3.5")
    check(dlg._profile_heat[0] == w * (1 + 1e-13), "the same number typed again: value kept")
    dlg._profile_heat[0] = dlg.imported_values[0] = w
    # a peak with its duration and position
    table.edit_cell(0, mtw.column("heat", mtw.PEAK), "50")
    check(_cell(dlg, 0, "heat", mtw.HOURS).text() == "6"
          and _cell(dlg, 0, "heat", mtw.POSITION).text() == "End of month",
          "a new peak gets 6 h at the end of the month")
    table.edit_cell(0, mtw.column("heat", mtw.HOURS), "8")
    table.edit_cell(0, mtw.column("heat", mtw.POSITION), "middle")
    state = dlg.collect_state()
    want = {"heat": {"1": {"power_w": 50000.0, "hours": 8, "position": "middle"}}}
    check(state.get(monthly_table.PEAKS_KEY) == want, f"peak written: {state.get('monthly_peaks')}")
    base = peak_model.base_load_w(w, 50000.0, 8) / 1e3
    check(_cell(dlg, 0, "heat", mtw.BASE).text() == mtw.number_text(base, 2),
          f"base load shown {base:.2f} kW")
    again = _resaved(state)
    check(again == state, "the saved demand comes back unchanged (load -> save)")
    read = monthly_table.read_peaks(again)["heat"][1]
    check(read == monthly_table.MonthPeak(50000.0, 8, "middle"), "peak read back")
    # removing the peak removes the key
    dlg2 = _window(state)
    dlg2.month_table.edit_cell(0, mtw.column("heat", mtw.PEAK), "")
    check(monthly_table.PEAKS_KEY not in dlg2.collect_state(), "an emptied peak removes the key")
    for d in (dlg, dlg2):
        d.deleteLater()


def _view_of(dlg):
    heat, cool = monthly_table.year_means(dlg._table_demand(), 0)
    return dict(source=dlg._source(), mode="monthly", heat_w=heat, cool_w=cool,
                energies_editable=True, peaks_editable=True)


def check_codes():
    heat = np.array([20, 20, 20, 0.5, 0, 0, 0, 0, 0, 0, 10, 20], float) * 1e3
    cool = np.array([0, 0, 0, 0, 5, 10, 20, 20, 5, 0, 0, 0], float) * 1e3
    peaks = {
        "heat": {
            "1": {"power_w": 30000.0, "hours": 0, "position": "end"},  # hours
            "2": {"power_w": 30000.0, "hours": 6, "position": "late"},  # position
            "3": {"power_w": 10000.0, "hours": 6, "position": "end"},  # below_mean
            "4": {"power_w": 100000.0, "hours": 6, "position": "end"},  # above_energy
            "6": {"power_w": 30000.0, "hours": 6, "position": "end"},  # no_energy
        }
    }
    demand = {"source": "building", "cop": "4", "eer": "5", "profile_path": None,
              "profile_values": list(heat - cool), "profile_heat": list(heat),
              "profile_cool": list(cool), monthly_table.PEAKS_KEY: peaks}
    found = monthly_table.problems(demand)
    codes = sorted(p.code for p in found)
    check(codes == sorted(monthly_table.PROBLEM_CODES), f"each validation code once: {codes}")
    dlg = _window(demand)
    red = {}
    for row in range(12):
        for field in (mtw.PEAK, mtw.HOURS, mtw.POSITION):
            item = _cell(dlg, row, "heat", field)
            if item.background().color().name().upper() == mtw._ERROR_FILL:
                red[(row + 1, field)] = item.toolTip()
    want = {(1, mtw.HOURS), (2, mtw.POSITION), (3, mtw.PEAK), (4, mtw.PEAK), (6, mtw.PEAK)}
    check(set(red) == want and all(red.values()), f"red cells with tooltips: {sorted(red)}")
    note = dlg.month_table.lbl_note.text()
    check("(and 4 more)" in note and note.startswith("January heating:"), f"note: {note[:70]}…")
    check(dlg.collect_state()[monthly_table.PEAKS_KEY] == peaks,
          "invalid peaks are saved as they were (the window still saves)")
    try:
        gui_adapter.plant_peaks({"demand": demand}, np.zeros(12), "System A")
        check(False, "plant_peaks raises for a peak problem")
    except ValueError as exc:
        check(str(exc).startswith("System A: January heating:"), f"plant_peaks: {exc}")
    dlg.deleteLater()


# ---------------------------------------------------------------------------
# 3. an S5-like case
# ---------------------------------------------------------------------------
def s5_demand():
    """S1's hourly ground profile as a monthly table with the block maxima as peaks."""
    s1 = _s1()
    demand = s1["arrays"]["1"]["demand"]
    q = np.asarray(demand["profile_values"], float).reshape(12, 730)
    qh, qc = np.clip(q, 0, None), np.clip(-q, 0, None)
    mean_h, mean_c = qh.mean(axis=1), qc.mean(axis=1)

    def hours(power, mean):
        if power <= 0 or mean <= 0:
            return 0
        return 6 if power * 6 <= mean * 730 else int(np.floor(mean * 730 / power))

    peaks = {"heat": {}, "cool": {}}
    for m in range(12):
        for kind, part, mean in (("heat", qh, mean_h), ("cool", qc, mean_c)):
            d = hours(float(part[m].max()), float(mean[m]))
            if d < 1:
                continue
            position = "end"
            if kind == "heat" and m == 1:
                position = "start"
            if kind == "cool" and m == 7:
                position = "middle"
            peaks[kind][str(m + 1)] = {"power_w": float(part[m].max()), "hours": d,
                                       "position": position}
    out = dict(demand)
    out.update({
        "source": "ground", "resolution": "monthly_1", "profile_path": None,
        "profile_values": [float(v) for v in mean_h - mean_c],
        "profile_heat": [float(v) for v in mean_h], "profile_cool": [float(v) for v in mean_c],
        "total_heating": "18.2", "total_cooling": "193.1", monthly_table.PEAKS_KEY: peaks,
    })
    return s1, out


def _markers(dlg):
    """``{marker: points}`` of the peak markers on the demand chart."""
    out = {}
    for line in dlg.figure.axes[0].lines:
        marker = line.get_marker()
        if marker in ("^", "v") and line.get_linestyle() in ("None", "none", ""):
            out[marker] = out.get(marker, 0) + len(line.get_xdata())
    return out


def check_s5():
    s1, demand = s5_demand()
    n_heat = len(demand["monthly_peaks"]["heat"])
    n_cool = len(demand["monthly_peaks"]["cool"])
    print(f"      S5-like: {n_heat} heating and {n_cool} cooling peaks, heating "
          f"{monthly_table.energy_mwh(np.sum(demand['profile_heat'])):.2f} MWh/a, cooling "
          f"{monthly_table.energy_mwh(np.sum(demand['profile_cool'])):.2f} MWh/a")
    check(not monthly_table.problems(demand), "S5-like peaks break no rule")
    dlg = _window(demand, 10)
    state = dlg.collect_state()
    same = all(state.get(k) == v for k, v in demand.items() if k not in ("resolution",))
    check(same and set(state) - set(demand) <= {"limit_temperature", "dhw", "dhw_total",
                                                "dhw_cop"},
          "S5-like demand saved unchanged (values, split, totals, peaks)")
    s5 = copy.deepcopy(s1)
    s5["arrays"]["1"]["demand"] = demand
    s5b = copy.deepcopy(s1)
    s5b["arrays"]["1"]["demand"] = state
    check(run_cache.inputs_key(s5) == run_cache.inputs_key(s5b), "S5-like inputs_key unchanged")
    check(dlg.month_table.table.item(mtw.YEAR_ROW, mtw.column("heat", mtw.ENERGY)).text()
          == mtw.number_text(monthly_table.energy_mwh(np.sum(demand["profile_heat"]))),
          "Year row: the sum of the heating energies")
    marks = _markers(dlg)
    check(marks == {"^": n_heat, "v": n_cool}, f"chart markers (1 year): {marks}")
    _set_combo(dlg.cmb_period, PERIOD_ALL)
    marks = _markers(dlg)
    check(marks == {"^": 10 * n_heat, "v": 10 * n_cool}, f"chart markers (10 years): {marks}")
    dlg.btn_table.setChecked(True)  # batch P3: Table switches to the table
    check(dlg.month_table.isHidden() and not dlg.profile_table.isHidden()
          and dlg.profile_table.row_count() == 120,
          f"whole simulation, monthly: the load table with 120 months "
          f"({dlg.profile_table.row_count()})")
    _set_combo(dlg.cmb_period, 1)
    check(not dlg.month_table.isHidden() and dlg.profile_table.isHidden(),
          "one year, monthly: the monthly table")
    # edit a peak: duration and position of March heating
    table = dlg.month_table
    table.edit_cell(2, mtw.column("heat", mtw.HOURS), "4")
    table.edit_cell(2, mtw.column("heat", mtw.POSITION), "start")
    state = dlg.collect_state()
    march = state[monthly_table.PEAKS_KEY]["heat"]["3"]
    check(march["hours"] == 4 and march["position"] == "start"
          and march["power_w"] == demand["monthly_peaks"]["heat"]["3"]["power_w"],
          f"March heating edited: {march}")
    check(state["profile_values"] == demand["profile_values"]
          and state["profile_heat"] == demand["profile_heat"]
          and state["total_heating"] == "18.2",
          "a peak edit leaves the energies and the stored totals as they were")
    # a problem: a peak below the monthly mean (cooling, July)
    table.edit_cell(6, mtw.column("cool", mtw.PEAK), "1")
    note = table.lbl_note.text()
    check(note.startswith("July injection:") and table.lbl_note.property("state") == "error",
          f"problem note: {note}")
    check(monthly_table.peak_problem(dlg.collect_state(), 10) != "",
          "the saved demand has a peak problem (blocks the start)")
    table.edit_cell(6, mtw.column("cool", mtw.PEAK),
                    mtw.number_text(demand["monthly_peaks"]["cool"]["7"]["power_w"] / 1e3))
    check(table.lbl_note.text() == "", "problem gone after the fix")
    # the Year row's energy: a new total scales its months
    year_cell = table.table.item(mtw.YEAR_ROW, mtw.column("heat", mtw.ENERGY))
    check(bool(year_cell.flags() & mtw.Qt.ItemFlag.ItemIsEditable),
          "Year row: the energy is editable for monthly values of one year")
    heat_before = np.array(dlg._profile_heat)
    cool_before = np.array(dlg._profile_cool)
    old_total = monthly_table.energy_mwh(heat_before.sum())
    table.edit_cell(mtw.YEAR_ROW, mtw.column("heat", mtw.ENERGY), "36.4")
    new_total = monthly_table.energy_mwh(np.sum(dlg._profile_heat))
    check(abs(new_total - 36.4) < 1e-9 and np.allclose(dlg._profile_heat,
                                                       heat_before * 36.4 / old_total),
          f"heating total 36.4 MWh/a: months scaled by {36.4 / old_total:.4f}")
    check(np.array_equal(dlg._profile_cool, cool_before)
          and np.array_equal(dlg.imported_values, dlg._profile_heat - dlg._profile_cool),
          "cooling unchanged, net values = heating - cooling")
    state = dlg.collect_state()
    check(state["total_heating"] == "36.4" and state.get("profile_path") is None
          and "template_name" not in state and state.get("import", {}).get("origin") == "table",
          "Year-row edit: totals recomputed, no template, the record says table")
    # the adapter: system peaks, the simulation config, notes, flow
    states = copy.deepcopy(s1["arrays"]["1"])
    states["demand"] = demand
    cfg, notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=10, name="S5")
    check(cfg.peaks is not None and len(cfg.peaks) == 12
          and cfg.peaks.counts() == (n_heat, n_cool),
          f"simulation config: peaks {None if cfg.peaks is None else cfg.peaks.counts()}")
    full = cfg.build_full_peaks()
    check(full is not None and len(full) == cfg.build_full_demand().size == 120,
          "build_full_peaks over 10 years")
    check(any(n.startswith("Peak loads (monthly table): heating peaks in") for n in notes),
          "set-up note on the peaks")
    check(any("added as short pulses" in n and n.startswith("Time step") for n in notes),
          "time-step note on the pulses")
    q = cfg.demand_w
    thermo = {"ews": {"thermo": {"flow_option": "fest_spreizung", "spreizung": "3"}}}
    flow0, note0 = gui_adapter.flow_rate_from_state(thermo, 25, q)
    flow1, note1 = gui_adapter.flow_rate_from_state(thermo, 25, q, peaks=cfg.peaks)
    ratio = peak_model.design_load_w(q, cfg.peaks) / float(np.max(np.abs(q)))
    check(abs(flow1 / flow0 - ratio) < 1e-12 and "including the peaks" in note1
          and "including" not in note0,
          f"fixed spread: flow at the peak ground load ({ratio:.3f} x the monthly maximum)")
    flow2, note2 = gui_adapter.flow_rate_from_state(thermo, 25, q, peaks=peak_model.no_peaks(12))
    check(flow2 == flow0 and note2 == note0, "fixed spread without a peak: as before")
    res = SimpleNamespace(inlet_temperature=np.array([5.0, 4.0]),
                          outlet_temperature=np.array([6.0, 5.0]),
                          peaks=SimpleNamespace(inlet=np.array([np.nan, 1.5]),
                                                outlet=np.array([2.5, np.nan])))
    check(gui_adapter.min_fluid_temperature(res) == 1.5, "min_fluid_temperature with peaks")
    check(gui_adapter.min_fluid_temperature(SimpleNamespace(
        inlet_temperature=np.array([5.0]), outlet_temperature=np.array([6.0]))) == 5.0,
        "min_fluid_temperature without peaks")
    dlg.deleteLater()
    return s1, demand


def _hourly_result(values, kind="ground"):
    """An :class:`ImportResult` of one year of hourly values (as an import gives it)."""
    record = {"origin": "file", "file": "hourly.csv", "resolution": "hourly", "years": 1,
              "kind": kind, "columns": {"net": "#1"}, "unit": "W", "rows": len(values),
              "date": "2026-11-25", "sign": 1}
    keys = {"source": kind, "profile_values": [float(v) for v in values],
            "profile_heat": None, "profile_cool": None, "profile_path": "hourly.csv",
            "template_name": None, "repeat_last_year": None, "resolution": "hourly_1",
            demand_model.DHW_PROFILE_KEY: None, demand_model.DHW_SOURCE_KEY: None,
            demand_model.IMPORT_KEY: record}
    return demand_import.ImportResult(keys=keys, record=record, n_values=len(values),
                                      hours_per_value=1, years=1)


def check_template_and_hourly(s1, demand):
    messages = []
    real_exec = QDialog.exec
    real_info, real_warn = QMessageBox.information, QMessageBox.warning
    fields = {}

    def fake_exec(dialog):
        if isinstance(dialog, ImportAssistant) and fields.get("accept_assistant"):
            return int(QDialog.DialogCode.Accepted)  # imported as the assistant guesses
        if not isinstance(dialog, TemplateDialog):
            return real_exec(dialog)
        edits = [e for e in dialog.findChildren(QLineEdit) if e.objectName() == "formInput"]
        for edit, text in zip(edits, fields["texts"]):
            edit.setText(text)
        buttons = dialog.findChildren(QPushButton)
        [b for b in buttons if b.objectName() == "dialogPrimary"][0].click()
        return dialog.result is not None

    QDialog.exec = fake_exec
    QMessageBox.information = staticmethod(lambda *a, **k: messages.append(a[2]))
    QMessageBox.warning = staticmethod(lambda *a, **k: messages.append(a[2]))
    try:
        dlg = _window({"source": "ground"}, 10)
        fields["texts"] = ["100", "30", "40", "5", "6"]
        dlg.import_from_template()
        state = dlg.collect_state()
        peaks = state.get(monthly_table.PEAKS_KEY) or {}
        heat_months = sorted(int(m) for m in peaks.get("heat", {}))
        cool_months = sorted(int(m) for m in peaks.get("cool", {}))
        check(heat_months == [1, 2, 3, 11, 12] and cool_months == [4, 5, 9, 10],
              f"template peaks: heating {heat_months}, cooling {cool_months}")
        want = {"power_w": 40000.0, "hours": 6, "position": "end"}
        check(all(p == want for p in peaks.get("heat", {}).values()),
              "template heating peaks 40 kW, 6 h, end")
        skipped = messages[-1].splitlines()[1:] if messages else []
        check(len(skipped) == 3 and all("below the monthly mean" in s for s in skipped)
              and skipped[0].startswith("June injection:"),
              f"skipped months listed: {skipped}")
        record = state.get("import") or {}
        check(state.get("template_name") == "Residential building" and state["source"] == "ground"
              and record.get("origin") == "template" and record.get("kind") == "ground"
              and record.get("heat_mwh") == 100.0 and "profile_heat" not in state,
              "template: name, kind, record; no split without a month of both (D6)")
        check(abs(sum(v for v in state["profile_values"] if v > 0) * 730 / 1e6 - 100) < 1e-9,
              "template: the heating total stays 100 MWh/a")
        # batch P1 (PE-11a): a template replaces the peaks; an empty field gives none
        fields["texts"] = ["100", "30", "", "", "6"]
        n_messages = len(messages)
        dlg.import_from_template()
        state = dlg.collect_state()
        check(monthly_table.PEAKS_KEY not in state
              and not any(dlg.month_table.peaks().values()) and len(messages) == n_messages,
              "a template replaces the peaks: empty fields give none, no monthly_peaks")
        fields["texts"] = ["100", "30", "", "5", "6"]
        dlg.import_from_template()
        again = dlg.collect_state().get(monthly_table.PEAKS_KEY) or {}
        check(not again.get("heat") and sorted(int(m) for m in again.get("cool", {}))
              == cool_months, f"only the cooling field: only cooling months {again.get('cool')}")
        dlg.deleteLater()
        # batch P1 (PE-11b): an import removes the peaks (apply_import says so)
        dlg = _window(demand, 10)
        hourly = np.asarray(s1["arrays"]["1"]["demand"]["profile_values"], float)
        removed = dlg.apply_import(_hourly_result(hourly))
        state = dlg.collect_state()
        check(removed is True and monthly_table.PEAKS_KEY not in state
              and not any(dlg.month_table.peaks().values()),
              "an import removes the peaks (apply_import returns True), none saved")
        check(dlg.apply_import(_hourly_result(hourly)) is False,
              "an import without peaks before: apply_import returns False")
        check(not dlg.btn_table.isChecked() and dlg.month_table.isHidden(),
              "hourly data: the table is hidden by default")
        _set_combo(dlg.cmb_view_res, "monthly")
        dlg.btn_table.setChecked(True)
        note = dlg.month_table.lbl_note.text()
        check(not dlg.month_table.isHidden() and note.startswith("Hourly data contains its peaks")
              and "not saved" not in note,
              "hourly data, monthly view: the monthly table and its note (no peaks kept)")
        cells = dlg.month_table.table
        check(all(not (cells.item(r, c).flags() & mtw.Qt.ItemFlag.ItemIsEditable)
                  for r in range(13) for c in range(mtw.N_COLS)), "hourly data: read-only")
        jan = cells.item(0, mtw.column("heat", mtw.PEAK)).text()
        check(abs(float(jan) - hourly[:730].max() / 1e3) < 1e-3,
              f"hourly data: January's highest power {jan} kW")
        none, pnotes = gui_adapter.plant_peaks(
            {"demand": {**state, monthly_table.PEAKS_KEY: demand["monthly_peaks"]}},
            hourly, "S1")
        check(none is None and pnotes and "not monthly" in pnotes[0],
              "plant_peaks with hourly data: no peaks, a note")
        dlg.deleteLater()
        # the message of "Import from file" (the import assistant accepted as it guesses)
        folder = tempfile.mkdtemp(prefix="demand_key_import_")
        csv_path = _german_csv(folder)[0]
        real_open = QFileDialog.getOpenFileName
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (csv_path, ""))
        fields["accept_assistant"] = True
        try:
            dlg = _window(demand, 10)
            n_messages = len(messages)
            dlg.import_from_file()
            shown = messages[n_messages:]
            check(len(shown) == 1 and "The peak loads of the previous load data were removed. "
                  "Enter them again in the monthly table if they still apply." in shown[0]
                  and monthly_table.PEAKS_KEY not in dlg.collect_state(),
                  "an import removes the peaks, with the message")
            dlg.deleteLater()
        finally:
            QFileDialog.getOpenFileName = real_open
            fields.pop("accept_assistant", None)
            shutil.rmtree(folder, ignore_errors=True)
    finally:
        QDialog.exec = real_exec
        QMessageBox.information, QMessageBox.warning = real_info, real_warn
    check(gui_adapter.missing_profile_text({"table_data": [["1", "2"]]}).startswith(
        "no load profile. The old monthly table"), "old-table text")
    check(gui_adapter.missing_profile_text({}).startswith("no load profile. Enter the monthly"),
          "no-profile text")
    check(gui_adapter.missing_profile_text(demand) == "", "no text with a profile")


# ---------------------------------------------------------------------------
# 4. BHE window keys (the soil and flow batch)
# ---------------------------------------------------------------------------
_FLOW_KEYS = ("spreizung_kuehlen", "variabler_volumenstrom", "min_volumenstrom")


class _SystemPage(QWidget):
    """The system page the BHE window reads its states from (boreholes, load profile)."""

    def __init__(self, states):
        super().__init__()
        self.array_states = states


def _bhe_window(ews, states=None):
    page = _SystemPage(states or {})
    dlg = BHEDialog(page, initial_data=copy.deepcopy(ews) if ews else None)
    dlg._page = page  # the page owns the window: keep it alive with it
    return dlg


def _bhe_resaved(ews, states=None):
    dlg = _bhe_window(ews, states)
    state = dlg.collect_state()
    dlg.deleteLater()
    return state


def check_bhe_projects():
    paths = sorted(
        set(glob.glob(os.path.join(ROOT, "test", "*.optigeos")))
        | set(glob.glob(os.path.join(ROOT, "test", "stage_checks", "*.optigeos")))
    )
    for path in paths:
        name = os.path.relpath(path, ROOT)
        project = _load(path)
        key = run_cache.inputs_key(project)
        again = copy.deepcopy(project)
        thermo_same, flow_keys = True, []
        for _k, states in (again.get("arrays") or {}).items():
            ews = (states or {}).get("ews")
            if not ews:
                continue  # the window was never saved for this system
            new = _bhe_resaved(ews, states)
            thermo_same &= (new.get("thermo") or {}) == (ews.get("thermo") or {})
            flow_keys += [k for k in _FLOW_KEYS if k in (new.get("thermo") or {})]
            states["ews"] = new
        new_key = run_cache.inputs_key(again)
        if new_key == key:
            check(not flow_keys, f"{name}: inputs_key unchanged after load/save of the BHE window")
        else:
            # until run_cache leaves out the new keys at their defaults, the thermo dicts
            # decide (the other ews keys are the window's as before this batch)
            NOTED.append(f"{name}: inputs_key changed by the BHE window (thermo equal: "
                         f"{thermo_same})")
            check(thermo_same and not flow_keys,
                  f"{name}: BHE window keeps the thermo keys (inputs_key changed otherwise)")


def check_bhe_flow_keys():
    s2 = _load(os.path.join(ROOT, "test", "stage_checks", "S2_systemdesign.optigeos"))
    states = s2["arrays"]["1"]
    ews = copy.deepcopy(states["ews"])
    # the new keys round trip and are removed at their defaults
    ews["thermo"] = {"flow_option": "fest_spreizung", "volumenstrom": "", "spreizung": "3",
                     "spreizung_kuehlen": "4", "variabler_volumenstrom": True,
                     "min_volumenstrom": "20", "pump_mode": "modulating"}
    dlg = _bhe_window(ews, states)
    check(dlg.collect_state()["thermo"] == ews["thermo"],
          "new thermo keys written and read back unchanged")
    check(dlg.inp_spr_cool.isEnabled() and dlg.chk_var.isEnabled() and dlg.inp_min.isEnabled()
          and not dlg.inp_vol.isEnabled(), "fixed spread + variable flow: all flow fields on")
    dlg.chk_var.setChecked(False)
    check(not dlg.inp_min.isEnabled() and dlg.inp_spr_cool.isEnabled(),
          "variable flow off: the minimum flow is disabled")
    dlg.inp_spr_cool.setText("")
    dlg.inp_min.setText("")
    thermo = dlg.collect_state()["thermo"]
    check(not any(k in thermo for k in _FLOW_KEYS) and thermo["spreizung"] == "3",
          f"defaults are not written: {sorted(thermo)}")
    check(dlg.inp_spr_cool.placeholderText() == "3", "cooling placeholder = the heating spread")
    dlg.rad_pro_sonde.setChecked(True)
    check(not (dlg.inp_spr.isEnabled() or dlg.inp_spr_cool.isEnabled() or dlg.chk_var.isEnabled()
               or dlg.inp_min.isEnabled()) and dlg.inp_vol.isEnabled(),
          "per borehole: only the volume flow is enabled")
    dlg.inp_vol.setText("1.2")
    note = dlg.inp_vol._field_note.text()
    check("Laminar flow at this flow: Re 2126 per pipe" in note, f"laminar note: {note!r}")
    dlg.rad_pro_anlage.setChecked(True)
    check(dlg.inp_vol.isEnabled() and not dlg.chk_var.isEnabled(),
          "per borehole field: only the volume flow is enabled")
    dlg.deleteLater()
    re = plausibility.pipe_reynolds(states["ews"], 1.2, "2U")
    check(re is not None and round(re) == 2126, f"Re per pipe, S2 fluid, 2U, 1.2 m³/h: {re:.1f}")
    # a monthly load profile: the note under "Variable flow"
    s5 = _load(os.path.join(ROOT, "test", "stage_checks", "S5_monthly_peaks.optigeos"))
    s5_states = s5["arrays"]["1"]
    dlg = _bhe_window(ews, s5_states)
    dlg.chk_var.setChecked(True)
    text = dlg.lbl_var_note.text()
    check(not dlg.lbl_var_note.isHidden() and "monthly load profile" in text,
          f"monthly profile note: {text!r}")
    heat, cool = plausibility.peak_ground_loads(s5_states)
    check(max(heat, cool) == plausibility.peak_ground_load(s5_states),
          f"peak_ground_loads ({heat:.0f}, {cool:.0f}) W: the larger is peak_ground_load")
    dlg.deleteLater()


# ---------------------------------------------------------------------------
# 5. the T2 demand window
# ---------------------------------------------------------------------------
def check_view():
    s1 = _s1()
    building = {**s1["arrays"]["1"]["demand"], "source": "building"}
    dlg = _window(building, 10)
    before = dlg.collect_state()
    resolutions = [dlg.cmb_view_res.itemData(i) for i in range(dlg.cmb_view_res.count())]
    periods = [dlg.cmb_period.itemData(i) for i in range(dlg.cmb_period.count())]
    check(resolutions == ["hourly", "daily", "monthly", "annual"] and periods == [1, PERIOD_ALL],
          f"hourly data for one year: resolutions {resolutions}, periods {periods}")
    check(dlg._show() == "both" and dlg.cmb_view_res.currentData() == "hourly",
          "defaults: Both, the data's own resolution, one year")
    dlg.btn_table.setChecked(True)
    changed = []
    for res in resolutions:
        _set_combo(dlg.cmb_view_res, res)
        for period in periods:
            _set_combo(dlg.cmb_period, period)
            for button in (dlg.btn_show_building, dlg.btn_show_ground, dlg.btn_show_both):
                button.click()
                if dlg.collect_state() != before:
                    changed.append((res, period, button.text()))
    check(not changed,
          f"the view never changes collect_state ({len(resolutions) * 6} views) {changed[:3]}")
    # the load table follows the view (the rows of the export)
    _set_combo(dlg.cmb_view_res, "hourly")
    _set_combo(dlg.cmb_period, 1)
    headers, rows = demand_export.table_rows(dlg._model_demand(), resolution="hourly", period=1,
                                             years=10)
    check(dlg.profile_table.row_count() == 8760 and dlg.profile_table.headers() == headers
          and dlg.profile_table.text(0, 0) == "1",
          f"hourly, one year: the load table has 8760 rows {headers}")
    _set_combo(dlg.cmb_view_res, "annual")
    _set_combo(dlg.cmb_period, PERIOD_ALL)
    check(dlg.profile_table.row_count() == 10,
          f"annual, whole simulation: 10 operating years ({dlg.profile_table.row_count()})")
    check(len(dlg.figure.axes[0].patches) >= 40, "annual view: bars per operating year")
    # monthly aggregation of hourly data = _table_blocks
    values = np.asarray(building["profile_values"], dtype=float)
    blocks = dlg._table_blocks(0)
    pos, neg = demand_model.energies(values, 1, "monthly")
    hi, lo = demand_model.bucket_peaks(values, 1, "monthly")
    check(np.allclose(pos, blocks["heat"][0], rtol=1e-12, atol=0)
          and np.allclose(neg, blocks["cool"][0], rtol=1e-12, atol=0)
          and np.array_equal(hi, blocks["heat"][1]) and np.array_equal(lo, blocks["cool"][1]),
          "monthly aggregation of hourly data equals _table_blocks (energy and highest power)")
    ground = _window(s1["arrays"]["1"]["demand"], 10)
    _set_combo(ground.cmb_view_res, "monthly")
    view = ground._view()
    check(np.allclose(view.ground_pos * 730 / 1e3, blocks["heat"][0], rtol=1e-12)
          and np.allclose(view.ground_neg * 730 / 1e3, blocks["cool"][0], rtol=1e-12),
          "monthly view of a ground load: extraction / injection per month = the blocks")
    s5 = _load(os.path.join(ROOT, "test", "stage_checks", "S5_monthly_peaks.optigeos"))
    monthly = _window(s5["arrays"]["1"]["demand"], 10)
    options = [monthly.cmb_view_res.itemData(i) for i in range(monthly.cmb_view_res.count())]
    check(options == ["monthly", "annual"], f"monthly data: resolutions {options}")
    for d in (dlg, ground, monthly):
        d.deleteLater()


def check_render():
    s1 = _s1()
    demand = s1["arrays"]["1"]["demand"]
    grabbed = []
    for name, data in (("building", {**demand, "source": "building"}), ("ground", demand),
                       ("empty", None)):
        dlg = _window(data, 10)
        dlg.resize(1300, 880)
        dlg.show()
        APP.processEvents()
        image = dlg.grab()
        grabbed.append((name, not image.isNull() and image.width() > 0))
        dlg.close()
        dlg.deleteLater()
    check(all(ok for _n, ok in grabbed), f"grab() of the window: {grabbed}")
    host = _window(None, 10)
    for dialog in (TemplateDialog(host, kind="ground"), MonthlyCopDialog(host, monthly=True),
                   ImportAssistant(host, path=None, years=10)):
        dialog.show()
        APP.processEvents()
        image = dialog.grab()
        check(not image.isNull(), f"grab() of {type(dialog).__name__}")
        dialog.close()
    host.deleteLater()


def _german_csv(folder, both=False):
    rng = np.random.default_rng(7)
    t = np.arange(8760)
    season = np.cos(2 * np.pi * t / 8760)
    heat = np.round(np.clip(60 * season + rng.normal(0, 4, 8760), 0, None), 3)
    cool = np.round(np.clip(-50 * season + rng.normal(0, 4, 8760) - 5, 0, None), 3)
    cool[(heat > 0) & (cool > 0)] = 0.0
    if both:
        heat[100], cool[100] = 5.0, 2.0
    dhw = np.round(1.5 + 0.5 * np.sin(2 * np.pi * t / 24) ** 2, 3)
    path = os.path.join(folder, "lastgang_buero.csv")
    with open(path, "w", encoding="utf-8") as f:
        f.write("Zeit;Heizlast [kW];Kühllast [kW];TWW [kW]\n")
        for i in range(8760):
            f.write(f"{i + 1};{heat[i]:.3f};{cool[i]:.3f};{dhw[i]:.3f}\n".replace(".", ","))
    return path, heat, cool, dhw


def check_import(folder):
    path, heat, cool, dhw = _german_csv(folder)
    dlg = _window(None, 10)
    assistant = ImportAssistant(dlg, path=path, years=10, previous=dlg._record)
    spec = assistant.spec()
    check(spec.kind == "building" and spec.resolution == "hourly" and spec.years == 1
          and spec.unit == "kW" and spec.roles == ("none", "heat", "cool", "dhw"),
          f"assistant guesses: {spec}")
    check(not assistant.problems() and assistant.btn_import.isEnabled()
          and assistant.lbl_result.text().startswith(
              "Result: Hourly values (1 year) · Building load"),
          f"assistant: Import enabled, {assistant.lbl_result.text()!r}")
    check(assistant.cmb_sheet.isHidden() and not assistant._repeat_shown
          and assistant.cmb_sign.isHidden(), "assistant: no sheet, repeat or sign for this file")
    result = assistant.result()
    dlg.apply_import(result)
    state = dlg.collect_state()
    want = heat * 1e3 - cool * 1e3
    check(np.allclose(state["profile_values"], want, rtol=1e-12, atol=1e-9)
          and np.allclose(state["profile_dhw"], dhw * 1e3, rtol=1e-12, atol=1e-9),
          "apply_import: profile_values = (H - C) x 1000, profile_dhw = D x 1000")
    record = state.get("import") or {}
    check("profile_heat" not in state and state["dhw"] is True
          and state.get("dhw_source") == "profile" and state.get("source") == "building"
          and state.get("cooling_mode") == "passive" and record.get("origin") == "file"
          and record.get("columns") == {"heat": "Heizlast [kW]", "cool": "Kühllast [kW]",
                                        "dhw": "TWW [kW]"},
          f"apply_import: keys {sorted(k for k in state if not k.startswith('profile_'))}")
    check(dlg.lbl_data_source.text() == "lastgang_buero.csv"
          and dlg.lbl_data_kind.text() == "Building load: heating, cooling, hot water"
          and dlg.rad_dhw_profile.isChecked() and "TWW [kW]" in dlg.rad_dhw_profile.text(),
          f"data card: {dlg.lbl_data_source.text()!r}, {dlg.lbl_data_kind.text()!r}")
    check(dlg.box_table_kind.isHidden(), "imported data: the load type is fixed (no radios)")
    # the choices of the last import are used again for the same file
    previous = dict(record, unit="W", sign=1)
    again = ImportAssistant(dlg, path=path, years=10, previous=previous)
    check(again.spec().unit == "W" and again.spec().roles == ("none", "heat", "cool", "dhw"),
          f"importing again: the previous choices ({again.spec().unit})")
    again.rad_ground.click()
    check(again.spec().roles == ("none", "heat", "cool", "none")
          and [again.role_boxes[1].itemData(i) for i in range(again.role_boxes[1].count())]
          == ["none", "heat", "cool", "net"], "assistant: a ground load has no hot-water use")
    again.role_boxes[1].setCurrentIndex(again.role_boxes[1].findData("net"))
    check(not again.btn_import.isEnabled() and again.result() is None
          and again.problems() == ["Use either a net column or heating and cooling columns."]
          and again.lbl_problems.text() == again.problems()[0],
          f"assistant: a net column with an injection column blocks the import {again.problems()}")
    # one hour with heating and cooling: the split is stored
    path2, *_rest = _german_csv(folder, both=True)
    third = ImportAssistant(dlg, path=path2, years=10)
    dlg.apply_import(third.result())
    check("profile_heat" in dlg.collect_state(),
          "an hour with heating and cooling stores the split")
    for d in (assistant, again, third, dlg):
        d.deleteLater()


def check_export(folder):
    s1 = _s1()
    dlg = _window({**s1["arrays"]["1"]["demand"], "source": "building", "dhw": True,
                   "dhw_total": "15", "dhw_cop": "3.2"}, 10)
    written = {}
    for name, style in (("table_de.csv", "de"), ("table_en.csv", "en")):
        path = dlg.export_table(os.path.join(folder, name), style=style)
        written[name] = os.path.getsize(path)
    with open(os.path.join(folder, "table_de.csv"), encoding="utf-8-sig") as f:
        head_de, first_de = f.readline(), f.readline()
    with open(os.path.join(folder, "table_en.csv"), encoding="utf-8-sig") as f:
        head_en, first_en = f.readline(), f.readline()
    check(head_de.startswith("Year;Hour;Month;Heating [kW]") and "," in first_de
          and head_en.startswith("Year,Hour,Month,Heating [kW]") and "." in first_en,
          f"CSV German / English: {head_de.strip()!r}")
    _set_combo(dlg.cmb_view_res, "monthly")
    path = dlg.export_table(os.path.join(folder, "table.xlsx"))
    written["table.xlsx"] = os.path.getsize(path)
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True)
    check(book.sheetnames == ["Load profile", "Monthly values", "Settings"],
          f"XLSX sheets {book.sheetnames}")
    book.close()
    for ext in ("png", "svg", "pdf"):
        path = dlg.export_chart(os.path.join(folder, f"chart.{ext}"))
        written[f"chart.{ext}"] = os.path.getsize(path)
    check(all(size > 0 for size in written.values()) and len(written) == 6,
          f"export files written: {written}")
    raw = demand_import.read_table(os.path.join(folder, "table_de.csv"))
    check(raw.n_rows == 8760 and raw.decimal == ",", "the German CSV reads back (8760 rows)")
    dlg.deleteLater()


def check_c22_and_conversion():
    # an empty demand set to building load starts with free cooling
    dlg = _window(None, 10)
    check(dlg.rad_cool_passive.isChecked() and dlg.collect_state().get("cooling_mode") == "passive",
          "C22: an empty demand (building load) collects cooling_mode 'passive'")
    dlg.deleteLater()
    dlg = _window({"source": "ground"}, 10)
    dlg.rad_building.click()
    state = dlg.collect_state()
    check(state.get("source") == "building" and state.get("cooling_mode") == "passive",
          "C22: a new ground demand switched to building load: 'passive'")
    dlg.deleteLater()
    # a stored building demand without the key: the chiller and the legacy note
    s1 = _s1()
    legacy = {**s1["arrays"]["1"]["demand"], "source": "building"}
    dlg = _window(legacy, 10)
    state = dlg.collect_state()
    check(dlg.rad_cool_active.isChecked() and not dlg.lbl_legacy.isHidden()
          and "cooling_mode" not in state and not set(state) & T2,
          "C22: a legacy building demand shows the chiller and the note, writes no T2 key")
    ground_active = demand_model.ground_load(dlg._model_demand())
    dlg.rad_cool_passive.click()
    state = dlg.collect_state()
    ground_passive = demand_model.ground_load(dlg._model_demand())
    check(state.get("cooling_mode") == "passive" and dlg.lbl_legacy.isHidden()
          and ground_passive.min() > ground_active.min(),
          "a click on free cooling writes the key, hides the note, injects less")
    # validation (D5)
    dlg.inp_cop.setText("0.8")
    levels = dlg._mark_demand_fields()
    check("invalid" in levels and dlg.inp_cop._field_note.text() == "The COP must be 1 or more.",
          "COP 0.8: refused (COP must be 1 or more)")
    dlg.inp_cop.setText("4.5")
    dlg.rad_cool_mixed.click()
    dlg.inp_free_share.setText("120")
    levels = dlg._mark_demand_fields()
    check("invalid" in levels
          and dlg.inp_free_share._field_note.text() == "Enter a share from 0 to 100 %.",
          "share 120 %: refused")
    dlg.inp_free_share.setText("50")
    check("free_cooling_share" in dlg.collect_state(), "mixed: the share is written")
    dlg.rad_cool_active.click()
    check("free_cooling_share" not in dlg.collect_state(), "not mixed: no share key")
    dlg.inp_eer.setText("0")
    levels = dlg._mark_demand_fields()
    check("invalid" in levels and dlg.inp_eer._field_note.text() == "Value must be greater than 0",
          "EER 0 with the chiller: refused")
    dlg.inp_eer.setText("5.2")
    check(not any(dlg._mark_demand_fields()), "valid inputs: no mark")
    # monthly COP / EER
    dlg.set_monthly_cop(True, ["4"] + [""] * 11, None)
    state = dlg.collect_state()
    check(state.get("cop_mode") == "monthly" and state.get("cop_monthly")[0] == "4"
          and len(state.get("eer_monthly")) == 12
          and dlg.lbl_cop_monthly.text().startswith("Monthly COP 4–4.5"),
          f"monthly COP: keys written, {dlg.lbl_cop_monthly.text()!r}")
    dlg.set_monthly_cop(True, ["0.5"] + [""] * 11, None)
    check(dlg.lbl_cop_monthly.text() == "The COP must be 1 or more."
          and any(dlg._mark_demand_fields()),
          "monthly COP 0.5: refused")
    dlg.set_monthly_cop(False)
    check(not {"cop_mode", "cop_monthly", "eer_monthly"} & set(dlg.collect_state()),
          "monthly values off: the three keys removed")
    probe = MonthlyCopDialog(dlg, monthly=True, eer_values=["0"] + [""] * 11)
    check(probe.problem() == "The EER must be greater than 0.", "MonthlyCopDialog: EER 0 refused")
    probe.deleteLater()
    # hot water from the file that does not fit
    dlg._profile_dhw = np.ones(10)
    dlg.chk_dhw.setChecked(True)
    dlg.rad_dhw_profile.setVisible(True)
    dlg.rad_dhw_profile.setChecked(True)
    levels = dlg._mark_demand_fields()
    check("invalid" in levels and dlg.lbl_dhw_note.text().startswith(
        "The hot-water values from the file do not fit"),
          "a short hot-water column: refused with the note")
    dlg.deleteLater()
    # the worked example (demand.md 3.4): office 150 / 60 MWh, COP 4.5, EER 5.2, DHW 15 / 3.2
    dlg = _window(None, 10)
    dlg.apply_import(demand_import.template_result("Office building", "150", "60", "building"))
    dlg.chk_dhw.setChecked(True)
    found = {}
    for mode in ("passive", "active", "mixed"):
        dlg._cool_buttons[mode].click()
        found[mode] = dlg.lbl_result.text()
    want = {
        "passive": "Ground, year 1: extraction 120.4 · injection 53.4 MWh/a",
        "active": "Ground, year 1: extraction 120.2 · injection 64.8 MWh/a",
        "mixed": "Ground, year 1: extraction 120.3 · injection 59.1 MWh/a",
    }
    check(found == want, f"worked example in the result line: {found}")
    check(dlg.lbl_totals.text().startswith(
        "Year 1 — building: heating 150.0 · cooling 60.0 · hot water 15.0 MWh"),
          f"totals line: {dlg.lbl_totals.text()!r}")
    dlg.deleteLater()


# ---------------------------------------------------------------------------
# 6. batch P1: the demand window items of the partners' feedback
# ---------------------------------------------------------------------------
class _Patched:
    """Question boxes and the template window answered by the check (restored on exit)."""

    def __init__(self):
        self.messages, self.texts, self.questions = [], [], []
        self.answer = QMessageBox.StandardButton.Yes

    def __enter__(self):
        self._saved = (QDialog.exec, QMessageBox.information, QMessageBox.warning,
                       QMessageBox.question)
        real_exec = QDialog.exec

        def fake_exec(dialog):
            if not isinstance(dialog, TemplateDialog):
                return real_exec(dialog)
            edits = [e for e in dialog.findChildren(QLineEdit) if e.objectName() == "formInput"]
            for edit, text in zip(edits, self.texts):
                edit.setText(text)
            [b for b in dialog.findChildren(QPushButton)
             if b.objectName() == "dialogPrimary"][0].click()
            return int(QDialog.DialogCode.Accepted) if dialog.result is not None else 0

        def question(*args, **_kw):
            self.questions.append(args[2])
            return self.answer

        QDialog.exec = fake_exec
        QMessageBox.information = staticmethod(lambda *a, **k: self.messages.append(a[2]))
        QMessageBox.warning = staticmethod(lambda *a, **k: self.messages.append(a[2]))
        QMessageBox.question = staticmethod(question)
        return self

    def __exit__(self, *_exc):
        (QDialog.exec, QMessageBox.information, QMessageBox.warning,
         QMessageBox.question) = self._saved
        return False


def _markers_kw(dlg):
    """``[(marker, face colour, [kW])]`` of the peak markers on the chart."""
    out = []
    for line in dlg.figure.axes[0].get_lines():
        if line.get_marker() in ("^", "v") and line.get_linestyle() in ("None", "none", ""):
            out.append((line.get_marker(), str(line.get_markerfacecolor()),
                        [round(float(v), 2) for v in line.get_ydata()]))
    return out


def check_p1_pe11():
    """the project partner's PE-11 sequence (the analysis' repro_pe11.py)."""
    with _Patched() as box:
        dlg = _window(None, 50)
        dlg.chk_dhw.setChecked(True)
        box.texts = ["2000", "1000", "500", "500", "6"]
        dlg.import_from_template()
        state1 = dlg.collect_state()
        peaks1 = state1.get(monthly_table.PEAKS_KEY) or {}
        check(sorted(int(m) for m in peaks1.get("heat", {})) == [2, 3]
              and sorted(int(m) for m in peaks1.get("cool", {})) == list(range(4, 11)),
              "PE-11 step 1: heating peaks February-March, cooling peaks April-October")
        dlg.deleteLater()
        dlg = _window(state1, 50)  # saved and opened again
        box.texts = ["2000", "0", "", "", "6"]
        dlg.import_from_template()
        state = dlg.collect_state()
        check(monthly_table.PEAKS_KEY not in state, "PE-11 step 3: no monthly_peaks in the state")
        check(monthly_table.peak_problem(state, 50) == "", "PE-11 step 3: peak_problem is ''")
        check(gui_adapter.plant_peaks({"demand": state}, np.zeros(600), "System 1") == (None, []),
              "PE-11 step 3: plant_peaks(...) == (None, [])")
        base = _cell(dlg, 3, "cool", mtw.BASE).text()
        check(base == "0", f"PE-11 step 3: the April cooling base load is the mean, 0 ({base!r})")
        check(state.get("cooling_mode") == "none" and dlg.rad_cool_none.isChecked(),
              "PE-11 step 3: heating-only data selects 'No cooling' (V-10a)")
        box.texts = ["2000", "1000", "", "500", "6"]
        n_messages = len(box.messages)
        dlg.import_from_template()
        state = dlg.collect_state()
        peaks = state.get(monthly_table.PEAKS_KEY) or {}
        check(not peaks.get("heat") and sorted(int(m) for m in peaks.get("cool", {}))
              == list(range(4, 11)), "PE-11 again with a cooling peak: only cooling months")
        shown = " ".join(box.messages[n_messages:])
        check(state.get("cooling_mode") == "passive" and "the cooling type is set to Free "
              "cooling (passive)" in shown,
              "data with cooling while 'No cooling' is chosen: free cooling, said in the message")
        dlg.deleteLater()


def check_p1_cooling():
    """V-10a / V-10b: "No cooling"."""
    with _Patched() as box:
        dlg = _window(None, 10)
        box.texts = ["2000", "0", "", "", "6"]
        dlg.import_from_template()
        state = dlg.collect_state()
        cool_cells = [_cell(dlg, r, "cool", f) for r in range(12)
                      for f in (mtw.ENERGY, mtw.PEAK)]
        check(dlg.rad_cool_none.isChecked() and not dlg.inp_eer.isEnabled()
              and not dlg.inp_free_share.isEnabled() and not dlg.inp_grenz.isEnabled(),
              "heating-only template: 'No cooling', EER / share / temperature disabled")
        check(all(not (c.flags() & mtw.Qt.ItemFlag.ItemIsEditable) for c in cool_cells)
              and all(c.foreground().color().name().upper() == mtw._GREY_TEXT for c in cool_cells),
              "'No cooling': the cooling columns are grey and read-only")
        check(demand_model.conversion_text(state) == "COP 4.5, no cooling"
              and demand_model.cooling_text(state) == "no cooling"
              and demand_model.cooling_text(state, german=True) == "keine Kühlung",
              f"texts: {demand_model.conversion_text(state)!r}, {demand_model.cooling_text(state)!r}")
        check(dlg.lbl_no_cooling.isHidden(), "no note without cooling in the data")
        dlg.deleteLater()
        # cooling in the data and "No cooling" chosen: not used, a note, undone by a type
        dlg = _window(None, 10)
        box.texts = ["2000", "1000", "", "", "6"]
        dlg.import_from_template()
        dlg.chk_dhw.setChecked(True)
        dlg.month_table.edit_cell(6, mtw.column("cool", mtw.PEAK), "400")
        passive = demand_model.ground_load(dlg._model_demand())
        counts = monthly_table.peak_counts(dlg.collect_state())
        dlg.rad_cool_none.click()
        state = dlg.collect_state()
        none = demand_model.ground_load(dlg._model_demand())
        parts = demand_model.building_parts(state)
        g_h = 1 - 1 / 4.5
        q_dhw = demand_model.dhw_ground_w(state)
        check(np.allclose(none, parts.heat_w * g_h + q_dhw, rtol=0, atol=1e-9)
              and none.min() > 0, "'No cooling': ground load = heating x g_h + hot water")
        note = dlg.lbl_no_cooling.text()
        check(not dlg.lbl_no_cooling.isHidden() and note.startswith(
            "The load data contains 1000.0 MWh/a of cooling. With No cooling it is not passed"),
              f"the note on the cooling in the data: {note[:60]!r}")
        found = gui_adapter.plant_peaks({"demand": state}, np.zeros(12), "S")[0]
        check(counts == (0, 1) and found is None and monthly_table.peak_counts(state) == (0, 0)
              and (state.get(monthly_table.PEAKS_KEY) or {}).get("cool"),
              "'No cooling': the cooling peak is kept in the key but not used")
        dlg.rad_cool_passive.click()
        check(np.array_equal(demand_model.ground_load(dlg._model_demand()), passive),
              "choosing free cooling again restores the ground load")
        dlg.deleteLater()
    # V-10b: a stored heating-only building demand is never relabelled
    stored = {"source": "building", "cop": "4.5", "eer": "5.2",
              "profile_values": [monthly_table.mean_w(e) for e in (7, 6, 5, 2, 0, 0, 0, 0, 0,
                                                                     2, 5, 6.5)]}
    again = _resaved(stored, 10)
    check("cooling_mode" not in again
          and demand_model.cooling_text(stored) == "no cooling (no cooling in the load data)"
          and demand_model.conversion_text(stored)
          == "COP 4.5, no cooling (no cooling in the load data)",
          "V-10b: stored heating-only demand: not relabelled, texts say no cooling in the data")


def _v05_demand(**extra):
    demand = {
        "source": "building", "cop": "4.5", "eer": "5.2", "cooling_mode": "passive",
        "dhw": True, "dhw_total": "15", "dhw_cop": "3.2",
        "profile_values": [monthly_table.mean_w(e) for e in (7, 6, 5, 2, 0, 0, 0, 0, 0, 2, 5,
                                                              6.5)],
        "monthly_peaks": {"heat": {"1": {"power_w": 13500.0, "hours": 6, "position": "end"}}},
    }
    demand.update(extra)
    return demand


def check_p1_peak_dhw():
    """V-05a / V-05b: what a heating peak is, where the hot water is added."""
    dlg = _window(_v05_demand(), 20)
    dlg.resize(1300, 880)
    dlg.show()
    APP.processEvents()
    state = dlg.collect_state()
    check(not dlg.chk_peak_dhw.isHidden() and not dlg.chk_peak_dhw.isChecked()
          and demand_model.PEAK_DHW_KEY not in state,
          "V-05b: the box shows with hot water, not ticked, no key for a stored demand")
    marks = _markers_kw(dlg)
    check(marks == [("^", "#D32F2F", [15.21]), ("^", "none", [11.68])],
          f"(b) hot water added: chart markers 15.21 / 11.68 kW {marks}")
    legend = [t.get_text() for t in dlg.figure.axes[0].get_legend().get_texts()]
    check("Peak load (heating + hot water)" in legend, f"V-05a legend: {legend}")
    tip = dlg.month_table.table.horizontalHeaderItem(mtw.column("heat", mtw.PEAK)).toolTip()
    check(tip.startswith("Heating peak of the building, without hot water [kW]."),
          f"V-05a peak column tooltip: {tip[:60]!r}")
    q = monthly_table.mean_w(7)
    base_b = peak_model.base_load_w(q, 13500.0, 6) / 1e3
    check(_cell(dlg, 0, "heat", mtw.BASE).text() == mtw.number_text(base_b, 2),
          f"(b) January base load {base_b:.2f} kW")
    found = gui_adapter.plant_peaks({"demand": state}, np.zeros(12 * 20), "S")[0]
    check(abs(found.heat_load_w[0] / 1e3 - 11.677) < 1e-3,
          f"(b) ground load during the peak {found.heat_load_w[0] / 1e3:.3f} kW")
    dlg.chk_peak_dhw.setChecked(True)
    APP.processEvents()
    state = dlg.collect_state()
    marks = _markers_kw(dlg)
    check(state.get(demand_model.PEAK_DHW_KEY) is True
          and marks == [("^", "#D32F2F", [13.5]), ("^", "none", [10.35])],
          f"(a) peaks include hot water: key True, chart markers 13.5 / 10.35 kW {marks}")
    item = dlg.month_table.table.horizontalHeaderItem(mtw.column("heat", mtw.PEAK))
    header, tip = item.text(), item.toolTip()
    check(header.replace("\n", " ") == "Peak + hot water [kW]"
          and tip.startswith("Peak incl. hot water [kW]\n"),
          f"(a) short header {header!r}, the full name in its tooltip {tip[:40]!r} (batch P2)")
    d_b = 15e6 / 8760
    base_a = peak_model.base_load_w(q, 13500.0 - d_b, 6) / 1e3
    check(_cell(dlg, 0, "heat", mtw.BASE).text() == mtw.number_text(base_a, 2),
          f"(a) January base load {base_a:.2f} kW (P - D)")
    found = gui_adapter.plant_peaks({"demand": state}, np.zeros(12 * 20), "S")[0]
    check(abs(found.heat_load_w[0] / 1e3 - 10.345) < 1e-3,
          f"(a) ground load during the peak {found.heat_load_w[0] / 1e3:.3f} kW")
    dlg.chk_peak_dhw.setChecked(False)
    check(demand_model.PEAK_DHW_KEY not in dlg.collect_state(), "unticked again: no key")
    dlg.chk_dhw.setChecked(False)
    check(dlg.chk_peak_dhw.isHidden(), "hot water off: the box is hidden")
    dlg.hide()
    dlg.deleteLater()
    loaded = _resaved(_v05_demand(peak_dhw_included=False), 20)
    check(loaded.get(demand_model.PEAK_DHW_KEY) is False, "a loaded key is written back (False)")
    check(demand_model.PEAK_DHW_INCLUDED_DEFAULT is True
          and _resaved(None, 20).get(demand_model.PEAK_DHW_KEY) is True,
          "owner decision 3: a new demand is ticked (key True)")
    host = _window(None, 10)
    labels = []
    for peak_dhw in (False, True):
        probe = TemplateDialog(host, kind="building", peak_dhw=peak_dhw)
        labels.append(probe.lbl_heat_peak.text())
        probe.deleteLater()
    check(labels == ["Heating peak of the building, without hot water [kW]",
                     "Heating peak incl. hot water (heat-pump capacity) [kW]"],
          f"template field: {labels}")
    host.deleteLater()


def check_p1_zero_and_cells():
    """ROB-08 (window) and ROB-14 / ROB-16 (monthly cells)."""
    dlg = _window(None, 10)
    dlg.month_table.edit_cell(0, mtw.column("heat", mtw.ENERGY), "0")
    check(dlg.imported_values is None and dlg.lbl_profile_note.text() == "Load profile is missing",
          "ROB-08: a 0 typed without a profile creates nothing")
    dlg.month_table.edit_cell(0, mtw.column("heat", mtw.ENERGY), "5")
    dlg.month_table.edit_cell(0, mtw.column("heat", mtw.ENERGY), "0")
    state = dlg.collect_state()
    note = dlg.lbl_profile_note.text()
    check(len(state.get("profile_values") or []) == 12 and note == "The load profile has only "
          "zeros: enter the monthly energies or import a load profile."
          and dlg.lbl_profile_note.property("state") == "warn"
          and "empty" not in dlg._mark_demand_fields(),
          "ROB-08: a table of zeros: the warning note, Save allowed")
    check(demand_model.load_is_zero(state)
          and gui_adapter.missing_profile_text(state).startswith("the load profile has only zeros"),
          "ROB-08: load_is_zero and the run's text")
    dlg.chk_dhw.setChecked(True)
    check(dlg.lbl_profile_note.isHidden() and not demand_model.load_is_zero(dlg.collect_state()),
          "ROB-08: hot water alone is a load")
    dlg.deleteLater()
    # cells: text that is no number, an emptied cell, a decimal comma
    with _Patched() as box:
        dlg = _window(None, 10)
        box.texts = ["2000", "1000", "", "", "6"]
        dlg.import_from_template()
        saved = []
        dlg.data_saved.connect(saved.append)
        before = np.array(dlg.imported_values)
        table = dlg.month_table
        table.edit_cell(0, mtw.column("heat", mtw.ENERGY), "abc")
        cell = _cell(dlg, 0, "heat", mtw.ENERGY)
        check(cell.text() == "abc" and cell.background().color().name().upper() == mtw._ERROR_FILL
              and cell.toolTip().startswith("Not a number") and np.array_equal(
                  dlg.imported_values, before) and table.entry_problems()
              == [("heat", 0, mtw.ENERGY, "invalid")],
              "ROB-16: 'abc' stays red with a tooltip and is not taken")
        table.edit_cell(1, mtw.column("heat", mtw.ENERGY), "")
        cell = _cell(dlg, 1, "heat", mtw.ENERGY)
        check(cell.text() == "" and cell.background().color().name().upper() == mtw._EMPTY_FILL
              and np.array_equal(dlg.imported_values, before) and len(table.entry_problems()) == 2,
              "ROB-14: an emptied cell stays empty and marked, not taken as 0")
        dlg.save_and_close()
        check(not saved and not table.lbl_entry.isHidden(),
              "cells not taken: the window is not saved, the note says why")
        table.edit_cell(1, mtw.column("heat", mtw.ENERGY), "0")
        table.edit_cell(0, mtw.column("heat", mtw.ENERGY), "2,5")
        check(dlg.imported_values[1] == 0.0 and dlg._profile_heat[0] == monthly_table.mean_w(2.5)
              and not table.entry_problems() and table.lbl_entry.isHidden(),
              "an explicit 0 is 0, '2,5' is 2.5 MWh")
        table.edit_cell(mtw.YEAR_ROW, mtw.column("cool", mtw.ENERGY), "1e")
        check(table.entry_problems() == [("cool", mtw.YEAR_ROW, mtw.ENERGY, "invalid")],
              "Year row: text that is no number is marked")
        dlg.import_from_template()
        check(not table.entry_problems(), "new load data clears the marks")
        dlg.save_and_close()
        check(len(saved) == 1, "then the window saves")
        dlg.deleteLater()


def check_p1_distribution():
    """V-01a (the template's monthly distribution) and V-01b ("MWh | %")."""
    folder = tempfile.mkdtemp(prefix="demand_key_templates_")
    library = os.path.join(folder, "library.sqlite")
    real = (demand_import_dialog.save_template, demand_import_dialog.load_templates)
    demand_import_dialog.save_template = (
        lambda name, heat, cool: load_templates_db.save_template(name, heat, cool, library))
    demand_import_dialog.load_templates = lambda: load_templates_db.load_templates(library)
    host = _window(None, 10)
    try:
        with _Patched() as box:
            plain = TemplateDialog(host, kind="building")
            plain.inp_heat.setText("2000")
            plain.inp_cool.setText("1000")
            shown = plain.distribution()
            check(abs(sum(shown["heat"]) - 100) < 1e-9 and abs(shown["heat"][0] - 21.0) < 1e-12
                  and plain.tbl_dist.item(0, 1).text() == "21.0"
                  and plain.tbl_dist.item(12, 1).text() == "100.0",
                  "the grid shows the curve in % (January 21.0, sum 100.0)")
            plain._accept()
            ref = demand_import.template_result("Residential building", "2000", "1000", "building")
            record = plain.result.record
            check(plain.result.keys["profile_values"] == ref.keys["profile_values"]
                  and "distribution" not in record and "edited" not in record,
                  "an untouched grid gives exactly the curve's profile, no distribution kept")
            edited = TemplateDialog(host, kind="building")
            edited.inp_heat.setText("2000")
            edited.inp_cool.setText("1000")
            edited.set_share("heat", 1, "30")
            check(edited.edited and edited.lbl_dist_source.text()
                  == "Own distribution (from: Residential building)"
                  and edited.tbl_dist.item(12, 1).background().color().name().upper() == "#FFCDD2",
                  "edited: 'Own distribution (from: …)', the sum 109.0 red")
            n_messages = len(box.messages)
            edited._accept()
            check(edited.result is None and box.messages[n_messages:]
                  == ["The heating shares add up to 109.0 %: they must add up to 100 %."],
                  f"Apply refused with the sum message {box.messages[n_messages:]}")
            edited.scale_to_100()
            edited._accept()
            jan = edited.result.keys["profile_values"][0]
            want = 30 / 109 * 2000 * 1e6 / 730
            record = edited.result.record
            check(abs(jan / want - 1) < 1e-12 and record.get("edited") is True
                  and abs(record["distribution"]["heat"][0] - 30 / 109 * 100) < 1e-9,
                  f"Scale to 100 %, Apply: January = 30/109 x 2000 MWh ({jan:.2f} W), record "
                  "with the distribution")
            # the record is display only: no run input
            s1 = _s1()
            a, b = copy.deepcopy(s1), copy.deepcopy(s1)
            keys = {k: v for k, v in edited.result.keys.items() if v is not None}
            a["arrays"]["1"]["demand"] = dict(keys)
            b["arrays"]["1"]["demand"] = dict(keys, **{"import": {
                k: v for k, v in record.items() if k not in ("distribution", "edited")}})
            check(run_cache.inputs_key(a) == run_cache.inputs_key(b),
                  "run_cache.inputs_key does not depend on the record's distribution")
            bad = TemplateDialog(host, kind="building")
            bad.inp_heat.setText("2000")
            bad.set_share("cool", 7, "x")
            check(bad.distribution_problem().startswith("A share is not a number")
                  and bad.tbl_dist.item(6, 2).text() == "x",
                  "a share that is no number stays red and blocks Apply")
            # another curve after an edit asks first
            box.answer = QMessageBox.StandardButton.No
            edited.cmb_curve.setCurrentIndex(1)
            check(edited.cmb_curve.currentIndex() == 0 and edited.edited and box.questions,
                  "another curve after an edit: asked, No keeps the distribution")
            box.answer = QMessageBox.StandardButton.Yes
            edited.cmb_curve.setCurrentIndex(1)
            check(edited.cmb_curve.currentIndex() == 1 and not edited.edited,
                  "Yes: the grid is the new curve")
            # save as load template
            edited.set_share("heat", 1, "40")
            edited.scale_to_100()
            check(edited.save_curve("Own curve P1") and not edited.edited
                  and edited.cmb_curve.currentData() == "Own curve P1"
                  and any(t["name"] == "Own curve P1"
                          for t in load_templates_db.load_templates(library)),
                  "Save as load template: stored in the library and chosen")
            n_messages = len(box.messages)
            check(not edited.save_curve("Residential building") and box.messages[n_messages:],
                  "a supplied template's name is refused")
            for d in (plain, edited, bad):
                d.deleteLater()
            # V-01b: "MWh | %" at the monthly table
            box.texts = ["2000", "1000", "", "", "6"]
            host.import_from_template()
            state = host.collect_state()
            table = host.month_table
            table.btn_pct.click()
            cell = _cell(host, 0, "heat", mtw.ENERGY)
            year = _cell(host, mtw.YEAR_ROW, "heat", mtw.ENERGY)
            check(table.relative() and cell.text() == "21.0 %"
                  and not (cell.flags() & mtw.Qt.ItemFlag.ItemIsEditable)
                  and year.text() == "2000" and bool(year.flags() & mtw.Qt.ItemFlag.ItemIsEditable),
                  "MWh | %: shares read-only, the Year row keeps the annual MWh (editable)")
            host.inp_cop.setText("4.4")  # the window refreshes the table: the view stays
            check(table.relative() and host.collect_state() == {**state, "cop": "4.4"},
                  "the % view stays on a refresh and is not saved")
            table.btn_mwh.click()
            check(not table.relative() and _cell(host, 0, "heat", mtw.ENERGY).text() == "420",
                  "MWh again")
    finally:
        demand_import_dialog.save_template, demand_import_dialog.load_templates = real
        host.deleteLater()
        shutil.rmtree(folder, ignore_errors=True)


_TR_NAMES = {"tr", "translate", "bind", "QT_TRANSLATE_NOOP", "create_import_button"}


def check_one_line():
    files = ("gui/dialogs/demand_dialog.py", "gui/dialogs/demand_import_dialog.py",
             "gui/widgets/profile_table_widget.py", "gui/widgets/monthly_table_widget.py")
    bad = []
    for name in files:
        tree = ast.parse(open(os.path.join(ROOT, name), encoding="utf-8").read())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if called in _TR_NAMES and node.lineno != node.end_lineno:
                bad.append(f"{name}:{node.lineno}")
    check(not bad, f"translate / tr / bind calls on one line {bad}")


def main():
    start = time.perf_counter()
    print("1. project keys")
    check_projects()
    print("2. monthly table")
    check_round_trip()
    check_codes()
    print("3. S5-like case")
    s1, demand = check_s5()
    check_template_and_hourly(s1, demand)
    print("4. BHE window keys")
    check_bhe_projects()
    check_bhe_flow_keys()
    print("5. T2 demand window")
    folder = tempfile.mkdtemp(prefix="demand_key_check_")
    try:
        check_view()
        check_render()
        check_import(folder)
        check_export(folder)
        check_c22_and_conversion()
        check_one_line()
        print("6. batch P1 demand window")
        check_p1_pe11()
        check_p1_cooling()
        check_p1_peak_dhw()
        check_p1_zero_and_cells()
        check_p1_distribution()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    for note in NOTED:
        print("note  " + note)
    print(f"{len(FAILED)} failed, {time.perf_counter() - start:.1f} s")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
