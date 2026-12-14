# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of batch P1 unit U14: the new inputs and results in the Summary and in the
report (Bericht / Kurzbericht, German and English).

    python -B test/checks/summary_report_check.py [--part summary,report,results,...]

Parts (all by default; ``--part`` takes a comma-separated list):

- ``summary``: a project built from S1 with the limits at the BHE inlet and stored base-load
  limits of batch P1 (``array_states["fluid_limits"]``; ignored since batch P3), the groundwater direction stored as 90 (math, = azimuth
  0), no layer marked as water-bearing, k_f and i, a stored gradient of batch P1 (ignored
  since batch P3: the heat flux row, no gradient row), a
  building demand with "No cooling", a renamed system (``project["system_names"]``) and an
  active system without Simulation / Optimization: every expected row of the Summary
  (``gui.core.project_summary``); no layer marked blocks (batch P2: "No layer is marked as
  aquifer", an issue), [F, T, T] gives the row "Effective velocity v_eff" "7.5e-08 m/s
  (aquifer 90 of 120 m)", an azimuth of 225° (SW), an
  unreadable stored base-load limit (ignored, no row), the heating peaks with hot water.
- ``window``: the Summary window and its export are called "Summary" and name the system
  by its own name (V-18 / V-19).
- ``report``: the same project's report facts and documents without a run, German and
  English: the flow direction as an azimuth, the column "grundwasserführend (markiert)"
  and the blocked sentence (batch P2: no layer marked), k_f / i rows, the heat-flux row (no gradient row or sentence), "keine
  Kühlung" without the planning sentence, the limits point (no base-load rows) in the
  criteria table, the permitted fluid temperature at the inlet, the system's own name,
  "Zeit [a]", the summary's name in a note; the labels equal ``fluid_reference.label``.
- ``results``: a synthetic simulation result (limits at the inlet, a violated
  ``metadata["base_load"]`` of batch P1, ``metadata["free_cooling"]``) as U12 stores them:
  the criteria rows name the inlet, the base load is ignored (no row, no sentence), the
  free-cooling sentence replaces the planning sentence, the violations name their point (and
  "invalid"; a base-load entry is left out), the
  charts' "[a]" axis and the months of the last year (``plots.month_axis``); the monthly peak
  table without the cooling peaks of "No cooling" and with P - D as the base of a peak that
  includes the hot water; the heating-peak sentences (V-05a).
- ``unchanged``: S1 as stored (no new key) gives the summary rows and report texts of the
  code before U14 (literal strings from a run of the unchanged code).

It never contacts the internet and works in a temporary folder.  Exit code 1 on a failed
check.
"""

from __future__ import annotations

import argparse
import copy
import os
import re
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="optigeos_summary_report_check_")
os.environ["OPTIGEOS_DATA_DIR"] = os.path.join(TMP, "data")
os.environ["OPTIGEOS_LOG_DIR"] = os.path.join(TMP, "logs")

FAILED = []
PARTS = ("summary", "window", "report", "results", "unchanged")
_STATE = {}

#: the rows and texts of S1 as stored (no key of batch P1) from the code before U14
#: (gui/core/project_summary.py, report_facts.py, report_document.py at the start of U14)
BASELINE_ROWS = {
    "Thermal conductivity (λ)": ("2.61 W/mK", "", ""),
    "Ground load (year 1)": ("Extraction 18.2 MWh/a, injection 193.1 MWh/a", "", ""),
    "Fluid limits (borehole outlet)": ("-3 … 40 °C (optimization constraints)", "", ""),
}
BASELINE_BUILDING_ROWS = {
    "Cooling": ("Free cooling (passive)", "", ""),
    "COP": ("4.5", "", ""),
}
BASELINE_LOADS = {
    "de": "Lastart: Erdlast (gespeichertes Lastprofil), Stundenwerte. Die Daten sind die "
          "Erdreichlast und werden unverändert verwendet.",
    "en": "Load type: ground load (saved load profile), hourly values. The data are the ground "
          "load and are used unchanged.",
}
BASELINE_BUILDING_LOADS = {
    "de": "Lastart: Gebäudelast (gespeichertes Lastprofil), Stundenwerte. Umrechnung in die "
          "Erdreichlast: COP 4,5, freie Kühlung; Kühlung: freie Kühlung (passiv); Warmwasser: "
          "nicht berücksichtigt. Gebäudeseite (Heizen, Kühlen, Warmwasser) und Untergrundseite "
          "(Wärmeentzug, Wärmeeintrag) werden getrennt ausgewiesen; die Erdreichwerte sind "
          "Nettowerte je Zeitschritt. Planungsannahme: freie Kühlung bis 18 °C Fluidtemperatur.",
    "en": "Load type: building load (saved load profile), hourly values. Conversion to the "
          "ground load: COP 4.5, free cooling; cooling: free cooling (passive); domestic hot "
          "water: not considered. The building side (heating, cooling, domestic hot water) and "
          "the ground side (heat extraction, heat injection) are shown separately; the ground "
          "values are net values per time step. Planning assumption: free cooling up to a fluid "
          "temperature of 18 °C.",
}
BASELINE_GEO = {
    "de": [("Ungestörte Untergrundtemperatur T0", "10,5", "°C", "Projektangabe", "–"),
           ("Geothermischer Wärmestrom qGEO", "0,065", "W/m²", "Projektangabe", "–")],
    "en": [("Undisturbed ground temperature T0", "10.5", "°C", "project input", "–"),
           ("Geothermal heat flux qGEO", "0.065", "W/m²", "project input", "–")],
}


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return ok


def _app():
    if "app" not in _STATE:
        import run_checks as rc

        _STATE["app"] = rc._setup()  # pylint: disable=protected-access
    return _STATE["app"]


def _plain(html_text) -> str:
    """The visible text of a report (styles, images and tags taken out, blanks joined)."""
    import html as html_mod

    body = re.sub(r"<style.*?</style>", "", html_text, flags=re.S)
    body = re.sub(r"<head.*?</head>", "", body, flags=re.S)
    body = re.sub(r'src="[^"]*"', "", body)
    return " ".join(html_mod.unescape(re.sub(r"<[^>]+>", " ", body)).split())


def _s1():
    """``(project, states)`` of S1 as stored."""
    _app()
    import run_checks as rc

    project = rc._load_project(  # pylint: disable=protected-access
        os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    return project, rc._plant_states(project, "1")  # pylint: disable=protected-access


def _p1_project():
    """S1 with the keys of batch P1 (see the module text): ``(project, states)``."""
    project, _states = _s1()
    project = copy.deepcopy(project)
    plant = project["arrays"]["1"]
    plant["fluid_limits"] = {"reference": "inlet", "t_min_base": "0", "t_max_base": "18"}
    # the shared subsurface of the project (the site's) and the system's own copy
    for sub in (plant["subsurface"], (project.get("site") or {}).get("subsurface")):
        if isinstance(sub, dict):
            sub.update(adv_direction_deg="90", layer_gw=[False, False, False], adv_kf="1e-4",
                       adv_hydraulic_gradient="0.002", adv_darcy_velocity="2e-07",
                       adv_velocity="3.46e-7", geo_input="gradient", gradient_k100="3.0")
    demand = plant["demand"]
    demand.update(source="building", cop="4.5", eer="5", cooling_mode="none",
                  limit_temperature="18")
    project["system_names"] = {"1": "Haus A"}
    other = project["arrays"]["2"]
    other.setdefault("options", {}).update(aktiv=True, simulation=False, optimierung=False)
    import run_checks as rc

    return project, rc._plant_states(project, "1")  # pylint: disable=protected-access


def _plant(states, **kwargs):
    plant = {"name": "BHE system 1", "states": states, "start": "0", "end": "10",
             "simulation": True, "optimization": False, "index": 1}
    plant.update(kwargs)
    return plant


def _rows(summary):
    """``{label: row}`` of every section (the first row of a label)."""
    out = {}
    for section in summary.sections:
        for row in section.rows:
            out.setdefault(row.label, row)
    return out


def _peak_demand(included=True, source="ground", cooling_mode=None):
    """S5's monthly demand with its peaks and hot water on (15 MWh/a, COP 3.2)."""
    _app()
    import run_checks as rc

    project = rc._load_project(  # pylint: disable=protected-access
        os.path.join(ROOT, "test", "stage_checks", "S5_monthly_peaks.optigeos"))
    demand = copy.deepcopy(project["arrays"]["1"]["demand"])
    demand.update(dhw=True, dhw_total="15", dhw_cop="3.2", source=source)
    if included:
        demand["peak_dhw_included"] = True
    if cooling_mode is not None:
        demand["cooling_mode"] = cooling_mode
    return demand


# ---------------------------------------------------------------------------
# summary
# ---------------------------------------------------------------------------
def check_summary():
    print("\nsummary", flush=True)
    from gui.core import project_summary as ps

    project, states = _p1_project()
    rows = _rows(ps.build_plant_summary(_plant(states)))
    ground = rows.get("Groundwater")
    check(ground is not None
          and ground.value == "Yes, 3.46e-7 m/s (from k_f = 1e-4 m/s, i = 0.002)",
          f"groundwater row from k_f and i ({ground.value if ground else None!r})")
    found = [(section, row) for section in ps.build_plant_summary(_plant(states)).sections
             for row in section.rows if row.label == "Groundwater"]
    check(ground is not None and "No layer is marked as aquifer. Groundwater acts only in the "
          "aquifer layers" in ground.issue and found
          and ps.blocks_calculation(found[0][0], found[0][1])
          and "Effective velocity v_eff" not in rows,
          f"batch P2: no layer marked blocks ({ground.issue if ground else None!r})")
    direction = rows.get("Flow direction")
    check(direction is not None and direction.value == "0° (N)",
          f"flow direction stored 90 (math) shows 0° (N) ({direction.value if direction else None!r})")
    heat = rows.get("Geothermal heat flux")
    check(heat is not None and "Geothermal gradient" not in rows,
          f"a stored gradient is ignored (batch P3): the heat flux row, no gradient row "
          f"({heat.value if heat else None!r})")
    limits = rows.get("Fluid limits")
    point = rows.get("Limits apply to")
    check(limits is not None and "Fluid limits (borehole outlet)" not in rows
          and point is not None and point.value == "BHE inlet (heat pump outlet)",
          f"limits at the inlet: 'Limits apply to' {point.value if point else None!r}")
    check("Base-load limits (monthly mean)" not in rows,
          "stored base-load limits of batch P1 are ignored (batch P3): no row")
    cooling = rows.get("Cooling")
    check(cooling is not None and cooling.value == "No cooling"
          and "EER" not in rows and "Free-cooling share" not in rows,
          f"'No cooling': no EER / share rows ({cooling.value if cooling else None!r})")
    other = ps.build_plant_summary(_plant(rc_states(project, "2"), name="BHE system 2",
                                          simulation=False, optimization=False, index=2))
    check(other.mode == "Simulation",
          f"decision 8: an active system without a choice is simulated ({other.mode!r})")

    # some layers marked: v_eff = v · 90/120 (batch P2); an azimuth of 225° (SW)
    marked = copy.deepcopy(states)
    marked["subsurface"].update(layer_gw=[False, True, True], adv_direction_deg="225",
                                adv_velocity="1e-7")
    rows2 = _rows(ps.build_plant_summary(_plant(marked)))
    veff = rows2.get("Effective velocity v_eff")
    check(veff is not None and veff.value == "7.5e-08 m/s (aquifer 90 of 120 m)"
          and not rows2["Groundwater"].issue and "water-bearing" not in rows2["Groundwater"].warning,
          f"batch P2: [F, T, T] down to 120 m ({veff.value if veff else None!r}, "
          f"{rows2['Groundwater'].warning!r})")
    check(rows2["Flow direction"].value == "225° (SW)",
          f"stored 225 (math) is azimuth 225° (SW) ({rows2['Flow direction'].value!r})")
    off = copy.deepcopy(states)
    off["subsurface"]["gw_enabled"] = False
    rows3 = _rows(ps.build_plant_summary(_plant(off)))
    check(rows3["Groundwater"].value == "No" and not rows3["Groundwater"].warning
          and "Flow direction" not in rows3, "groundwater off: no note, no direction row")

    # an unreadable base-load limit of batch P1 (hand-edited): ignored, nothing blocks
    broken = copy.deepcopy(states)
    broken["fluid_limits"] = {"reference": "inlet", "t_min_base": "abc"}
    summary = ps.build_plant_summary(_plant(broken))
    found = [row for section in summary.sections for row in section.rows
             if "not a number" in (row.issue or "") or "Base-load" in row.label]
    check(not found, f"an unreadable stored base-load limit is ignored ({found[:1]!r})")

    # an optimized plant: the rows in section 6
    opt = copy.deepcopy(states)
    opt.setdefault("options", {})["optimierung"] = True
    summary = ps.build_plant_summary(_plant(opt, simulation=False, optimization=True))
    six = {row.label: row for row in summary.sections[5].rows}
    check(six.get("Limits apply to") is not None and six.get("Base-load limits (monthly mean)")
          is None, "optimization: 'Limits apply to' in section 6, no base-load row")

    # the heating peaks with hot water (V-05b)
    for included, want in ((True, True), (False, False)):
        demand = _peak_demand(included)
        rows4 = _rows(ps.build_plant_summary(_plant(dict(states, demand=demand))))
        row = rows4.get("Heating peaks")
        check((row is not None and row.value == "Include hot water (heat pump capacity)") == want,
              f"peak_dhw_included {included}: 'Heating peaks' row {'shown' if want else 'absent'}")


def rc_states(project, index):
    import run_checks as rc

    return rc._plant_states(project, index)  # pylint: disable=protected-access


# ---------------------------------------------------------------------------
# window
# ---------------------------------------------------------------------------
def check_window():
    print("\nwindow", flush=True)
    from gui.core import summary_export
    from gui.dialogs.summary_dialog import ProjectSummaryDialog

    project, states = _p1_project()
    dialog = ProjectSummaryDialog([_plant(states)], project=project)
    try:
        check(dialog._heading.text() == "Summary"  # pylint: disable=protected-access
              and dialog.windowTitle() == "OptiGeoS - Summary",
              f"V-19: the window is the 'Summary' ({dialog.windowTitle()!r})")
        names = [plant.name for plant in dialog._plants]  # pylint: disable=protected-access
        check(names == ["Haus A"], f"V-18: the system's own name ({names})")
        html = summary_export.build_html(dialog._plants, project)  # pylint: disable=protected-access
        check("<h1>Summary</h1>" in html and "<h2>Haus A</h2>" in html
              and "Project overview" not in html,
              "V-19: the export's title 'Summary', the system's own name")
        check(summary_export.default_file_name(project).endswith("_summary.pdf"),
              f"export file name {summary_export.default_file_name(project)!r}")
    finally:
        dialog.close()
        dialog.deleteLater()


# ---------------------------------------------------------------------------
# report (no run)
# ---------------------------------------------------------------------------
def check_report():
    print("\nreport (no run)", flush=True)
    from backend import i18n as backend_i18n
    from backend.models import fluid_reference
    from gui.core import report_builder, report_document, report_facts, report_lang

    project, states = _p1_project()
    for ref in fluid_reference.REFERENCES:
        for kind in ("min", "max", "plain"):
            with report_lang.use("en"):
                mine = report_lang.fluid_label(ref, kind)
            theirs = backend_i18n.in_english(fluid_reference.label(ref, kind))
            check(mine == theirs, f"report label {ref}/{kind} = fluid_reference.label ({mine!r})")
    with report_lang.use("en"):
        check(report_lang.fluid_point("inlet") == backend_i18n.in_english(
            fluid_reference.point("inlet")), "report point = fluid_reference.point")
    texts = {}
    for lang in ("de", "en"):
        facts = report_facts.collect(project, states, {}, years=10, lang=lang)
        with report_lang.use(lang):
            geo = report_document._geo_rows(facts)  # pylint: disable=protected-access
            loads = report_document._loads_text(facts)  # pylint: disable=protected-access
            criteria = report_document._criteria_def_rows(facts)  # pylint: disable=protected-access
        texts[lang] = (facts, geo, loads, criteria)
        html = report_document.build_html(project, states, {}, document="bericht",
                                          array_index=1, array_name="x", years=10,
                                          language=lang)
        texts[lang] += (_plain(html),)
        kurz = report_document.build_html(project, states, {}, document="kurzbericht",
                                          array_index=1, array_name="x", years=10,
                                          language=lang)
        texts[lang] += (_plain(kurz),)
    facts, geo, loads, criteria, bericht, kurz = texts["de"]
    labels = {row[0]: row for row in geo}
    direction = labels.get("Grundwasser: Fließrichtung (Azimut, 0° = Nord, im Uhrzeigersinn)")
    check(direction is not None and direction[1] == "0° (N)",
          f"report: the flow direction as an azimuth ({direction})")
    kf = labels.get("Grundwasser: k_f (Eingabe)")
    grad = labels.get("Grundwasser: hydraulischer Gradient i (Eingabe)")
    check(kf is not None and kf[1] == "10⁻⁴" and kf[2] == "m/s" and grad is not None
          and grad[1] == "0,002", f"report: k_f / i rows ({kf}, {grad})")
    heat = labels.get("Geothermischer Wärmestrom qGEO")
    check(heat is not None and heat[2] == "W/m²"
          and "Geothermischer Gradient (Eingabe)" not in labels,
          f"report: a stored gradient is ignored (batch P3): heat-flux row, no gradient row ({heat})")
    check("grundwasserführend (markiert)" in bericht
          and "Keine Schicht ist als Grundwasserleiter markiert: So wird nicht gerechnet "
          "(mindestens eine Schicht markieren oder Grundwasser abwählen)." in bericht
          and "über die gesamte Sondenlänge" not in bericht
          and facts["ground"]["gw_scope"] == "blocked",
          "report: the column 'grundwasserführend (markiert)' and the blocked sentence (batch P2)")
    check("in Richtung 0° (N, Azimut)" in bericht
          and "eingegeben als k_f = 10⁻⁴ m/s und i = 0,002" in bericht,
          "report: the groundwater sentence with the azimuth and k_f / i")
    check("eingegebenen Gradienten" not in bericht and "K/100 m" not in bericht,
          "report: no gradient sentence (batch P3)")
    check("Kühlung: keine Kühlung" in loads and "Planungsannahme" not in loads
          and facts["loads"]["free_cooling_limit"] is None,
          f"report: 'keine Kühlung' without the planning sentence ({loads!r})")
    rows = {row[0]: row for row in criteria}
    check(rows.get("Min. Fluidtemperatur T_min", ("",) * 4)[2]
          == "Sondeneingang (Wärmepumpenausgang)",
          f"report: the limits point in the criteria table ({rows.get('Min. Fluidtemperatur T_min')})")
    check(not any(label.startswith("Grundlast") for label in rows),
          f"report: stored base-load limits are ignored (batch P3): no row ({list(rows)})")
    check("Zulässige Fluidtemperatur am Sondeneingang (Wärmepumpenausgang) -3 … 40 °C"
          in bericht, "report: the permitted fluid temperature names the inlet")
    check("Haus A" in bericht and "Haus A" in kurz and "EWS-Anlage 1" not in bericht,
          "report: the system's own name (no 'EWS-Anlage 1')")
    with report_lang.use("de"):
        check(report_builder._fluid_texts()["time"] == "Zeit [a]",  # pylint: disable=protected-access
              "report: 'Zeit [a]'")

    facts, geo, loads, criteria, bericht, kurz = texts["en"]
    labels = {row[0]: row for row in geo}
    direction = labels.get("Groundwater: flow direction (azimuth, 0° = north, clockwise)")
    check(direction is not None and direction[1] == "0° (N)",
          f"English: the flow direction as an azimuth ({direction})")
    check(labels.get("Groundwater: k_f (entered)") is not None
          and labels.get("Groundwater: hydraulic gradient i (entered)") is not None
          and labels.get("Geothermal gradient (entered)") is None,
          "English: k_f and i rows, no gradient row")
    check("water-bearing (marked)" in bericht
          and "No layer is marked as aquifer: the calculation is blocked (mark at least one "
          "layer or untick Groundwater)." in bericht,
          "English: the column and the blocked sentence (batch P2)")
    check("cooling: no cooling" in loads and "Planning assumption" not in loads,
          f"English: 'no cooling' without the planning sentence ({loads!r})")
    rows = {row[0]: row for row in criteria}
    check(rows.get("Min. fluid temperature T_min", ("",) * 4)[2] == "BHE inlet (heat pump outlet)"
          and rows.get("Base load: min. monthly mean") is None,
          "English: the limits point in the criteria table, no base-load row")
    check("Permitted fluid temperature at the BHE inlet (heat pump outlet)" in bericht
          and "Haus A" in bericht and "BHE system 1" not in bericht,
          "English: the permitted temperature and the own name (no 'BHE system 1')")


# ---------------------------------------------------------------------------
# results (a synthetic result as U12 stores it)
# ---------------------------------------------------------------------------
def _synthetic_run(project, states, reference="inlet"):
    import numpy as np

    from backend.models import SimulationResult
    from gui.core import run_cache

    t = np.arange(1, 121, dtype=float) / 12.0
    outlet = 12.0 + 6.0 * np.sin(2.0 * np.pi * (t - 0.25))
    inlet = outlet - 2.0
    checked = inlet if reference == "inlet" else outlet
    meta = {
        "limits": {"t_min": 0.0, "t_max": 30.0, "dt_max": None},
        "final_readings": {"t_out_min": float(checked.min()), "t_out_max": float(checked.max())},
        # a base-load entry and violation as batch P1 stored them (ignored since batch P3) and
        # the free-cooling entry as simulation_service.free_cooling_entry stores it
        "violations": [{"system": None, "index": None, "kind": "base_load", "bound": "min",
                        "value": 4.1, "limit": 5.0, "month": 2, "year": 3,
                        "reference": reference}],
        "base_load": {"reference": reference, "t_min": 5.0, "t_max": 18.0, "min": 4.1,
                      "max": 16.2, "month_min": 2, "year_min": 3, "month_max": 8, "year_max": 10,
                      "violated": True, "months": "calendar"},
        # share_covered: a fraction 0 ... 1 (simulation_service.free_cooling_entry)
        "free_cooling": {"limit_c": 16.0, "share_covered": 0.1597, "hours_above": 420.0,
                         "max_outlet_in_cooling": 19.3, "mode": "passive",
                         "share_entered": None},
    }
    if reference != "outlet":
        meta["limits"]["fluid_reference"] = reference
    sim = SimulationResult(time_years=t, inlet_temperature=inlet, outlet_temperature=outlet,
                           positions=np.zeros((25, 2)), length=120.0, years=10,
                           n_boreholes=25, metadata=meta, step_hours=730.0,
                           fluid_reference=reference)
    run = run_cache.new_run("simulation", inputs=run_cache.copy_inputs(project))
    run.update(sim=sim, array_index=1, array_name="EWS-Anlage 1", array_states=states)
    return run


def check_results():
    print("\nresults (synthetic result: inlet, a stored base load, free cooling)", flush=True)
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    from backend.models.peaks import base_load_w
    from gui.core import demand_model, monthly_table, report_builder, report_document
    from gui.core import report_facts, report_lang

    project, states = _p1_project()
    # a building load with passive cooling and a free-cooling temperature: the run's estimate
    states = copy.deepcopy(states)
    states["demand"]["cooling_mode"] = "passive"
    run = _synthetic_run(project, states)
    sim = run["sim"]
    for lang in ("de", "en"):
        facts = report_facts.collect(project, states, run, years=10, lang=lang)
        names = [row["name"] for row in facts["result"]["criteria"]]
        base = [row for row in facts["result"]["criteria"]
                if row["kind"] in ("base_min", "base_max")]
        with report_lang.use(lang):
            want = report_lang.fluid_label("inlet", "min")
            loads = report_document._loads_text(facts)  # pylint: disable=protected-access
            evaluation = report_document._evaluation_rows(facts)  # pylint: disable=protected-access
        check(facts["reference"] == "inlet" and want in names,
              f"{lang}: the criteria name the inlet ({names[:2]})")
        check(abs(facts["result"]["t_min"] - float(sim.inlet_temperature.min())) < 1e-9,
              f"{lang}: the result's min. is the inlet's ({facts['result']['t_min']:.3f})")
        check(not base and facts["result"]["overall"] is True
              and "base_load" not in facts and "base_limits" not in facts,
              f"{lang}: a stored base-load entry is ignored ({base[:1]})")
        check(not [row for row in evaluation if row[0].startswith(("Grundlast", "Base load"))],
              f"{lang}: no base-load row in the evaluation table")
        if lang == "de":
            check("Die passive Kühlung deckt etwa 16 % der Kühlenergie (Fluid aus den Sonden bei "
                  "höchstens 16 °C; Abschätzung)." in loads and "Planungsannahme" not in loads,
                  f"de: the free-cooling sentence replaces the planning one ({loads[-160:]!r})")
        else:
            check("Passive cooling covers about 16 % of the cooling energy (fluid from the "
                  "boreholes at or below 16 °C; estimate)." in loads
                  and "Planning assumption" not in loads,
                  f"en: the free-cooling sentence ({loads[-160:]!r})")
    html = report_document.build_html(project, states, run, document="bericht", array_index=1,
                                      array_name="x", years=10, language="de", current=run)
    text = _plain(html)
    check("Die Fluidtemperatur am Sondeneingang bewegt sich zwischen" in text
          and "Min. Fluidtemperatur am Sondeneingang (Wärmepumpenausgang)" in text,
          "Bericht with the result: the inlet's sentence and rows")
    check("Grundlast: min. Monatsmittel" not in text and "Grundlastgrenze" not in text,
          "Bericht: no base-load row or sentence (batch P3)")
    kurz = _plain(report_document.build_html(project, states, run, document="kurzbericht",
                                             array_index=1, array_name="x", years=10,
                                             language="en", current=run))
    check("Base load: min. monthly mean" not in kurz,
          "Kurzbericht (English): no base-load row in the proof")
    # the optional annex "Detailed result table" (ka_results) names the inlet (review U14)
    from gui.core import report_outline

    parts = report_outline.default_parts("kurzbericht") + ["ka_results"]
    kurz = _plain(report_document.build_html(project, states, run, document="kurzbericht",
                                             parts=parts, array_index=1, array_name="x",
                                             years=10, language="de", current=run))
    check("Fluidtemperatur am Sondeneingang (Wärmepumpenausgang) je Betriebsjahr" in kurz,
          "Kurzbericht with the annex ka_results: the per-year table names the inlet")

    # the violations name their point; "invalid" has words; a stored base-load entry of batch
    # P1 is left out (batch P3)
    with report_lang.use("en"):
        en = report_builder._violations_de([  # pylint: disable=protected-access
            {"kind": "T_min", "value": 1.234, "limit": 2, "reference": "inlet"},
            {"kind": "T_max", "value": 31.0, "limit": 30, "reference": "mean"},
            {"kind": "invalid", "key": "t_out_min", "value": None, "limit": None},
            {"kind": "invalid", "key": "soil_dt", "value": None, "limit": None},
            {"kind": "base_load", "bound": "min", "value": 4.1, "limit": 5, "month": 2,
             "year": 3, "reference": "inlet"},
        ])
    de = report_builder._violations_de([  # pylint: disable=protected-access
        {"kind": "T_min", "value": 1.234, "limit": 2, "reference": "inlet"},
        {"kind": "base_load", "bound": "max", "value": 19.5, "limit": 18, "reference": "mean"},
    ])
    check(en == "fluid temperature at the BHE inlet 1.23 °C < T_min 2 °C; mean fluid temperature "
          "31.00 °C > T_max 30 °C; fluid temperature not valid (NaN): the limits cannot be "
          "checked; ground ΔT at the property boundary not valid (NaN): the soil limit cannot be "
          "checked", f"violations in English: {en!r}")
    check(de == "Fluidtemperatur am Sondeneingang 1,23 °C < T_min 2 °C",
          f"violations in German: {de!r}")

    # V-09: "[a]" and the months of the last year; the limit lines name the inlet
    with report_lang.use("en"):
        fig = report_builder._fig_fluid(sim, {"t_min": 0.0, "t_max": 30.0})  # pylint: disable=protected-access
        ax = fig.axes[0]
        texts = [t.get_text() for t in ax.texts]
        check(ax.get_xlabel() == "Time [a]" and any("(BHE inlet)" in t for t in texts),
              f"chart: 'Time [a]' and the limit lines name the inlet ({ax.get_xlabel()!r}, {texts})")
        plt.close(fig)
        fig = report_builder._fig_fluid_year(sim)  # pylint: disable=protected-access
        ax = fig.axes[0]
        labels = [t.get_text() for t in ax.get_xticklabels()]
        check(ax.get_xlabel() == "Month of the year" and labels[:3] == ["1", "2", "3"],
              f"last year by month (plots.month_axis): {ax.get_xlabel()!r} {labels[:3]}")
        plt.close(fig)

    # the monthly peak table: no cooling peaks with "No cooling"; P - D with the hot water
    demand = _peak_demand(included=True, source="building", cooling_mode="none")
    with report_lang.use("en"):
        table = report_builder._monthly_peak_table(demand)  # pylint: disable=protected-access
    first = re.search(r"<tr><td>January</td>(.*?)</tr>", table)
    cells = re.findall(r"<td>(.*?)</td>", first.group(1)) if first else []
    peaks = monthly_table.read_peaks(demand)
    heat, _cool = monthly_table.year_means(demand, 0)
    d_jan = float(np.asarray(demand_model.peak_dhw_source_w(demand, 12))[0])
    jan = peaks["heat"][1]
    with report_lang.use("en"):
        want = report_lang.num(
            base_load_w(float(heat[0]), float(jan.power_w) - d_jan, jan.hours) / 1e3, 2)
    check(len(cells) == 10 and cells[4] == want and cells[6] == "–" and d_jan > 0.0,
          f"peak table: base with P - D ({cells[4] if cells else None} = {want}), no cooling peak "
          f"with 'No cooling' ({cells[6] if len(cells) > 6 else None})")
    loads = {"kind": demand_model.KIND_BUILDING, "heat_peak_dhw": "included"}
    added = dict(loads, heat_peak_dhw="added")
    with report_lang.use("de"):
        check(report_document._heat_peak_text(loads)  # pylint: disable=protected-access
              == "Heizspitzen: Wärmepumpenleistung inkl. Warmwasser."
              and report_document._heat_peak_text(added)  # pylint: disable=protected-access
              == "Heizspitzen: Gebäudeheizlast, Warmwasser addiert.",
              "V-05a: the heating-peak sentences")
    from gui.core.report_facts import _heat_peak_dhw  # pylint: disable=protected-access

    check(_heat_peak_dhw(_peak_demand(True)) == "included"
          and _heat_peak_dhw(_peak_demand(False)) == "added"
          and _heat_peak_dhw(dict(_peak_demand(False), dhw=False)) is None,
          "V-05a: what a heating peak means (included / added / none)")


# ---------------------------------------------------------------------------
# unchanged (S1 as stored)
# ---------------------------------------------------------------------------
def check_unchanged():
    print("\nunchanged (S1 as stored, the code before U14)", flush=True)
    from gui.core import project_summary as ps
    from gui.core import report_document, report_facts, report_lang

    project, states = _s1()
    rows = _rows(ps.build_plant_summary(_plant(states)))
    for label, want in BASELINE_ROWS.items():
        row = rows.get(label)
        got = None if row is None else (row.value, row.issue, row.warning)
        check(got == want, f"summary row {label!r} as before ({got})")
    building = copy.deepcopy(states)
    building["demand"].update(source="building", cop="4.5", eer="5", cooling_mode="passive",
                              limit_temperature="18")
    rows = _rows(ps.build_plant_summary(_plant(building)))
    for label, want in BASELINE_BUILDING_ROWS.items():
        row = rows.get(label)
        got = None if row is None else (row.value, row.issue, row.warning)
        check(got == want, f"summary row {label!r} (building load) as before ({got})")
    for lang in ("de", "en"):
        facts = report_facts.collect(project, states, {}, years=10, lang=lang)
        with report_lang.use(lang):
            loads = report_document._loads_text(facts)  # pylint: disable=protected-access
            geo = report_document._geo_rows(facts)[:2]  # pylint: disable=protected-access
        check(loads == BASELINE_LOADS[lang], f"{lang}: the loads text as before")
        check(geo == BASELINE_GEO[lang], f"{lang}: T0 and qGEO rows as before")
        facts = report_facts.collect(project, building, {}, years=10, lang=lang)
        with report_lang.use(lang):
            loads = report_document._loads_text(facts)  # pylint: disable=protected-access
        check(loads == BASELINE_BUILDING_LOADS[lang],
              f"{lang}: the loads text of a building load as before (the planning sentence)")
        check(facts["reference"] == "outlet" and "base_load" not in facts
              and facts["loads"]["free_cooling"] is None,
              f"{lang}: no reference, base load or free cooling without the keys")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", default=",".join(PARTS))
    args = parser.parse_args(argv)
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    t0 = time.perf_counter()
    for part in parts:
        if part not in PARTS:
            print(f"unknown part {part!r} (known: {', '.join(PARTS)})")
            return 2
    _app()
    for part in parts:
        try:
            globals()[f"check_{part}"]()
        except Exception as exc:  # pylint: disable=broad-exception-caught  # report and go on
            import traceback

            traceback.print_exc()
            check(False, f"{part}: raised {type(exc).__name__}: {exc}")
    print(f"\n{'all checks passed' if not FAILED else f'{len(FAILED)} failed'} "
          f"({time.perf_counter() - t0:.1f} s)", flush=True)
    for what in FAILED:
        print(f"  FAIL {what}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    CODE = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(CODE)  # pylint: disable=protected-access  # Qt / WebEngine threads: exit at once
