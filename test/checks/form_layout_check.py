# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the responsive forms and their (i) notes (batch T2) and of the guarded
forms, the Darcy helper and the small-screen fixes of the forms (batch T3; about 1-2 min).

    python -B test/checks/form_layout_check.py [--png DIR] [--part NAME[,NAME...]]

Parts (all by default): widget (1), forms (2, 3, 7), literals (4), subsurface (5),
roundtrip (6), guard (8), screens (9), heatpump (10), darcy (11), gwlink (12).

The BHE window, the Simulation parameters and the Optimization parameters put their cards
in 1, 2 or 3 columns by the width they get (``gui/widgets/responsive_columns.py``), and the
permanent grey hints the owner listed are (i) notes now (also in the Subsurface window).

1. ``columns_for_width`` on a table of widths, ``default_plan``, ``set_plans`` refusing a
   plan that misses or doubles a key, and a bare ``ResponsiveColumns`` resized 1000 -> 700
   -> 500 -> 1000 px (3 / 2 / 1 / 3 columns, one column's width as its minimum width).
2. English, each form shown and resized: the BHE window has 2 columns at 1000 px (type and
   geometry with the grout, fluid with the flow) and 3 at 1800 px (grout and fluid in the
   middle, the flow on the right), 1 at 800 px; both parameter forms have 2 columns at
   1000 px (1 before batch T3 wrapped their check boxes), 3 at 1800 px and 1 at 800 px;
   back at 1000 px the counts return; the scroll content is never
   wider than its viewport.  The library drop-downs keep at least 221 px in 2 and 3 columns
   (at most the width of their longest entry) and fill
   the row in one; the fluid card has no inner frame; pipe's definition drop-down stays in
   the geometry card and still redraws the cross section (C11).
3. The moved hints: no visible grey hint starts with a moved text, the (i) notes hold the
   moved content, the caption is "Max. depth".
4. No string literal of the four form modules and the shared widgets (docstrings left out)
   says "plant" or "start layout"; every new or changed translatable text is a one-line
   call in its context.
5. Subsurface: the (i) of the effective values names the simulation and optimization depths,
   the T-Log heading has the (i) of the dashed line; both follow a change to German.
   Batch P1 (PE-17): the side card headings "Groundwater" and "Geothermal gradient"; a grab
   of the side card shows the "Include groundwater flow" box with its rim in the brand colour
   #3E6313 and white left of it and before its text (ticked and unticked); the "Off" line.
6. Every system of ``test/Beispielprojekt.optigeos`` and ``test/stage_checks/
   S2_systemdesign.optigeos``: the BHE window opened with the saved state and written back
   keeps ``run_cache.inputs_key``; the three forms saved a second time keep every state and
   the key (the first save of these older projects writes the forms' full key sets, as
   every version since batch 11 does).
7. Every ``with_info`` row is named ``infoRow`` (transparent, no grey strip).

Batch T3:

8. Guarded forms, in a ``ProjectWindow`` (patched ``ComputeBridge``, no project file) of
   ``S2_systemdesign`` (system 1: BHE, System configuration, demand, subsurface,
   optimization parameters, photos, heat pump) and ``Beispielprojekt`` (system 2: the
   same with the simulation parameters instead), each form opened from its system page:
   not dirty one second after opening, Back without an edit closes without a question
   (a form never saved marks its card, the rule of before); one edit makes it dirty (the
   System configuration: the BHE distance only); with ``leave_guard.ask_unsaved``
   patched, Cancel keeps the page for Back, Esc and ``close()``; Discard closes it with
   the saved state unchanged and the card not marked; Save closes it with the state
   saved and the card not marked.  The System configuration gets the Darcy velocity with
   the groundwater, its map uses the persistent map profile, the bundled Geoman and the
   bundled Leaflet; the BHE window's flow text is ``wrap_check.CheckText``.
9. Small screens: both parameter forms in German at 100 % are at most 480 px wide at
   their narrowest (480 px form, the Project details button below the title) and at most
   600 px at 130 % (a subprocess, ``--minwidth 130 de``); the wrapped check boxes and the
   soil-limit caption; the BHE window's spread labels are one line (1000 and 1800 px; at
   130 % German too); the System configuration in a 1366 x 698 window (100 %, English)
   does not scroll, and its left column does not scroll at 1920 x 1010.  Batch P1 (U15):
   the side card of the Subsurface window (S1, groundwater ticked with v, k_f, i and Darcy
   q) fits its width in
   German at 100 % and at 130 % (the subprocess): no row needs more than the card's content
   width and no visible widget reaches beyond its right edge (the new German texts through
   the proposals of hand-back U15 until the translation file has them).
10. Heat pump: the library button is hidden and the list has its own right corners.
11. Darcy helper (S1, a stand-in system page): no key at first; typing q = 5.79e-8 fills
    v = 9.997e-08 (four digits, ρc of the ground of the effective values, 2.421 MJ/(m³·K))
    and the line shows 1.73; typing v
    clears q and the key; a loaded v that does not follow q shows 2.59 and "type q
    again"; q "abc" is invalid and blocks Save while Groundwater is ticked.
12. ``ConfigDialog.groundwater_changes`` clears a stored Darcy velocity when the panel
    changed v, and only then.

``--png DIR`` saves the three forms at 1000 and 1800 px there.  Exit code 1 on a failure.
Scripts never meet a question box here: the questions are patched (rule of batch T3).
"""

from __future__ import annotations

import argparse
import ast
import copy
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

# the check prints Greek letters and °: UTF-8 also when its output goes to a file on a
# cp1252 console (hand-back U14; else part 11 raises UnicodeEncodeError)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# the System configuration's map page needs software rendering offscreen
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
# the offscreen platform finds no fonts on Windows by itself (every text would be drawn as
# boxes and measure far too wide): the widths of the columns depend on real fonts
_FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
if sys.platform == "win32" and os.path.isdir(_FONTS):
    os.environ.setdefault("QT_QPA_FONTDIR", _FONTS)
# never the user's own library, settings or logs: a temporary data folder unless one is given
for _env in ("OPTIGEOS_DATA_DIR", "OPTIGEOS_LOG_DIR"):
    if not os.environ.get(_env):
        os.environ[_env] = tempfile.mkdtemp(prefix="form_layout_check_")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
# ``--minwidth SIZE LANG``: the subprocess of part 9 (another text size needs a new process)
_MINWIDTH = None
if "--minwidth" in sys.argv:
    _at = sys.argv.index("--minwidth")
    _MINWIDTH = (int(sys.argv[_at + 1]), sys.argv[_at + 2])

from PySide6 import QtWebEngineWidgets  # noqa: E402,F401  (before the QApplication)
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTranslator  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QScrollArea,
    QWidget,
)

APP = QApplication.instance() or QApplication([])

from database import initialize as initialize_database  # noqa: E402
from gui.core import gui_adapter, project, run_cache, settings  # noqa: E402
from gui.core.i18n import apply_language  # noqa: E402
from gui.core.layout import QT_MAX, columns_for_width  # noqa: E402
from gui.style import fit_px, load_style, scale_app_font, set_text_size  # noqa: E402
from gui.widgets import model_select, time_step_select  # noqa: E402
from gui.widgets.info_tip import InfoTip, with_info  # noqa: E402
from gui.widgets.responsive_columns import (  # noqa: E402
    ResponsiveColumns, combo_contents_width, default_plan)

initialize_database()
settings.load()
APP.setStyle("Fusion")
set_text_size(_MINWIDTH[0] if _MINWIDTH else settings.text_size())
scale_app_font(APP)
APP.setStyleSheet(load_style("app.qss", "buttons.qss"))
apply_language(_MINWIDTH[1] if _MINWIDTH else "en")

from gui.dialogs.bhe_dialog import BHEDialog  # noqa: E402
from gui.dialogs.optimization_settings_dialog import OptimizationSettingsDialog  # noqa: E402
from gui.dialogs.simparams_dialog import SimulationParametersDialog  # noqa: E402
from gui.dialogs.subsurface_dialog import SubsurfaceDialog  # noqa: E402
from gui.core import groundwater, photos  # noqa: E402
from gui.widgets import leave_guard, wrap_check  # noqa: E402

PARTS = ("widget", "forms", "literals", "subsurface", "roundtrip", "guard", "screens",
         "heatpump", "darcy", "gwlink")
S1 = os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos")
S2 = os.path.join(ROOT, "test", "stage_checks", "S2_systemdesign.optigeos")
EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
TMP = tempfile.mkdtemp(prefix="form_layout_check_t3_")

FAILED = []
KEEP = []  # hosts and dialogs stay alive until the end (no garbage collection of a window)
PNG_DIR = None

MOVED = (
    "Same as the plant",
    "One time step",
    "Coupled 1D:",
    "Checked at the borehole",
    "Max.: 15",
    "The limit applies",
    "Read on the property",
    "Margin of the map",
    "A finer mesh",
    "The optimized length stays",
    "Before the simulation of the final",
    "The optimization keeps these",
    "The worst depth",
    "The optimization stops",
    "The simulation of the final layout draws",
    "The dashed line",
    "Simulation: soil",
)

FORM_MODULES = (
    "gui/dialogs/bhe_dialog.py",
    "gui/dialogs/simparams_dialog.py",
    "gui/dialogs/optimization_settings_dialog.py",
    "gui/dialogs/subsurface_dialog.py",
    "gui/widgets/time_step_select.py",
    "gui/widgets/model_select.py",
    "gui/widgets/form_card.py",
    "gui/widgets/info_tip.py",
    "gui/widgets/responsive_columns.py",
)

# every new or changed translatable text of this part: (module, context, source)
NEW_SOURCES = (
    ("gui/widgets/time_step_select.py", "TimeStepSelect", "Steps longer than 1 h average the load: short peaks and the extreme fluid temperatures (T_min, T_max) are smoothed, and the calculation is faster."),
    ("gui/dialogs/simparams_dialog.py", "SimulationParametersDialog", "Numerical settings, limits and ground temperature field for this BHE system."),
    ("gui/dialogs/simparams_dialog.py", "SimulationParametersDialog", "The results compare the fluid temperature at the borehole outlet with these limits: lines in the chart and met / not met."),
    ("gui/dialogs/simparams_dialog.py", "SimulationParametersDialog", "The highest fluid temperature at the borehole outlet over the whole run is compared with this value. While heat is injected (cooling), the borehole inlet is warmer than the outlet. 15 to 20 K above the undisturbed ground temperature is usual. Blank: the value of the optimization parameters; if that is empty too, the field is marked and the calculation does not start."),
    ("gui/dialogs/simparams_dialog.py", "SimulationParametersDialog", "The largest change of the soil temperature, warming or cooling, at the sensor locations on the property boundary (System configuration) is compared with this value: the soil may change by at most this value in either direction (±). A simulation reads it at half the borehole length at the end of the system's operation; the ground temperature map is not needed. Blank: the value of the optimization parameters, else the default."),
    ("gui/dialogs/simparams_dialog.py", "SimulationParametersDialog", "The System configuration has no open area: the soil limit cannot be checked."),
    ("gui/dialogs/simparams_dialog.py", "SimulationParametersDialog", "Grid spacing of the ground temperature map between the boreholes, in m. Around each borehole the map adds rings of points down to the borehole wall. A finer mesh is more accurate, but slower."),
    ("gui/dialogs/simparams_dialog.py", "SimulationParametersDialog", "Margin of the map around the property (System configuration) and the boreholes. For display only: the limits are checked on the property boundary."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "Max. depth"),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "The optimized length never falls below this depth (every optimization goal)."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "The optimized length never exceeds this depth (every optimization goal)."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "The optimization keeps the highest fluid temperature at the borehole outlet at or below this value. While heat is injected (cooling), the borehole inlet is warmer than the outlet. 15 to 20 K above the undisturbed ground temperature is usual. Needed: an empty field is marked and stops the calculation."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "The largest change of the soil temperature, warming or cooling, allowed at the sensor locations on the property boundary (System configuration), read at the depth chosen below: the soil may change by at most this value in either direction (±). Blank: the default."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "The simulation of this BHE system uses this value when its own field is blank; this optimization does not use it while the soil limit is off."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "The length search of a single BHE system (Coupled 1D, Uniform) does not use this limit."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "The optimization stops before the max. iterations when, in two successive iterations, no length changes by the length threshold or more and no borehole moves by the position threshold or more, and the design keeps every limit (0.02 K tolerance). The length search of a single BHE system stops once the length is known to within the length threshold. A blank field uses the default; 0 switches the early stop off. A joint optimization uses the values of its first optimized BHE system."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "The simulation of the final layout draws this map (results and report); the optimization does not use it."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "Grid spacing of the map between the boreholes, in m. Around each borehole the map adds rings of points down to the borehole wall. A finer mesh is more accurate, but slower."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "Goal, constraints and numerical settings for this BHE system."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "No BHE positions in the System configuration – the length optimization needs them"),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "The initial layout is outdated (%1): the optimization starts from the %2 table positions with new regions. Compute it again in the System configuration (Borehole field, “Initial layout for optimization”)."),
    ("gui/dialogs/optimization_settings_dialog.py", "OptimizationSettingsDialog", "No initial layout yet – compute it in the System configuration (Borehole field, “Initial layout for optimization”); the system design needs it."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Azimuth of the direction the groundwater flows towards, in degrees clockwise from north: 0° = north, 90° = east, 180° = south, 270° = west. It applies to all BHE systems of the project; the sensor locations and the initial layout in the System configuration follow it."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Only for an optimization: the optimal length is not known beforehand, so the soil values are averaged down to this depth. Blank: the start length (the borehole depth of the System configuration, within the min. and max. depth). The final check averages again at the optimized length; a simulation always averages over the borehole length."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "The undisturbed ground temperature at the surface, in °C. The calculation starts the temperature profile at T0; in every layer it rises with qGEO / λ of that layer (below the table with that of the deepest layer); the dashed line in the profile shows it."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "The calculation models the ground as one homogeneous medium: λ and cᵥ of the layers are averaged, weighted by their thickness, down to the averaging depth; α = λ / cᵥ. Below the end of the layer table the deepest layer is extended."),
    # batch T3
    ("gui/dialogs/bhe_dialog.py", "BHEDialog", "Spread – heating"),
    ("gui/dialogs/bhe_dialog.py", "BHEDialog", "Spread – cooling"),
    ("gui/dialogs/bhe_dialog.py", "BHEDialog", "The temperature spread in heating: the difference between the borehole outlet and inlet temperature, in K. Without “Variable flow” the tool sizes one constant flow at the largest ground load: flow = load / (c · spread), the larger of the heating and the cooling value; at smaller loads the spread is smaller. With “Variable flow” the pump holds this spread at every hour."),
    ("gui/dialogs/bhe_dialog.py", "BHEDialog", "The temperature spread in cooling (heat injection), in K. Blank: the same as in heating."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Darcy q"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "optional"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Heat-transport velocity of the groundwater flow in m/s, used while Groundwater is ticked: the speed at which the flow carries heat through the ground (moving line source), in the layers marked as aquifer (the calculation uses v_eff = v · h_aq / L) and for all BHE systems. It is not the Darcy velocity: type that in Darcy q below, or convert it: v = q · ρc of water / ρc of the ground."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Optional: the Darcy velocity (specific discharge) q in m/s, e.g. k_f · i (hydraulic conductivity times hydraulic gradient, or type k_f and i above). Typing q fills in v = q · ρc of water / ρc of the ground, with ρc of water 4.18 MJ/(m³·K) and ρc of the ground averaged from the layers like α (this BHE system, down to its averaging depth). q is kept for information and the report; the calculation uses v. Typing q clears k_f and i; typing v clears q, k_f and i."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "v = %1 · q (ρc of water %2, of the ground %3 MJ/(m³·K))"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "The layers now give %1 · q: type q again to update v."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "v cannot be calculated from q yet: assign a material to each layer."),
    ("gui/dialogs/config_dialog.py", "ConfigDialog", "Groundwater flow, velocity and direction come from the Subsurface window; a change here is saved there for all BHE systems with this page. The velocity is the heat-transport velocity v; the Subsurface window converts a Darcy velocity."),
    # batch P1 (U9): the flow direction as an azimuth, the groundwater box, layer editing
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Flow direction"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "° (azimuth)"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Enter the flow direction as an azimuth, 0–360°"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Include groundwater flow"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Off: the calculation runs without groundwater flow."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Drag ▶ to change a depth · double-click to split a layer · right-click for more"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "+ Layer"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Rows %1 and %2 have the same final depth %3 m."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Delete your material “%1” from the library? Layers that use it keep their stored λ and cᵥ."),
    ("gui/dialogs/subsurface_dialog.py", "GeologyProfileWidget", "Split layer here (at %1 m)"),
    ("gui/dialogs/subsurface_dialog.py", "GeologyProfileWidget", "schematic depth scale"),
    ("gui/dialogs/table_popup.py", "_TablePopup", "Insert row"),
    ("gui/dialogs/table_popup.py", "_TablePopup", "Delete rows"),
    ("gui/dialogs/table_popup.py", "_TablePopup", "Please correct the table; nothing was applied:"),
    # batch P1 (U15): k_f and i, the heat flux tip, the aquifer column, a negative velocity
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Optional: the hydraulic conductivity k_f of the water-bearing layer in m/s. With the hydraulic gradient i it fills in the Darcy velocity q = k_f · i and from it v. k_f and i are kept for information and the report; the calculation uses v."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "Optional: the hydraulic gradient i of the groundwater, dimensionless (e.g. 0.002 = 2 ‰ = 2 m per km). With k_f it fills in the Darcy velocity q = k_f · i and from it v."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "e.g. 0.002 = 2 ‰ = 2 m per km"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "The geothermal heat flux from below, in W/m² (= mW/m² ÷ 1000: 65 mW/m² are 0.065 W/m²). In every layer the temperature rises by qGEO / λ of that layer per metre, so the undisturbed temperature follows the layers. 0 gives the same temperature T0 at every depth."),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "q = k_f · i = %1 · %2 = %3 m/s (%4 m/d)"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "q = k_f · i = %1 · %2 = %3 m/s (%4 m/d) → v = %5 · q = %6 m/s"),
    ("gui/dialogs/subsurface_dialog.py", "SubsurfaceDialog", "This project stored a negative velocity. It is shown as a positive value with the direction turned by 180° (the same flow). Saving stores it this way."),
    ("gui/dialogs/subsurface_dialog.py", "GeologyProfileWidget", "Aquifer"),
    ("gui/dialogs/subsurface_dialog.py", "GeologyProfileWidget", "aquifer (top)"),
    ("gui/dialogs/subsurface_dialog.py", "GeologyProfileWidget", "Mark the water-bearing (permeable) layers. Groundwater acts only in the marked layers: the calculation uses v_eff = v · h_aq / L (h_aq: the marked thickness down to the averaging depth L; below the layer table the deepest layer counts)."),
)

# the German proposals of the new texts of unit U15 (hand-back U15) while app_de.qm does not
# have them: the German width measurements of the Subsurface side card (part 9) use them
U15_GERMAN = {
    "q = k_f · i = %1 · %2 = %3 m/s (%4 m/d)": "q = k_f · i = %1 · %2 = %3 m/s (%4 m/d)",
    "q = k_f · i = %1 · %2 = %3 m/s (%4 m/d) → v = %5 · q = %6 m/s": "q = k_f · i = %1 · %2 = %3 m/s (%4 m/d) → v = %5 · q = %6 m/s",
    "e.g. 0.002 = 2 ‰ = 2 m per km": "z. B. 0,002 = 2 ‰ = 2 m je km",
    "This project stored a negative velocity. It is shown as a positive value with the direction turned by 180° (the same flow). Saving stores it this way.": "Dieses Projekt hat eine negative Geschwindigkeit gespeichert. Sie wird als positiver Wert mit um 180° gedrehter Richtung angezeigt (dieselbe Strömung). Beim Speichern wird sie so abgelegt.",
    "Aquifer": "Grundwasserleiter",
    "aquifer (top)": "Grundwasserleiter (Oberkante)",
}


class _U15Proposals(QTranslator):
    """Translates the new texts of unit U15 (contexts SubsurfaceDialog and
    GeologyProfileWidget) into the German proposals; every other text goes on to the next
    translator (None)."""

    def translate(self, context, source, disambiguation=None, n=-1):  # noqa: N802 (Qt API)
        """The proposal of ``source`` in the Subsurface window's contexts, else None."""
        del disambiguation, n
        if context in ("SubsurfaceDialog", "GeologyProfileWidget"):
            return U15_GERMAN.get(source)
        return None

    def isEmpty(self):  # noqa: N802 (Qt API)
        """Never empty."""
        return False
# modules of NEW_SOURCES that the literal scan (FORM_MODULES) does not cover
SOURCE_MODULES = ("gui/dialogs/config_dialog.py", "gui/dialogs/table_popup.py")


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


def settle(widget, rounds=8):
    for _ in range(rounds):
        APP.processEvents()


class Page(QWidget):
    """A stand-in for the system page that opens the forms (its states and name)."""

    def __init__(self, states=None, name="BHE system 1"):
        super().__init__()
        self.array_states = states if states is not None else {}
        self.array_name = name
        KEEP.append(self)


def outer_scroll(dlg):
    """The scroll area ``ui_utils.make_scrollable`` put around the form."""
    return dlg.layout().itemAt(0).widget()


def show_at(dlg, width, height=900):
    dlg.resize(width, height)
    if not dlg.isVisible():
        dlg.show()
    settle(dlg)
    dlg.resize(width, height)
    settle(dlg)
    scroll = outer_scroll(dlg)
    return scroll.widget().width(), scroll.viewport().width()


def save_png(dlg, name, width):
    if PNG_DIR:
        os.makedirs(PNG_DIR, exist_ok=True)
        outer_scroll(dlg).widget().grab().save(os.path.join(PNG_DIR, f"{name}_{width}.png"))


def visible_texts(dlg):
    """(widget, text) of the visible labels, check boxes and radio buttons."""
    out = []
    for cls in (QLabel, QCheckBox, QRadioButton):
        for widget in dlg.findChildren(cls):
            if widget.isVisible():
                out.append((widget, widget.text()))
    return out


# --- 1 ---------------------------------------------------------------------------------
def check_widget():
    table = [((855, 420), 1), ((856, 420), 2), ((1291, 420), 2), ((1292, 420), 3),
             ((5000, 420), 3), ((300, 420), 1), ((1000, 0), 3)]
    got = [columns_for_width(w, need) for (w, need), _ in table]
    check(got == [n for _, n in table], f"columns_for_width on the table: {got}")
    check(columns_for_width(5000, 420, max_columns=2) == 2, "columns_for_width keeps max_columns")
    check(default_plan(list("abcd"), 3) == [["a", "b"], ["c"], ["d"]]
          and default_plan(list("abcd"), 2) == [["a", "b"], ["c", "d"]]
          and default_plan(list("abcd"), 1) == [["a", "b", "c", "d"]],
          "default_plan: contiguous groups, the first columns get the extra key")

    host = QWidget()
    KEEP.append(host)
    grid = ResponsiveColumns(host, min_column_width=200, spacing=10)
    cards = {}
    for key in "abcd":
        card = QFrame()
        card.setMinimumSize(300, 40)
        cards[key] = grid.add_item(card, key)
    refused = []
    for plan in ({2: [["a", "b"], ["c"]]}, {2: [["a", "b"], ["c", "c", "d"]]},
                 {2: [["a", "b"], ["c", "x", "d"]]}, {2: [["a"], ["b"], ["c", "d"]]}):
        try:
            grid.set_plans(plan)
        except ValueError:
            refused.append(True)
        else:
            refused.append(False)
    check(refused == [True, True, True, True],
          f"set_plans refuses a missing, a doubled, an unknown key and too many columns: {refused}")
    grid.set_plans({2: [["a", "c"], ["b", "d"]], 3: [["a"], ["b", "c"], ["d"]]})
    changes = []
    grid.columns_changed.connect(changes.append)
    layout = QHBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(grid)
    host.show()
    seen = []
    for width in (1000, 700, 500, 1000):
        host.resize(width, 400)
        settle(host)
        seen.append((grid.columns(), [grid.column_of(k) for k in "abcd"]))
    check([s[0] for s in seen] == [3, 2, 1, 3],
          f"a bare ResponsiveColumns: 3 / 2 / 1 / 3 columns at 1000 / 700 / 500 / 1000 px ({seen})")
    check(seen[0][1] == [0, 1, 1, 2] and seen[1][1] == [0, 1, 0, 1] and seen[2][1] == [0, 0, 0, 0],
          "the cards follow the plans (3: a | b c | d; 2: a c | b d; 1: in reading order)")
    check(changes and changes[-1] == 3 and all(1 <= n <= 3 for n in changes),
          f"columns_changed reports each new count ({changes})")
    check(grid.minimumSizeHint().width() == max(fit_px(200), 300) == grid.column_width_needed(),
          f"minimum width = one column ({grid.minimumSizeHint().width()} px)")
    check(grid.column_of("x") == -1 and grid.column_of(QFrame()) == -1,
          "column_of: -1 for a key or widget that is not placed")
    host.hide()


# --- 2, 3, 7 ------------------------------------------------------------------------------
def check_columns(dlg, name, sequence, expected, places=None):
    """Resize ``dlg`` through ``sequence``; the column counts must be ``expected``."""
    counts, overflow, seen = [], [], set()
    for width in sequence:
        content, viewport = show_at(dlg, width)
        counts.append(dlg.card_columns.columns())
        if content > viewport:
            overflow.append((width, content, viewport))
        if width in seen:
            continue
        seen.add(width)
        if places and width in places:
            got = {k: dlg.card_columns.column_of(k) for k in places[width]}
            check(got == places[width], f"{name} at {width} px: cards in columns {got}")
        if width in (1000, 1800):
            save_png(dlg, name.replace(" ", "_"), width)
    check(counts == expected, f"{name}: columns {counts} at {sequence} px (expected {expected})")
    check(not overflow, f"{name}: the scroll content is never wider than its viewport {overflow}")
    return counts


def check_info_rows(dlg, name):
    rows = [w for w in dlg.findChildren(QWidget) if w.objectName() == "infoRow"]
    stray = []
    for tip in dlg.findChildren(InfoTip):
        parent = tip.parentWidget()
        layout = parent.layout() if parent is not None else None
        if (type(parent) is QWidget and isinstance(layout, QHBoxLayout)
                and layout.indexOf(tip) == 1
                and isinstance(layout.itemAt(0).widget(), (QLabel, QCheckBox))
                and parent.objectName() != "infoRow"):
            stray.append(layout.itemAt(0).widget().text())
    check(rows and not stray, f"{name}: {len(rows)} caption rows named infoRow, none without {stray}")
    transparent = all("transparent" in row.styleSheet() for row in rows)
    check(transparent, f"{name}: every infoRow is transparent")


def check_hints(dlg, name):
    shown = [t for w, t in visible_texts(dlg)
             if isinstance(w, QLabel) and w.objectName() in ("sectionHint", "mutedHint")
             and t.startswith(MOVED)]
    check(not shown, f"{name}: no visible grey hint starts with a moved text {shown}")


def check_bhe():
    page = Page()
    dlg = BHEDialog(page)
    KEEP.append(dlg)
    check(not any(hasattr(dlg, n) for n in ("_content_grid", "_right_host", "_fluid_split",
                                             "_fluid_form_host", "_apply_layout")),
          "BHE: the old grid, right host, fluid inner card and _apply_layout are gone")
    check(not [w for w in dlg.findChildren(QWidget) if w.objectName() == "fluidInnerCard"],
          "BHE: the fluid card has no framed inner card")
    places = {
        1000: {"geometry": 0, "grout": 0, "fluid": 1, "flow": 1},
        1800: {"geometry": 0, "grout": 1, "fluid": 1, "flow": 2},
        800: {"geometry": 0, "grout": 0, "fluid": 0, "flow": 0},
    }
    check_columns(dlg, "BHE", [1000, 1800, 800, 1000], [2, 3, 1, 2], places)
    # the library rows: at least 221 px in 2 and 3 columns (at most the longest entry), the
    # full row in one
    show_at(dlg, 1800)
    combos = (dlg.cb_ews, dlg.cb_grout, dlg.cb_fluid)
    fixed = [c.width() for c in combos]
    fits = all(221 <= c.width() <= max(221, combo_contents_width(c)) for c in combos)
    show_at(dlg, 800)
    loose = [c.maximumWidth() for c in combos]
    check(fits and loose == [QT_MAX] * 3,
          f"BHE: library drop-downs {fixed} px in 3 columns, maximum {loose[0]} in 1 column")
    show_at(dlg, 1800)
    check(abs(dlg._fluid_card.width() - dlg._grout_card.width()) <= 1,
          f"BHE at 1800 px: the fluid card is one column wide ({dlg._fluid_card.width()} px, "
          f"grout {dlg._grout_card.width()} px)")
    # C11: pipe's definition drop-down stays in the geometry card and redraws the drawing
    combo = dlg.cb_pipe_def
    check(dlg._left_card.isAncestorOf(combo), "BHE: the pipe definition drop-down is in the geometry card")
    dlg.cb_ews.setEditText("Double-U test 2U")
    dlg.inputs_ews["Außendurchmesser"].setText("32")
    dlg.inputs_ews["Mittenabstand U-Rohr"].setText("70")
    dlg.inputs_ews["Bohrlochdurchmesser"].setText("152")
    target = next(i for i in range(combo.count()) if combo.itemData(i) != combo.currentData())
    combo.setCurrentIndex(target)
    settle(dlg, 2)
    check(dlg.diagram.definition == combo.itemData(target),
          f"BHE: choosing '{combo.itemData(target)}' redraws the cross section")
    check_hints(dlg, "BHE")
    check_info_rows(dlg, "BHE")
    dlg.close()
    return dlg


def check_simparams():
    page = Page()
    context = {"fallback": gui_adapter.plant_limits({}, "opt"), "area": "no_area"}
    dlg = SimulationParametersDialog(page, limit_context=context)
    KEEP.append(dlg)
    check_columns(dlg, "Simulation parameters", [1000, 1800, 800, 1000], [2, 3, 1, 2])
    show_at(dlg, 1800)
    places = {k: dlg.card_columns.column_of(k) for k in ("numeric", "fluid_limits", "soil_limit", "map")}
    check(places == {"numeric": 0, "fluid_limits": 1, "soil_limit": 1, "map": 2},
          f"Simulation parameters at 1800 px: {places}")
    check_hints(dlg, "Simulation parameters")
    check("15 to 20 K" in dlg.tip_tmax.note(), "Simulation parameters: tip_tmax holds '15 to 20 K'")
    check("either direction (±)" in dlg.tip_dtmax.note() and "map is not needed" in dlg.tip_dtmax.note(),
          "Simulation parameters: tip_dtmax holds 'either direction (±)' and 'map is not needed'")
    check("A finer mesh" in dlg.tip_mesh.note(), "Simulation parameters: tip_mesh holds 'A finer mesh'")
    check("Margin of the map" in dlg.tip_pad.note(), "Simulation parameters: tip_pad holds the margin text")
    check(dlg.tip_dt.note() == time_step_select._tr(time_step_select._HINT),
          "Simulation parameters: tip_dt is the time step hint")
    check(dlg.tip_model.note().startswith("Coupled 1D:"), "Simulation parameters: tip_model is the model hint")
    check("met / not met" in dlg.tip_temp_card.note() and dlg.tip_tmin is not None,
          "Simulation parameters: the fluid limit card has its (i)")
    check(dlg.lbl_area.text().startswith("The System configuration has no open area"),
          "Simulation parameters: the area note names the System configuration")
    dlg.cmb_dt.setCurrentIndex(dlg.cmb_dt.findData(24))
    settle(dlg, 2)
    coarse = dlg.lbl_dt_coarse
    check(coarse.isVisible() and "Monthly" not in coarse.text(),
          "Simulation parameters: the coarse-step note stays visible for 24 h, shortened")
    check_info_rows(dlg, "Simulation parameters")
    return dlg


def check_optparams():
    page = Page()
    dlg = OptimizationSettingsDialog(1, {}, "BHE system 1", parent=page)
    KEEP.append(dlg)
    check_columns(dlg, "Optimization parameters", [1000, 1800, 800, 1000], [2, 3, 1, 2])
    show_at(dlg, 1800)
    places = {k: dlg.card_columns.column_of(k) for k in ("goal", "constraints", "numeric", "map")}
    check(places == {"goal": 0, "constraints": 1, "numeric": 2, "map": 2},
          f"Optimization parameters at 1800 px: {places}")
    check_hints(dlg, "Optimization parameters")
    labels = [t for w, t in visible_texts(dlg) if isinstance(w, QLabel)]
    check("Max. depth" in labels and not [w for w in dlg.findChildren(QLabel)
                                          if w.text() == "Max. permitted depth"],
          "Optimization parameters: caption 'Max. depth', no 'Max. permitted depth'")
    check("15 to 20 K" in dlg.tip_tmax.note(), "Optimization parameters: tip_tmax holds '15 to 20 K'")
    check("either direction (±)" in dlg.tip_dtmax.note(),
          "Optimization parameters: tip_dtmax holds 'either direction (±)'")
    check(dlg.tip_stop_length.note() == dlg.tip_stop_position.note()
          and dlg.tip_stop_length.note().startswith("The optimization stops before"),
          "Optimization parameters: both convergence thresholds have the stop note")
    check("A finer mesh" in dlg.tip_mesh.note() and "draws this map" in dlg.tip_map.note()
          and dlg.tip_pad.note().startswith("Margin of the map"),
          "Optimization parameters: mesh, map and buffer notes")
    check(dlg.tip_dt.note() == time_step_select._tr(time_step_select._HINT)
          and dlg.tip_model.note().startswith("Coupled 1D:"),
          "Optimization parameters: time step and model notes")
    check(dlg.tip_constraints.note().startswith("The optimization keeps these limits")
          and dlg.tip_round.note().startswith("Before the simulation of the final layout")
          and "never falls below" in dlg.tip_lmin.note() and "never exceeds" in dlg.tip_lmax.note()
          and "single BHE system" in dlg.tip_maxiter.note(),
          "Optimization parameters: constraint card, rounding, depth and iteration notes")
    check(not dlg.spin_maxiter.toolTip(), "Optimization parameters: the iteration tooltip went into the (i)")
    note = dlg._start_note.text()
    check(dlg._start_note.isVisible() and "System configuration" in note
          and "Initial layout for optimization" in note,
          f"Optimization parameters: the start note names the System configuration ({note[:60]}…)")
    check_info_rows(dlg, "Optimization parameters")
    return dlg


# --- 4 ------------------------------------------------------------------------------------
def _docstring_nodes(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            for stmt in node.body:
                if (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
                        and isinstance(stmt.value.value, str)):
                    ids.add(id(stmt.value))
    return ids


def check_literals():
    plant = re.compile(r"\bplants?\b")
    start = re.compile(r"(?i)\bstart layouts?\b")
    found = []
    trees = {}
    for rel in FORM_MODULES:
        path = os.path.join(ROOT, rel)
        with open(path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())
        trees[rel] = tree
        skip = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in skip
                    and (plant.search(node.value) or start.search(node.value))):
                found.append(f"{rel}:{node.lineno} {node.value[:50]!r}")
    check(not found, f"no string literal says 'plant' or 'start layout' {found}")
    for rel in SOURCE_MODULES:
        with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as f:
            trees[rel] = ast.parse(f.read())

    # every new or changed source: in a call on one line, in its context
    problems = []
    for rel, context, source in NEW_SOURCES:
        tree = trees[rel]
        hits = []

        class Finder(ast.NodeVisitor):
            def __init__(self):
                self.classes = []

            def visit_ClassDef(self, node):
                self.classes.append(node.name)
                self.generic_visit(node)
                self.classes.pop()

            def visit_Call(self, node):
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and arg.value == source:
                        func = node.func
                        if isinstance(func, ast.Attribute) and func.attr == "translate":
                            ctx = node.args[0].value
                        else:
                            ctx = self.classes[-1] if self.classes else ""
                        hits.append((node.lineno == node.end_lineno, ctx))
                self.generic_visit(node)

        Finder().visit(tree)
        if not hits or not all(one and ctx == context for one, ctx in hits):
            problems.append((context, source[:50], hits))
    check(not problems, f"{len(NEW_SOURCES)} new or changed texts: one-line calls in their contexts {problems}")
    gone = [name for module, name in ((time_step_select, "time_step_hint"),
                                      (model_select, "model_hint_label"),
                                      (model_select, "soil_depth_hint"))
            if hasattr(module, name)]
    check(not gone and callable(time_step_select.time_step_tip) and callable(model_select.model_tip),
          f"time_step_tip / model_tip exist, the removed hint helpers are gone {gone}")


# --- 5 ------------------------------------------------------------------------------------
def check_subsurface(states):
    page = Page(states)
    dlg = SubsurfaceDialog(page, initial_data=copy.deepcopy(states.get("subsurface") or {}))
    KEEP.append(dlg)
    show_at(dlg, 1400)
    check(not hasattr(dlg, "lbl_tlog_hint") and not hasattr(dlg, "lbl_depth_note"),
          "Subsurface: the T-log hint and the depth note labels are gone")
    note = dlg.tip_effective.note()
    check("Simulation: soil values averaged over the borehole length (" in note
          and "\nOptimization:" in note
          and "(simulation: the borehole length" not in note,
          "Subsurface: the (i) of the effective values names both depths, once")
    check(dlg.tip_tlog.note().startswith("The dashed line is the temperature")
          and "T-log" not in dlg.btn_t0_info.note(),
          "Subsurface: the T-Log heading has the dashed-line note; the T0 note no longer repeats it")
    check_hints(dlg, "Subsurface")
    check_info_rows(dlg, "Subsurface")
    # the reference depth changes the optimization line of the note
    dlg.inp_ref_depth.setText("77")
    settle(dlg, 2)
    check("(77 m)" in dlg.tip_effective.note(), "Subsurface: the note follows the reference depth")
    check_gw_box(dlg)
    return dlg


def _near(color, hex_code, tolerance=8):
    """``color`` (a QColor) within ``tolerance`` of ``hex_code`` in every channel."""
    other = QColor(hex_code)
    return all(abs(a - b) <= tolerance for a, b in zip(
        (color.red(), color.green(), color.blue()), (other.red(), other.green(), other.blue())))


def check_gw_box(dlg):
    """PE-17 (batch P1): "Include groundwater flow" under the heading "Groundwater" is a
    clearly visible box: a grab of the side card shows its rim in the brand colour #3E6313
    and white (#FFFFFF) left of it and between the box and its text (no grey strip); the
    muted "Off" line shows while it is unticked; "Geothermal gradient" heads T0 and qGEO
    (batch P3: the heading of before batch P1)."""
    card = dlg._side_card
    titles = [w.text() for w in card.findChildren(QLabel) if w.objectName() == "cardTitle"]
    check("Groundwater" in titles and "Geothermal gradient" in titles and "Parameters" not in titles
          and "Ground temperature" not in titles,
          f"Subsurface: side card headings {titles}")
    box = dlg.chk_gw
    texts = [w.text() for w in card.findChildren(QLabel) if w.objectName() == "gwCheckText"]
    check(box.objectName() == "gwCheck" and texts == ["Include groundwater flow"]
          and dlg.gw_flow.objectName() == "gwFlow",
          f"Subsurface: the box 'gwCheck' with its text {texts}, the block 'gwFlow'")
    for ticked in (False, True):
        box.setChecked(ticked)
        settle(dlg, 3)
        image = card.grab().toImage()
        left = box.mapTo(card, QPoint(0, 0))
        y = left.y() + box.height() // 2
        scan = [QColor(image.pixel(x, y)) for x in range(max(1, left.x() - 6), left.x() + box.width())]
        first = next((i for i, c in enumerate(scan) if not _near(c, "#FFFFFF", 0)), None)
        rim = scan[first] if first is not None else QColor("#FFFFFF")
        background = all(_near(c, "#FFFFFF", 0) for c in scan[:first or 0])
        # between the box and its text (the row's spacing): the card's white, no grey strip
        gap = QColor(image.pixel(left.x() + box.width() + 2, y))
        state = "ticked" if ticked else "unticked"
        check(first is not None and first >= 3 and _near(rim, "#3E6313") and background
              and _near(gap, "#FFFFFF", 0) and box.width() >= 20,
              f"Subsurface ({state}): the box rim is the brand colour ({rim.name()}), white "
              f"left of it ({background}) and between the box and its text ({gap.name()})")
        check(dlg.lbl_gw_off.isVisible() == (not ticked) and dlg.gw_flow.isVisible() == ticked,
              f"Subsurface ({state}): the 'Off' line {'hidden' if ticked else 'shown'}, the "
              f"groundwater fields {'shown' if ticked else 'hidden'}")


def check_german(sub, sim):
    apply_language("de")
    settle(sub, 6)
    note = sub.tip_effective.note()
    tlog = sub.tip_tlog.note()
    sim_count = sim.card_columns.columns()
    sim_need = sim.card_columns.columns_for(sim.card_columns.width())
    apply_language("en")
    settle(sub, 6)
    check("Simulation: Bodenkennwerte" in note, "Subsurface in German: the depth lines are German")
    check(tlog.startswith("Die gestrichelte Linie"), "Subsurface in German: the T-Log note is German")
    check(sim_count == sim_need, f"Simulation parameters in German: placed again for the German texts "
          f"({sim_count} columns)")
    check("Simulation: soil values" in sub.tip_effective.note(), "Subsurface: back in English")


# --- 6 ------------------------------------------------------------------------------------
def _timeline_years(proj, key):
    try:
        start, end = project.timeline(proj)[key]
        years = int(end) - int(start)
    except (KeyError, TypeError, ValueError):
        return None
    return years if years > 0 else None


def _save_forms(proj, kinds):
    """Open the forms ``kinds`` of every system with its saved states (as the system page
    opens them) and write what they collect back into ``proj``; the forms opened."""
    opened = []
    for key, states in (proj.get("arrays") or {}).items():
        if not states:
            continue
        options = states.get("options") or {}
        name = f"system {key}"
        page = Page(states, name)
        if "ews" in kinds and states.get("ews"):
            dlg = BHEDialog(page, initial_data=copy.deepcopy(states["ews"]))
            KEEP.append(dlg)
            states["ews"] = dlg.collect_state()
            opened.append(f"{key}:BHE")
        only_opt = bool(options.get("optimierung")) and not options.get("simulation")
        if "simparams" in kinds and states.get("simparams") and not only_opt:
            dlg = SimulationParametersDialog(
                page,
                initial_data=copy.deepcopy(states["simparams"]),
                timeline_years=_timeline_years(proj, key),
                time_step=gui_adapter.time_step_setting(states),
                limit_context=gui_adapter.simulation_limit_context(states),
            )
            KEEP.append(dlg)
            states["simparams"] = dlg.collect_state()
            opened.append(f"{key}:simparams")
        if "optimization" in kinds and states.get("optimization") and options.get("optimierung"):
            dlg = OptimizationSettingsDialog(
                int(key), states, name, page,
                timeline_years=_timeline_years(proj, key),
                time_step=gui_adapter.time_step_setting(states),
            )
            KEEP.append(dlg)
            constraints = dlg.collect_constraints()
            if constraints is not None:
                states["boundary"] = constraints
            states["optimization"] = dlg.collect_state()
            opened.append(f"{key}:optimization")
    return opened


def check_round_trip():
    """The forms collect what they show.  The first save of an older project writes the
    forms' full key sets (the time step in seconds, the optimization goal options and map,
    the numbers as numbers): that is the save of every version since batch 11 and changes
    ``inputs_key`` as before; a second save must change nothing.  The BHE window's first
    save already keeps the key (only a blank freezing point is added, which does not
    count)."""
    all_kinds = ("ews", "simparams", "optimization")
    for rel in ("test/Beispielprojekt.optigeos", "test/stage_checks/S2_systemdesign.optigeos"):
        proj = project.load_project(os.path.join(ROOT, rel))
        stored = run_cache.inputs_key(proj)
        bhe_only = copy.deepcopy(proj)
        opened = _save_forms(bhe_only, ("ews",))
        check(bool(opened) and run_cache.inputs_key(bhe_only) == stored,
              f"{os.path.basename(rel)}: the BHE window saved unchanged keeps inputs_key {opened}")
        first = copy.deepcopy(proj)
        opened = _save_forms(first, all_kinds)
        second = copy.deepcopy(first)
        _save_forms(second, all_kinds)
        same = all(
            (first["arrays"][k] or {}).get(part) == (second["arrays"][k] or {}).get(part)
            for k in first["arrays"]
            for part in ("ews", "simparams", "optimization", "boundary")
        )
        check(len(opened) >= 2 and same
              and run_cache.inputs_key(first) == run_cache.inputs_key(second),
              f"{os.path.basename(rel)}: forms {opened} saved again unchanged keep every state "
              f"and inputs_key")


# --- 8: guarded forms ------------------------------------------------------------------
def wait(seconds, rounds=6):
    """Run the event loop for ``seconds``."""
    end = time.perf_counter() + seconds
    while True:
        for _ in range(rounds):
            APP.processEvents()
        if time.perf_counter() >= end:
            return
        time.sleep(0.02)


class Answers:
    """Stands in for ``leave_guard.ask_unsaved``: records the questions, gives ``answer``."""

    def __init__(self):
        self.calls = []
        self.answer = leave_guard.CANCEL

    def __call__(self, parent, page_title):
        self.calls.append(str(page_title))
        return self.answer


def _dump(value):
    return json.dumps(value, sort_keys=True, default=str)


def _png():
    """A small image for the photo manager (made once)."""
    path = os.path.join(TMP, "photo.png")
    if not os.path.isfile(path):
        image = QImage(64, 48, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.darkGreen)
        image.save(path)
    return path


def _other(text, first, second):
    """``first`` unless the field already shows it, then ``second``."""
    return second if str(text).strip() == first else first


def _form_kinds(dash):
    """``[(card kind, opener, attribute, edit, saved state)]`` of the forms of ``dash``
    (the simulation parameters only for a simulated system, the optimization parameters
    only for an optimized one)."""
    states = dash.array_states
    opts = states.get("options") or {}

    def project_photos():
        return photos.photos_of(dash._project(), dash.array_index)

    def edit_ews(dlg):
        edit = dlg.inputs_fluid["Dichte"]
        edit.setText(_other(edit.text(), "1033", "1034"))

    def edit_config(dlg):
        # the BHE distance only: saved through limit_changes, not collect_state
        value = float(dlg.inp_dmin.text().replace(",", ".") or 6)
        dlg.inp_dmin.setText(f"{value + 0.5:g}")

    def edit_demand(dlg):
        dlg.inp_grenz.setText(_other(dlg.inp_grenz.text(), "13.5", "14.5"))

    def edit_subsurface(dlg):
        dlg.inp_t0.setText(_other(dlg.inp_t0.text(), "11.5", "12.5"))

    def edit_simparams(dlg):
        dlg.inp_pad.setText(_other(dlg.inp_pad.text(), "31", "32"))

    def edit_optimization(dlg):
        dlg.spin_maxiter.setValue(dlg.spin_maxiter.value() + 1)

    def edit_photos(dlg):
        dlg.add_files([_png()])

    def edit_heatpump(dlg):
        dlg.inputs_tech["SCOP"].setText(_other(dlg.inputs_tech["SCOP"].text(), "4.4", "4.6"))

    kinds = [
        ("ews", "open_ews_dialog", "ews_dialog", edit_ews, lambda: states.get("ews")),
        ("config", "open_config_dialog", "config_dialog", edit_config,
         lambda: (states.get("config"), states.get("boundary"))),
        ("demand", "open_demand_dialog", "demand_dialog", edit_demand, lambda: states.get("demand")),
        ("subsurface", "open_subsurface_dialog", "subsurface_dialog", edit_subsurface,
         lambda: states.get("subsurface")),
    ]
    if not dash._optimization_only():
        kinds.append(("simparams", "open_simparams_dialog", "simparams_dialog", edit_simparams,
                      lambda: states.get("simparams")))
    if opts.get("optimierung"):
        kinds.append(("optimierung", "open_optimization_dialog", "_opt_dialog", edit_optimization,
                      lambda: (states.get("optimization"), states.get("boundary"))))
    kinds.append(("bilder", "open_photo_dialog", "photo_dialog", edit_photos, project_photos))
    kinds.append(("wp", "open_wp_dialog", "wp_dialog", edit_heatpump, lambda: states.get("wp")))
    return kinds


def _open(pw, dash, opener, attr, seconds=1.0):
    getattr(dash, opener)()
    dlg = getattr(dash, attr)
    wait(seconds)
    return dlg


def _shown(pw, dlg):
    return pw.pages.currentWidget() is dlg


def _card_marked(dash, kind):
    return kind in dash._unsaved_forms


def _check_form(pw, dash, name, kind, opener, attr, edit, saved, answers, extra=None):
    """The questions of one form (see part 8 of the module text); ``extra(dialog)`` runs
    while the first opening is shown."""
    label = f"{name} {kind}"
    first = 1.5 if kind == "config" else 1.0
    # A: opened and left unchanged
    dash._unsaved_forms.discard(kind)
    dlg = _open(pw, dash, opener, attr, first)
    check(isinstance(dlg, leave_guard.GuardedForm) and not dlg.form_dirty(),
          f"{label}: a guarded form, not dirty {first:g} s after opening")
    if extra is not None:
        extra(dlg)
    answers.calls.clear()
    dlg.btn_back.click()
    wait(0.2)
    never_saved = not dash._form_saved(kind)
    check(not answers.calls and not _shown(pw, dlg) and _card_marked(dash, kind) == never_saved,
          f"{label}: Back without an edit closes without a question "
          f"(card marked: {_card_marked(dash, kind)}, never saved: {never_saved})")
    # B: an edit; Cancel keeps the page for Back, Esc and close(); Discard closes it
    dash._unsaved_forms.discard(kind)
    before = _dump(saved())
    dlg = _open(pw, dash, opener, attr, 0.3)
    edit(dlg)
    wait(0.1)
    check(dlg.form_dirty(), f"{label}: one edit makes the form dirty")
    answers.calls.clear()
    answers.answer = leave_guard.CANCEL
    dlg.btn_back.click()
    wait(0.1)
    after_back = len(answers.calls), _shown(pw, dlg)
    QTest.keyClick(dlg, Qt.Key.Key_Escape)
    wait(0.1)
    after_esc = len(answers.calls), _shown(pw, dlg)
    dlg.close()
    wait(0.1)
    after_close = len(answers.calls), _shown(pw, dlg)
    check(after_back == (1, True) and after_esc == (2, True) and after_close == (3, True),
          f"{label}: Cancel keeps the page for Back / Esc / close() "
          f"({after_back}, {after_esc}, {after_close}); asked about '{answers.calls[:1]}'")
    answers.answer = leave_guard.DISCARD
    dlg.btn_back.click()
    wait(0.2)
    check(not _shown(pw, dlg) and dlg.discarded and _dump(saved()) == before
          and not _card_marked(dash, kind),
          f"{label}: Discard closes the page, the saved state unchanged, the card not marked")
    # C: an edit, then Save in the question
    dlg = _open(pw, dash, opener, attr, 0.3)
    edit(dlg)
    wait(0.1)
    answers.answer = leave_guard.SAVE
    answers.calls.clear()
    dlg.btn_back.click()
    wait(0.3)
    check(len(answers.calls) == 1 and not _shown(pw, dlg) and _dump(saved()) != before
          and not _card_marked(dash, kind),
          f"{label}: Save in the question saves and closes the page, the card not marked")


def _check_config_extras(dlg):
    """The System configuration of S2's system 1 (shown): the Darcy velocity with the
    groundwater, the map profile, Geoman and Leaflet from the app."""
    import folium

    from gui.core import web_assets, web_profile
    from gui.dialogs import config_dialog

    gw = dlg._subsurface_gw or {}
    check(gw.get(groundwater.GROUNDWATER_DARCY_KEY) == "5.79e-8",
          f"the System configuration gets the Darcy velocity with the groundwater ({gw})")
    profile = dlg.map_view_2d.page().profile()
    check(profile.storageName() == web_profile.PROFILE_NAME,
          f"its map uses the persistent map profile ({profile.storageName()!r})")
    geoman = str(config_dialog._GeomanAssets.default_js[0][1])
    check(geoman.startswith("file:") and str(config_dialog._GeomanAssets.default_css[0][1]).startswith("file:"),
          f"Geoman from disk ({geoman[:50]}…)")
    leaflet = dict(folium.Map.default_js).get("leaflet", "")
    check(str(leaflet).startswith("file:") and not web_assets.missing(),
          f"Leaflet from disk after the map was drawn ({str(leaflet)[:50]}…)")


def check_guard():
    import gui.windows.project_window as project_window
    from gui.core.compute_bridge import ComputeBridge

    project_window.ComputeBridge = functools.partial(
        ComputeBridge, run_dir=os.path.join(TMP, "runs"))
    saved_ask = leave_guard.ask_unsaved
    answers = Answers()
    leave_guard.ask_unsaved = answers
    try:
        for path, index, name in ((S2, 1, "S2_systemdesign"), (EXAMPLE, 2, "Beispielprojekt")):
            proj = copy.deepcopy(project.load_project(path))
            pw = project_window.ProjectWindow(proj, None)
            KEEP.append(pw)
            pw.resize(1366, 698)
            pw.show()
            wait(0.8)
            panel = getattr(pw, f"array{index}")
            pw.show_array_dashboard(f"BHE system {index}", panel.array_states, index)
            dash = pw._dashboards[index]
            wait(0.3)
            if index == 1:
                # the Darcy velocity travels with the groundwater into the configuration
                dash.array_states.setdefault("subsurface", {})[
                    groundwater.GROUNDWATER_DARCY_KEY] = "5.79e-8"
                dash.refresh()
            seen = []
            for kind, opener, attr, edit, saved in _form_kinds(dash):
                extra = None
                if index == 1 and kind == "config":
                    extra = _check_config_extras
                seen.append(kind)
                _check_form(pw, dash, name, kind, opener, attr, edit, saved, answers, extra)
            print(f"      {name} system {index}: {', '.join(seen)}")
            if index == 1:
                dlg = _open(pw, dash, "open_ews_dialog", "ews_dialog", 0.2)
                check(isinstance(dlg.lbl_var, wrap_check.CheckText),
                      "the BHE window's variable-flow text is wrap_check.CheckText")
                dlg.leave_without_asking()
                wait(0.2)
            pw._reset_project_state()
            pw._closing_confirmed = True
            pw.close()
            pw.deleteLater()
            wait(0.3)
    finally:
        leave_guard.ask_unsaved = saved_ask


# --- 9: small screens ------------------------------------------------------------------
def _narrowest(make):
    """``(content minimum width, sideways scroll)`` of a form shown 480 px wide."""
    dlg = make()
    KEEP.append(dlg)
    dlg.setMinimumSize(1, 1)
    dlg.show()
    dlg.resize(480, 800)
    wait(0.3)
    outer = dlg.layout().itemAt(0).widget()
    inner = outer.widget() if isinstance(outer, QScrollArea) else dlg
    out = inner.minimumSizeHint().width(), dlg._title_row.indexOf(dlg.btn_details) < 0
    dlg.close()
    return out


def _spread_lines(width):
    """``{label text: one line}`` of the BHE window's spread labels at ``width`` px."""
    dlg = BHEDialog(Page())
    KEEP.append(dlg)
    show_at(dlg, width)
    out = {}
    for label in dlg.findChildren(QLabel):
        text = label.text()
        if label.isVisible() and text in (dlg.tr("Spread – heating"), dlg.tr("Spread – cooling")):
            line = label.fontMetrics().height()
            out[text] = label.heightForWidth(label.width()) < 1.5 * line
    dlg.close()
    return out


def _subsurface_widths():
    """The side card of the Subsurface window (batch P1, U15) at the text size and language
    of this process: ``{"heat_flux": {"content": the card's content width,
    "widest": the largest minimum width of a visible row, "row": its name, "grid": the
    groundwater grid's minimum width, "over": visible widgets that
    reach beyond the card's right edge}}`` (S1, groundwater ticked, v, k_f, i and q filled)."""
    states = project.load_project(S1)["arrays"]["1"]
    out = {}
    for mode in ("heat_flux",):
        sub = copy.deepcopy(states.get("subsurface") or {})
        sub.update({"gw_enabled": True,
                    "adv_kf": "1e-4", "adv_hydraulic_gradient": "0.002",
                    "adv_darcy_velocity": "2e-07", "adv_velocity": "3.453e-07"})
        dlg = SubsurfaceDialog(Page(states), initial_data=sub)
        KEEP.append(dlg)
        dlg.resize(1400, 900)
        dlg.show()
        wait(0.3)
        card = dlg._side_card  # pylint: disable=protected-access
        layout = card.layout()
        margins = layout.contentsMargins()
        content = card.contentsRect().width() - margins.left() - margins.right()
        widest, row = 0, ""
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget()
            if widget is not None and not widget.isVisible():
                continue
            need = item.minimumSize().width()
            if need > widest:
                widest = need
                row = (widget.objectName() or type(widget).__name__) if widget else f"row {index}"
        right = card.contentsRect().right() - margins.right() + 1
        over = []
        for widget in card.findChildren(QWidget):
            if widget.isVisible() and not widget.isWindow():
                edge = widget.mapTo(card, QPoint(widget.width(), 0)).x()
                if edge > right + 1:
                    over.append(f"{type(widget).__name__}:{widget.objectName()} {edge} > {right}")
        # batch P3 (S028): the placeholder of the reference depth is not cut ("Start…")
        ref = dlg.inp_ref_depth
        placeholder = ref.fontMetrics().horizontalAdvance(ref.placeholderText())
        out[mode] = {"content": content, "widest": widest, "row": row,
                     "grid": dlg.gw_grid.minimumSize().width(),
                     "ref_fits": placeholder <= ref.width() - 2 * 10 - 2,
                     "over": over[:6]}
        dlg.leave_without_asking()
        dlg.close()
    return out


def _subsurface_fits(report) -> bool:
    """:func:`_subsurface_widths` fits the card, the reference-depth placeholder its field."""
    return bool(report) and all(
        m["widest"] <= m["content"] and m["grid"] <= m["content"]
        and m["ref_fits"] and not m["over"]
        for m in report.values()
    )


def minwidth_report():
    """The measurements of part 9 at the text size and language of this process."""
    proj = project.load_project(S2)
    states = proj["arrays"]["1"]
    sim = _narrowest(lambda: SimulationParametersDialog(
        Page(states), initial_data=copy.deepcopy(states.get("simparams") or {}),
        limit_context=gui_adapter.simulation_limit_context(states)))
    opt = _narrowest(lambda: OptimizationSettingsDialog(1, states, "BHE system 1", Page(states)))
    return {"simparams": sim[0], "optimization": opt[0], "spread": _spread_lines(1000),
            "subsurface": _subsurface_widths()}


def _wrapped_rows():
    """The check boxes of both parameter forms that wrap their text."""
    page = Page()
    sim = SimulationParametersDialog(page, limit_context={"fallback": gui_adapter.plant_limits({}, "opt"), "area": None})
    opt = OptimizationSettingsDialog(1, {}, "BHE system 1", parent=page)
    KEEP.extend((sim, opt))
    boxes = (sim.chk_soil_limit, sim.chk_soil, opt.chk_soil_limit, opt.chk_round_lengths,
             opt.chk_show_cost, opt.chk_soil_map)
    labels = [box.parentWidget().findChild(wrap_check.CheckText) for box in boxes]
    check(all(lbl is not None and lbl.box() is box and lbl.text() and not box.text()
              for box, lbl in zip(boxes, labels)),
          "the six check boxes of the parameter forms wrap their text (wrap_check_row)")
    check(sim.lbl_dtmax.wordWrap() and opt._dtmax_row[0].wordWrap(),
          "both soil-limit captions wrap")
    english = [lbl.text() for lbl in labels]
    apply_language("de")
    wait(0.2)
    german = [lbl.text() for lbl in labels]
    apply_language("en")
    wait(0.2)
    check(german[0] != english[0] and [lbl.text() for lbl in labels] == english
          and boxes[0].accessibleName() == english[0],
          f"the wrapped texts follow a language change ({german[0][:40]}…)")


def check_screens():
    import gui.windows.project_window as project_window
    from gui.core.compute_bridge import ComputeBridge

    _wrapped_rows()
    apply_language("de")
    proposals = _U15Proposals(APP)
    APP.installTranslator(proposals)
    try:
        here = minwidth_report()
    finally:
        APP.removeTranslator(proposals)
        apply_language("en")
    check(here["simparams"] <= 480 and here["optimization"] <= 480,
          f"German 100 %: the parameter forms at most 480 px at their narrowest "
          f"(simulation {here['simparams']}, optimization {here['optimization']} px)")
    check(_subsurface_fits(here["subsurface"]),
          f"German 100 %: the Subsurface side card fits {here['subsurface']}")
    spread = {**_spread_lines(1000), **_spread_lines(1800)}
    check(len(spread) == 2 and all(spread.values()),
          f"the BHE window's spread labels are one line at 1000 and 1800 px {spread}")
    cmd = [sys.executable, "-B", os.path.abspath(__file__), "--minwidth", "130", "de"]
    big, output = None, ""
    try:
        done = subprocess.run(cmd, env=dict(os.environ), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=240, check=False)
        output = done.stdout + done.stderr
        lines = [line for line in done.stdout.splitlines() if line.startswith("MINWIDTH ")]
        big = json.loads(lines[-1][len("MINWIDTH "):]) if lines else None
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        output = str(exc)
    if big is None:
        print("      the subprocess gave no result:", output[-800:])
    check(big is not None and big["simparams"] <= 600 and big["optimization"] <= 600,
          f"German 130 % (subprocess): the parameter forms at most 600 px at their narrowest {big}")
    check(big is not None and big["spread"] and all(big["spread"].values()),
          f"German 130 %: the spread labels are one line {big and big['spread']}")
    check(big is not None and _subsurface_fits(big.get("subsurface")),
          f"German 130 %: the Subsurface side card fits with v, k_f, i and Darcy q "
          f"{big and big.get('subsurface')}")

    project_window.ComputeBridge = functools.partial(
        ComputeBridge, run_dir=os.path.join(TMP, "runs"))
    pw = project_window.ProjectWindow(copy.deepcopy(project.load_project(S2)), None)
    KEEP.append(pw)
    pw.resize(1366, 698)
    pw.show()
    wait(0.8)
    pw.show_array_dashboard("BHE system 1", pw.array1.array_states, 1)
    dash = pw._dashboards[1]
    dash.open_config_dialog()
    cfg = dash.config_dialog
    wait(1.5)
    page_scroll = cfg.content_scroll.verticalScrollBar().maximum()
    check(page_scroll == 0, f"System configuration at 1366 x 698 (100 %): the page does not scroll "
                            f"({page_scroll} px; left column {cfg.left_scroll.verticalScrollBar().maximum()} px)")
    if PNG_DIR:
        os.makedirs(PNG_DIR, exist_ok=True)
        pw.grab().save(os.path.join(PNG_DIR, "config_1366x698.png"))
    pw.resize(1920, 1010)
    wait(1.0)
    left = cfg.left_scroll.verticalScrollBar().maximum()
    check(left == 0, f"System configuration at 1920 x 1010: the left column does not scroll ({left} px)")
    cfg.leave_without_asking()
    wait(0.2)
    pw._reset_project_state()
    pw._closing_confirmed = True
    pw.close()
    pw.deleteLater()
    wait(0.3)


# --- 10: heat pump -------------------------------------------------------------------------
def check_heatpump():
    from gui.dialogs.heatpump_dialog import HeatPumpDialog

    dlg = HeatPumpDialog(Page())
    KEEP.append(dlg)
    show_at(dlg, 1100)
    check(not dlg.btn_hp.isVisibleTo(dlg) and dlg.cb_hp.property("libraryButton") is False,
          "Heat pump: the library button is hidden, the list has its own right corners")
    check(isinstance(dlg, leave_guard.GuardedForm), "Heat pump: a guarded form")
    dlg.close()


# --- 11: Darcy helper ----------------------------------------------------------------------
def check_darcy():
    key = groundwater.GROUNDWATER_DARCY_KEY
    proj = project.load_project(S1)
    states = proj["arrays"]["1"]
    page = Page(states)
    dlg = SubsurfaceDialog(page, initial_data=copy.deepcopy(states.get("subsurface") or {}))
    KEEP.append(dlg)
    dlg.chk_gw.setChecked(True)
    show_at(dlg, 1400)
    check(key not in dlg.collect_state() and not dlg.lbl_darcy.isVisible(),
          "Darcy: no key and no line at first")
    eff = gui_adapter.effective_soil_properties(dlg._collect_layers(), max_depth=dlg._own_depth())
    c_ground = eff[2]
    dlg.inp_darcy.setText("5.79e-8")
    dlg.inp_darcy.textEdited.emit("5.79e-8")
    settle(dlg, 2)
    expected = groundwater.velocity_text(5.79e-8 * groundwater.WATER_HEAT_CAPACITY / c_ground)
    check(dlg.inp_adv_v.text() == expected and abs(float(expected) - 1.0e-7) < 1e-10,
          f"Darcy: typing q fills v = {dlg.inp_adv_v.text()} (expected {expected}, "
          f"ρc of the ground {c_ground / 1e6:.4g} MJ/(m³·K))")
    line = dlg.lbl_darcy.text()
    check(dlg.lbl_darcy.isVisible() and "1.73" in line and "4.18" in line and "2.42" in line
          and "type q again" not in line,
          f"Darcy: the line shows the factor ({line})")
    check(dlg.collect_state().get(key) == "5.79e-8", "Darcy: the key holds q as typed")
    dlg.inp_adv_v.textEdited.emit("2e-7")
    settle(dlg, 2)
    check(dlg.inp_darcy.text() == "" and key not in dlg.collect_state()
          and not dlg.lbl_darcy.isVisible(),
          "Darcy: typing v clears q, the key and the line")
    data = copy.deepcopy(states.get("subsurface") or {})
    data.update({"gw_enabled": True, "adv_velocity": "1.5e-07", key: "5.79e-8"})
    dlg.load_state(data)
    settle(dlg, 2)
    line = dlg.lbl_darcy.text()
    check(dlg.inp_adv_v.text() == "1.5e-07" and "2.59" in line and "type q again" in line,
          f"Darcy: a loaded v stays, the line shows its factor and the hint ({line})")
    dlg.inp_darcy.setText("abc")
    dlg.inp_darcy.textEdited.emit("abc")
    settle(dlg, 2)
    levels = dlg._mark_subsurface_fields()
    check(dlg.inp_darcy.property("state") == "error" and "invalid" in levels
          and not dlg.lbl_darcy.isVisible(),
          f"Darcy: q 'abc' is invalid and blocks Save ({levels})")
    dlg.chk_gw.setChecked(False)
    check("invalid" not in dlg._mark_subsurface_fields(),
          "Darcy: a bad q does not block Save while Groundwater is off (the field is hidden)")
    dlg.close()


# --- 12: System configuration -> subsurface ---------------------------------------------------
def check_gwlink():
    from gui.dialogs.config_dialog import ConfigDialog

    key = groundwater.GROUNDWATER_DARCY_KEY
    stored = {"gw_enabled": True, "adv_direction_deg": "0", "adv_velocity": "1e-07", key: "5.79e-8"}
    changes = ConfigDialog.groundwater_changes(
        SimpleNamespace(_subsurface_gw=dict(stored), _gw=None, _gw_velocity=2e-7))
    check(changes.get(key) == "" and changes.get("adv_velocity") == "2e-07",
          f"a velocity changed in the panel clears the stored Darcy velocity ({changes})")
    plain = {k: v for k, v in stored.items() if k != key}
    changes = ConfigDialog.groundwater_changes(
        SimpleNamespace(_subsurface_gw=plain, _gw=None, _gw_velocity=2e-7))
    check(key not in changes, f"without a stored q no key ({changes})")
    changes = ConfigDialog.groundwater_changes(
        SimpleNamespace(_subsurface_gw=dict(stored), _gw=(True, 90.0), _gw_velocity=None))
    check(key not in changes and "adv_direction_deg" in changes,
          f"a direction change alone keeps q ({changes})")


def main():
    global PNG_DIR
    parser = argparse.ArgumentParser()
    parser.add_argument("--png", metavar="DIR")
    parser.add_argument("--part", default=",".join(PARTS))
    parser.add_argument("--minwidth", nargs=2, metavar=("SIZE", "LANG"))
    args = parser.parse_args()
    PNG_DIR = args.png
    if args.minwidth:
        if args.minwidth[1] == "de":
            APP.installTranslator(_U15Proposals(APP))  # the German proposals of U15
        print("MINWIDTH " + json.dumps(minwidth_report()))
        sys.stdout.flush()
        close_windows()
        os._exit(0)
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        parser.error(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
    t0 = time.perf_counter()
    timings = {}

    def run(name, title, func):
        if name not in parts:
            return None
        print(title)
        start = time.perf_counter()
        out = func()
        timings[name] = time.perf_counter() - start
        return out

    run("widget", "1. columns_for_width, default_plan, ResponsiveColumns", check_widget)
    sim = None
    if "forms" in parts:
        print("2/3/7. BHE window, Simulation and Optimization parameters (English)")
        start = time.perf_counter()
        check_bhe()
        sim = check_simparams()
        check_optparams()
        timings["forms"] = time.perf_counter() - start
    run("literals", "4. string literals and one-line translations", check_literals)

    def subsurface():
        example = project.load_project(EXAMPLE)
        first = next(v for v in example["arrays"].values() if v)
        sub = check_subsurface(first)
        other = sim
        if other is None:
            other = SimulationParametersDialog(Page(), limit_context={"fallback": gui_adapter.plant_limits({}, "opt"), "area": "no_area"})
            KEEP.append(other)
            show_at(other, 1000)
        check_german(sub, other)

    run("subsurface", "5. Subsurface", subsurface)
    run("roundtrip", "6. saved states written back", check_round_trip)
    run("guard", "8. guarded forms (S2_systemdesign, Beispielprojekt)", check_guard)
    run("screens", "9. small screens", check_screens)
    run("heatpump", "10. heat pump", check_heatpump)
    run("darcy", "11. Darcy helper", check_darcy)
    run("gwlink", "12. System configuration and the Darcy velocity", check_gwlink)
    print("\n" + ", ".join(f"{k} {v:.1f} s" for k, v in timings.items()))
    print(f"{time.perf_counter() - t0:.0f} s")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    close_windows()
    os._exit(1 if FAILED else 0)


def close_windows():
    """Close and delete every window before the process ends (with many windows still alive
    the offscreen process can crash while Windows unloads Qt).  No question may wait for a
    click here: the questions answer Discard / stop, a project window closes as confirmed."""
    leave_guard.ask_unsaved = lambda *_args, **_kwargs: leave_guard.DISCARD
    leave_guard.ask_project_close = lambda *_args, **_kwargs: leave_guard.DISCARD
    leave_guard.ask_stop_calculation = lambda *_args, **_kwargs: True
    for widget in QApplication.topLevelWidgets():
        if hasattr(widget, "_closing_confirmed"):
            widget._closing_confirmed = True
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    settle(None, 4)
    shutil.rmtree(TMP, ignore_errors=True)  # the photo and the run folder of parts 8 and 9


if __name__ == "__main__":
    main()
