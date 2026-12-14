# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the layer editing of the Subsurface window and of the shared table
pop-up (batch P1, unit U9: V-13, B-05, ROB-12 / B-08, V-02, WF-02 / WF-02b, V-21;
offscreen, about 40 s).

    python -B test/checks/layer_table_check.py                 # every part, English
    python -B test/checks/layer_table_check.py --lang de       # the same in German
    python -B test/checks/layer_table_check.py --part popup,menu

Parts:

* ``popup``: the layer table of ``test/stage_checks/S1_simulation.optigeos`` (3 layers, the
  2nd and 3rd marked as aquifers) opens with 4 rows (not 12); "Delete rows" is disabled
  without a selection; row 2 selected + "Delete rows" + Save keeps rows 1 and 3 with their
  aquifer marks and closes the pop-up; "Insert row" adds a row below the current one; the
  right-click menu inserts above, deletes the selected rows, copies and pastes; Ctrl+C copies
  the selected row; the material column offers the library names in an editable drop-down;
  the T-log pop-up opens with its rows plus one.
* ``paste``: Ctrl+V of a 2-row block (tab-separated, a decimal comma) at the empty row adds
  two layers (the comma stays as typed in the cell and is read as 2.0); semicolons and a
  header line are read.
* ``refuse``: two rows with the same final depth -> "Rows 2 and 3 have the same final depth
  70 m.", nothing applied, the pop-up stays open; a decreasing depth, a λ "abc" and a λ
  outside the limits are refused too; air from the library (λ 0.02) is accepted; a depth
  typed in the graphic onto the next boundary is refused.
* ``widths``: German at 100 / 115 / 130 % text (one process each): every visible button of
  the T-log, layer table and BHE-positions pop-ups is at least as wide as it needs, the
  pop-up at least as wide as its button row; the 10 thin layers of ``thin`` at that size.
* ``thin``: a log of 10 thin layers (0.5 / 3 / 6 / 9 / 12 / 30 / 34 / 60 / 64 / 100 m): no two
  depth boxes or drop-downs intersect, every layer is at least ``min_layer_px`` high, the
  depth axis is schematic, the dashed profile and the T-log get a point at every layer
  bottom, the temperature header starts right of the groundwater header; a proportional
  log (S1) is not schematic.
* ``menu``: the profile's right-click menu: split (the new layer copies material, λ, cᵥ and
  the aquifer mark), delete (refused for the only layer), add below (+10 m, no material:
  red), mark / unmark as aquifer (only while groundwater is on), assign a material; each
  emits ``layersChanged``; a double-click splits a layer; a boundary dragged onto the next
  one stops 0.5 m before it (the depth axis frozen during the drag); "+ Layer" adds a
  layer.
* ``v21``: in a temporary data folder an own material is marked "own" (property and tag),
  has "Edit…" / "Delete…" in its menu (a supplied material has none, and "Delete" is
  disabled for it); "Edit…" changes its values without a question; "Delete" asks
  ('Delete your material “…” from the library? …'): No keeps it, Yes removes it from the
  library and the list, and the layer that uses it keeps its name, λ and cᵥ.

``--lang de`` runs the parts in German (the new texts through the German proposals of the
hand-back until the translation file has them).  Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# ``--widths SIZE``: the subprocess of the part "widths" (another text size needs a new process)
_WIDTHS = None
if "--widths" in sys.argv:
    _WIDTHS = int(sys.argv[sys.argv.index("--widths") + 1])
# own folders: the check never reads or changes the user's settings, library or logs
TMP = tempfile.mkdtemp(prefix="optigeos_layer_table_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs")):
    os.environ[_key] = os.path.join(TMP, _sub)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")

from PySide6 import QtWebEngineWidgets  # noqa: E402,F401  (before the QApplication)
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTranslator  # noqa: E402
from PySide6.QtGui import QFontMetrics, QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetSelectionRange,
    QWidget,
)

APP = QApplication.instance() or QApplication([])

from database import initialize as initialize_database  # noqa: E402
from gui.core import gui_adapter, project, settings  # noqa: E402
from gui.core.i18n import apply_language  # noqa: E402
from gui.style import load_style, scale_app_font, set_text_size, text_scale  # noqa: E402

initialize_database()
settings.load()
APP.setStyle("Fusion")
set_text_size(_WIDTHS or 100)
scale_app_font(APP)
APP.setStyleSheet(load_style("app.qss", "buttons.qss"))

from gui.dialogs import table_popup  # noqa: E402
from gui.dialogs.subsurface_dialog import SubsurfaceDialog  # noqa: E402

PARTS = ("popup", "paste", "refuse", "widths", "thin", "menu", "v21")
S1 = os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos")
FAILED = []
KEEP = []  # pages and dialogs stay alive until the end
LANG = ["en"]
BOXES = []  # (kind, title, text) of every question / warning shown

THIN = [["0.5", "Sand, trocken"], ["3", "Kies, trocken"], ["6", "Kies, wassergesättigt"],
        ["9", "Sand, wassergesättigt"], ["12", "Ton/Schluff, wassergesättigt"], ["30", "Mergel"],
        ["34", "Sandstein"], ["60", "Ton/Schluff, wassergesättigt"], ["64", "Kalkstein"],
        ["100", "Granit"]]

# the German proposals of the new texts (hand-back U9) while app_de.qm does not have them
GERMAN = {
    "Ctrl+V pastes cells copied from a spreadsheet, Ctrl+C copies the selected rows; right-click for more. Save applies the changes and closes the table.": "Strg+V fügt aus einer Tabellenkalkulation kopierte Zellen ein, Strg+C kopiert die markierten Zeilen; Rechtsklick für mehr. Speichern übernimmt die Änderungen und schließt die Tabelle.",
    "Insert row": "Zeile einfügen",
    "Insert an empty row below the current row": "Leere Zeile unter der aktuellen Zeile einfügen",
    "Delete rows": "Zeilen löschen",
    "Delete the selected rows (also with the Delete key)": "Markierte Zeilen löschen (auch mit der Entf-Taste)",
    "Insert row above": "Zeile darüber einfügen",
    "Insert row below": "Zeile darunter einfügen",
    "Delete selected rows": "Markierte Zeilen löschen",
    "Paste": "Einfügen",
    "Please correct the table; nothing was applied:": "Bitte die Tabelle korrigieren; es wurde nichts übernommen:",
    "Rows %1 and %2 have the same final depth %3 m.": "Die Zeilen %1 und %2 haben dieselbe Endtiefe %3 m.",
    "Row %1 ends at %2 m, above row %3 (%4 m): the final depths must increase from top to bottom.": "Zeile %1 endet bei %2 m, oberhalb von Zeile %3 (%4 m): Die Endtiefen müssen von oben nach unten zunehmen.",
    "Row %1 – %2: %3 (“%4”)": "Zeile %1 – %2: %3 („%4“)",
    "Row %1 – %2: %3": "Zeile %1 – %2: %3",
    "Split layer here (at %1 m)": "Schicht hier teilen (bei %1 m)",
    "Delete layer %1 (%2)": "Schicht %1 löschen (%2)",
    "Add layer below (+10 m)": "Schicht darunter anfügen (+10 m)",
    "Mark as aquifer": "Als Grundwasserleiter markieren",
    "Unmark as aquifer": "Markierung als Grundwasserleiter entfernen",
    "Assign material": "Material zuweisen",
    "schematic depth scale": "schematischer Tiefenmaßstab",
    "+ Layer": "+ Schicht",
    "Edit…": "Bearbeiten…",
    "Delete…": "Löschen…",
    "own": "eigen",
    "Delete material": "Material löschen",
    "Delete your material “%1” from the library? Layers that use it keep their stored λ and cᵥ.": "Ihr Material „%1“ aus der Bibliothek löschen? Schichten, die es verwenden, behalten ihre gespeicherten Werte λ und cᵥ.",
    "Layer %1 must end between %2 m and %3 m (the ends of the layers above and below). To change the order, use the layer table.": "Schicht %1 muss zwischen %2 m und %3 m enden (den Enden der Schichten darüber und darunter). Um die Reihenfolge zu ändern, die Schichtentabelle verwenden.",
}


class _Proposals(QTranslator):
    """Translates the new texts of this unit into the German proposals (any context)."""

    def translate(self, context, source, disambiguation=None, n=-1):  # noqa: N802 (Qt API)
        """The proposal of ``source`` (None for every other text: the next translator; an
        empty string would count as a translation)."""
        del context, disambiguation, n
        return GERMAN.get(source)

    def isEmpty(self):  # noqa: N802 (Qt API)
        """Never empty."""
        return False


def text(source, *args):
    """``source`` in the check's language (the German proposal), ``%1``... filled in."""
    out = GERMAN.get(source, source) if LANG[0] == "de" else source
    for number, value in enumerate(args, start=1):
        out = out.replace(f"%{number}", str(value))
    return out


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==")


def settle(rounds=6):
    for _ in range(rounds):
        APP.processEvents()


class Page(QWidget):
    """A stand-in for the system page that opens the form (its states and name)."""

    def __init__(self, states=None, name="BHE system 1"):
        super().__init__()
        self.array_states = states if states is not None else {}
        self.array_name = name
        KEEP.append(self)


def load(path):
    """The project as the app reads it, not put on the recent-projects list."""
    add_recent, project.add_recent = project.add_recent, lambda _path: None
    try:
        return project.load_project(path)
    finally:
        project.add_recent = add_recent


def open_form(sub, states=None, size=(1280, 820)):
    """The Subsurface window with the subsurface ``sub``, shown."""
    page = Page(dict(states or {}, subsurface=sub))
    dlg = SubsurfaceDialog(page, initial_data=copy.deepcopy(sub), shared=True)
    KEEP.append(dlg)
    dlg.resize(*size)
    dlg.show()
    settle()
    return dlg


def s1_form():
    proj = load(S1)
    states = proj["arrays"]["1"]
    sub = copy.deepcopy(project.shared_subsurface(proj) or states.get("subsurface") or {})
    # the marks this check edits: layer 1 not, layers 2 and 3 marked (batch P2 ticked every
    # layer of the stored S1; the check keeps the mixed marks it was written for)
    sub["layer_gw"] = [False, True, True]
    return open_form(sub, states)


def close(dlg):
    if hasattr(dlg, "leave_without_asking"):
        dlg.leave_without_asking()
    dlg.close()
    settle(2)


def depths(profile):
    return [float(layer["depth"]) for layer in profile.layers]


def counter(signal):
    """A list that grows by one with every emission of ``signal``."""
    seen = []
    signal.connect(lambda *args: seen.append(args))
    return seen


def show_popup(pop):
    KEEP.append(pop)
    pop.show()
    settle()
    return pop


# --- popup --------------------------------------------------------------------------------
def part_popup():
    section("popup: rows, delete selected, insert, menu, copy, drop-down")
    dlg = s1_form()
    profile = dlg.profile
    check(depths(profile) == [30.0, 70.0, 120.0] and [l["gw"] for l in profile.layers] == [False, True, True],
          "S1: 3 layers 30 / 70 / 120 m, layers 2 and 3 marked as aquifers")
    changed = counter(profile.layersChanged)
    pop = show_popup(dlg.layer_table_popup())
    check(pop.table.rowCount() == 4, f"3 layers open with 4 rows ({pop.table.rowCount()})")
    check(pop.table.selectionMode() == QTableWidget.SelectionMode.ExtendedSelection,
          "selection: extended (click, Shift, Ctrl)")
    check(not pop.btn_delete.isEnabled(), "'Delete rows' is disabled without a selection")
    pop.table.selectRow(1)
    settle(2)
    check(pop.btn_delete.isEnabled(), "'Delete rows' is enabled with row 2 selected")
    pop.btn_delete.click()
    settle(2)
    kept = pop.rows()
    check([r[0] for r in kept] == ["30", "120"] and pop.table.rowCount() == 3,
          f"row 2 deleted, rows 1 and 3 kept, one empty row ({[r[0] for r in kept]}, "
          f"{pop.table.rowCount()} rows)")
    pop.btn_save.click()
    settle(2)
    check(not pop.isVisible() and pop.result() == QDialog.DialogCode.Accepted,
          "Save applies and closes the pop-up")
    check(depths(profile) == [30.0, 120.0] and [l["gw"] for l in profile.layers] == [False, True]
          and [l["material"] for l in profile.layers] == ["Ton/Schluff, wassergesättigt", "Granit"]
          and changed,
          f"the profile has layers 1 and 3 with their aquifer marks ({depths(profile)}, "
          f"{[l['gw'] for l in profile.layers]}), layersChanged emitted")

    pop = show_popup(dlg.layer_table_popup())
    pop.table.setCurrentCell(0, 0)
    pop.btn_insert.click()
    settle(2)
    check(pop.table.rowCount() == 4 and pop.table.currentRow() == 1
          and [r[0] for r in pop.rows()] == ["30", "120"]
          and not any((pop.table.item(1, c) or QLabel()).text() for c in range(4)),
          "'Insert row' adds an empty row below the current row and makes it current")
    y = pop.table.rowViewportPosition(2) + 3
    menu = pop.context_menu(QPoint(5, y))
    names = {a.objectName(): a for a in menu.actions() if a.objectName()}
    check(set(names) == {"insertAbove", "insertBelow", "deleteRows", "copy", "paste"},
          f"right-click menu: insert above / below, delete selected, copy, paste {sorted(names)}")
    check(names["insertAbove"].text() == text("Insert row above")
          and names["deleteRows"].text() == text("Delete selected rows"),
          f"menu texts ({names['insertAbove'].text()!r}, {names['deleteRows'].text()!r})")
    names["insertAbove"].trigger()
    settle(2)
    check(pop.table.rowCount() == 5 and pop.table.currentRow() == 2
          and (pop.table.item(3, 0) or QLabel()).text() == "120",
          "'Insert row above' on row 3 puts an empty row before it")
    pop.table.clearSelection()
    pop.table.setRangeSelected(QTableWidgetSelectionRange(1, 0, 2, 3), True)
    settle(2)
    menu = pop.context_menu(QPoint(5, pop.table.rowViewportPosition(1) + 3))
    [a for a in menu.actions() if a.objectName() == "deleteRows"][0].trigger()
    settle(2)
    check(pop.table.rowCount() == 3 and [r[0] for r in pop.rows()] == ["30", "120"],
          f"two selected empty rows deleted from the menu ({pop.table.rowCount()} rows)")
    pop.table.clearSelection()
    pop.table.selectRow(0)
    QGuiApplication.clipboard().setText("")
    QTest.keyClick(pop.table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    copied = QGuiApplication.clipboard().text()
    check(copied.startswith("30\tTon/Schluff, wassergesättigt\t") and "\n" not in copied,
          f"Ctrl+C copies the selected row ({copied!r})")
    delegate = pop.table.itemDelegateForColumn(1)
    editor = delegate.createEditor(pop.table.viewport(), QStyleOptionViewItem(),
                                   pop.table.model().index(0, 1)) if delegate else None
    library = sorted(gui_adapter.load_materials())
    items = [editor.itemText(i) for i in range(editor.count())] if isinstance(editor, QComboBox) else []
    check(isinstance(editor, QComboBox) and editor.isEditable() and items == library,
          f"the material column offers the {len(library)} library names in an editable drop-down")
    pop.btn_close.click()
    settle(2)
    check(depths(profile) == [30.0, 120.0], "Close applies nothing")

    dlg.profile.set_tlog([["0", "10"], ["50", "11"], ["100", "12"]])
    tlog = show_popup(dlg.tlog_table_popup())
    check(tlog.table.rowCount() == 4 and tlog.table.itemDelegateForColumn(1) is None,
          f"the T-log pop-up: its 3 rows plus one, no drop-down ({tlog.table.rowCount()} rows)")
    tlog.btn_close.click()
    empty = show_popup(table_popup._TablePopup(dlg, "T", ["a", "b"], [], on_save=lambda r: None))  # pylint: disable=protected-access
    check(empty.table.rowCount() == 3, f"an empty table opens with 3 rows ({empty.table.rowCount()})")
    empty.done(0)
    close(dlg)


# --- paste --------------------------------------------------------------------------------
def part_paste():
    section("paste: Ctrl+V of a block")
    dlg = s1_form()
    profile = dlg.profile
    pop = show_popup(dlg.layer_table_popup())
    pop.table.setCurrentCell(3, 0)
    pop.table.setFocus()
    QGuiApplication.clipboard().setText("140\tKies, trocken\n160\tSand, wassergesättigt\t2,0\t\n")
    QTest.keyClick(pop.table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    settle(2)
    rows = pop.rows()
    check(len(rows) == 5 and pop.table.rowCount() == 6 and rows[4][:3] == ["160", "Sand, wassergesättigt", "2,0"],
          f"Ctrl+V of 2 rows adds two rows, the decimal comma stays as typed ({rows[3:]})")
    pop.btn_save.click()
    settle(2)
    lam_kies = gui_adapter.material_defaults("Kies, trocken")[0]
    check(depths(profile) == [30.0, 70.0, 120.0, 140.0, 160.0]
          and [l["gw"] for l in profile.layers] == [False, True, True, False, False]
          and profile.layers[4]["lam"] == 2.0 and profile.layers[3]["lam"] == lam_kies,
          f"two layers added, the marks kept, '2,0' read as 2.0 ({depths(profile)})")
    block = table_popup._split_block("1;2,5\r\n3;4\n\n")  # pylint: disable=protected-access
    check(block == [["1", "2,5"], ["3", "4"]], f"semicolons: {block}")
    block = table_popup._without_header(table_popup._split_block("Tiefe\tMaterial\n10\tSand"))  # pylint: disable=protected-access
    check(block == [["10", "Sand"]], f"a header line is dropped: {block}")
    close(dlg)


# --- refuse -------------------------------------------------------------------------------
def part_refuse():
    section("refuse: equal or decreasing depths, bad λ (ROB-12 / B-08)")
    dlg = s1_form()
    profile = dlg.profile
    before = copy.deepcopy(profile.layers)
    pop = show_popup(dlg.layer_table_popup())

    def save_and_message():
        BOXES.clear()
        applied = pop._save()  # pylint: disable=protected-access
        settle(2)
        shown = [t for kind, _title, t in BOXES if kind == "warning"]
        return applied, (shown[0] if shown else "")

    pop.table.item(2, 0).setText("70")
    applied, message = save_and_message()
    wanted = text("Rows %1 and %2 have the same final depth %3 m.", 2, 3, 70)
    check(not applied and wanted in message and pop.isVisible()
          and profile.layers == before,
          f"equal depths: '{wanted}', nothing applied, the pop-up stays open")
    check(message.startswith(text("Please correct the table; nothing was applied:")),
          "the message says that nothing was applied")
    pop.table.item(2, 0).setText("50")
    applied, message = save_and_message()
    wanted = text("Row %1 ends at %2 m, above row %3 (%4 m): the final depths must increase from top to bottom.", 3, 50, 2, 70)
    check(not applied and wanted in message and profile.layers == before,
          f"a decreasing depth is refused ('{wanted[:40]}…')")
    pop.table.item(2, 0).setText("120")
    pop.table.item(1, 2).setText("abc")
    applied, message = save_and_message()
    check(not applied and "λ" in message and "abc" in message
          and profile.layers == before,
          f"λ 'abc' is refused ({message.splitlines()[-1] if message else ''})")
    pop.table.item(1, 2).setText("0.05")
    applied, message = save_and_message()
    check(not applied and "λ" in message and "0.1" in message and profile.layers == before,
          f"λ 0.05 (below 0.1 W/(m·K)) is refused ({message.splitlines()[-1] if message else ''})")
    air = next(name for name in gui_adapter.load_materials() if name.startswith("Luft"))
    lam, cv = gui_adapter.material_defaults(air)
    pop.table.item(1, 1).setText(air)
    pop.table.item(1, 2).setText(gui_adapter.layer_value_text(lam))
    pop.table.item(1, 3).setText(gui_adapter.layer_value_text(cv))
    applied, message = save_and_message()
    check(applied and not message and profile.layers[1]["material"] == air
          and profile.layers[1]["lam"] == lam,
          f"air with the library's λ {lam} (outside the limits) is accepted ({message[:60]})")
    # the graphic refuses a typed depth on the next boundary
    edit = profile._depth_edits[0]  # pylint: disable=protected-access
    edit.setText("70")
    edit.editingFinished.emit()
    settle(2)
    wanted = text("Layer %1 must end between %2 m and %3 m (the ends of the layers above and below). To change the order, use the layer table.", 1, 0, 70)
    check(depths(profile) == [30.0, 70.0, 120.0] and edit.text() == "30"
          and profile.last_refusal == wanted,
          f"a depth typed onto the next boundary is refused ({profile.last_refusal[:50]}…)")
    edit.setText("45")
    edit.editingFinished.emit()
    settle(2)
    check(depths(profile) == [45.0, 70.0, 120.0], "a typed depth between the neighbours is taken")
    pop.done(0)
    close(dlg)


# --- widths -------------------------------------------------------------------------------
def _width_report():
    """``{name: [(text, width, needed), ...], ...}`` of the pop-ups at this text size."""
    host = Page()
    host.resize(1200, 800)
    host.show()
    dlg = s1_form()
    out = {}
    for name, pop in (
        ("tlog", dlg.tlog_table_popup()),
        ("layers", dlg.layer_table_popup()),
        ("positions", table_popup._TablePopup(  # pylint: disable=protected-access
            host, "BHE", ["Name", "X [m]", "Y [m]"], [["BHE-1", "0", "0"]],
            on_save=lambda rows: None)),
    ):
        show_popup(pop)
        buttons = [b for b in pop.findChildren(QPushButton) if b.isVisible()]
        out[name] = {
            "buttons": [(b.text(), b.width(), b.sizeHint().width()) for b in buttons],
            "popup": (pop.width(), pop.layout().sizeHint().width()),
        }
        pop.done(0)
    close(dlg)
    return out


def _thin_report():
    """The geometry checks of the thin layers at this text size."""
    sub = {"layers": copy.deepcopy(THIN), "t0": "10", "qgeo": "0.06", "gw_enabled": True,
           "adv_velocity": "1e-7", "adv_direction_deg": "90",
           "tlog": [["0", "10"], ["50", "11.5"], ["100", "13"]],
           "layer_gw": [False, False, True, True, False, False, True, False, False, False]}
    dlg = open_form(sub)
    profile = dlg.profile
    profile.grab()  # painted once: the header positions
    boxes = [("depth", i, e.geometry()) for i, e in enumerate(profile._depth_edits)]  # pylint: disable=protected-access
    boxes += [("material", i, c.geometry()) for i, c in enumerate(profile._mat_combos)]  # pylint: disable=protected-access
    hits = [(a[0], a[1], b[0], b[1]) for k, a in enumerate(boxes) for b in boxes[k + 1:]
            if a[2].intersects(b[2])]
    ys = [profile._TOP] + [profile._y_of(l["depth"]) for l in profile.layers]  # pylint: disable=protected-access
    thinnest = min(b - a for a, b in zip(ys, ys[1:]))
    inside = all(profile.rect().contains(g) for _k, _i, g in boxes)
    used = profile._with_knots(profile._used_samples())  # pylint: disable=protected-access
    measured = profile._with_knots(profile._tlog_samples())  # pylint: disable=protected-access
    bottoms = [float(l["depth"]) for l in profile.layers[:-1]]
    knots = all(any(abs(d - b) < 1e-9 for d, _t in used) for b in bottoms) and all(
        any(abs(d - b) < 1e-9 for d, _t in measured) for b in bottoms)
    font = profile.font()
    font.setPointSizeF(9 * text_scale())
    font.setBold(True)
    gw_right = profile._GW_X - 34 + QFontMetrics(font).horizontalAdvance(profile.tr("Groundwater"))  # pylint: disable=protected-access
    out = {
        "overlaps": hits,
        "thinnest": round(thinnest, 1),
        "min_px": profile.min_layer_px(),
        "schematic": profile.is_schematic(),
        "inside": inside,
        "knots": knots,
        "headers": (gw_right, profile._tlog_left),  # pylint: disable=protected-access
    }
    close(dlg)
    return out


def _thin_checks(report, label):
    check(not report["overlaps"], f"{label}: no two depth boxes / drop-downs intersect {report['overlaps'][:4]}")
    check(report["thinnest"] >= report["min_px"] - 1 and report["min_px"] >= 30,
          f"{label}: every layer at least {report['min_px']} px high (thinnest {report['thinnest']} px)")
    check(report["schematic"] and report["inside"], f"{label}: a schematic depth axis, every box inside the profile")
    check(report["knots"], f"{label}: the dashed profile and the T-log have a point at every layer bottom")
    gw_right, tlog_left = report["headers"]
    check(tlog_left > gw_right, f"{label}: 'Temperature (°C)' starts right of 'Groundwater' ({gw_right} < {tlog_left})")


def part_widths():
    section("widths: German buttons at 100 / 115 / 130 % text (one process each)")
    for size in (100, 115, 130):
        env = dict(os.environ)
        env.pop("OPTIGEOS_DATA_DIR", None)
        env.pop("OPTIGEOS_LOG_DIR", None)
        out = subprocess.run(
            [sys.executable, "-B", os.path.abspath(__file__), "--widths", str(size), "--lang", "de"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
            timeout=240, check=False,
        )
        line = next((l for l in out.stdout.splitlines() if l.startswith("WIDTHS ")), None)
        if line is None:
            check(False, f"{size} %: the subprocess gave no result ({out.returncode}) {out.stderr[-400:]}")
            continue
        report = json.loads(line[len("WIDTHS "):])
        for name, entry in report["widths"].items():
            cut = [(t, w, n) for t, w, n in entry["buttons"] if w < n]
            width, need = entry["popup"]
            check(not cut and width >= need,
                  f"{size} %, {name}: no button cut, pop-up {width} px >= its row {need} px "
                  f"{cut or [(t, w) for t, w, _n in entry['buttons']]}")
        _thin_checks(report["thin"], f"{size} %, 10 thin layers")


# --- thin ---------------------------------------------------------------------------------
def part_thin():
    section("thin: 10 thin layers on a schematic depth axis (WF-02b)")
    _thin_checks(_thin_report(), "100 %")
    dlg = s1_form()
    check(not dlg.profile.is_schematic(), "S1 (30 / 70 / 120 m) stays proportional")
    close(dlg)


# --- menu ---------------------------------------------------------------------------------
def _menu_actions(menu):
    actions = {a.objectName(): a for a in menu.actions() if a.objectName()}
    subs = [m for m in menu.findChildren(QMenu) if m.objectName() == "assignMaterial"]
    return actions, (subs[0] if subs else None)


def _mid(profile, index):
    top = profile._y_of(profile.layer_top(index))  # pylint: disable=protected-access
    return int((top + profile._y_of(profile.layers[index]["depth"])) / 2)  # pylint: disable=protected-access


def part_menu():
    section("menu: the profile's right-click menu, double-click, drag (V-02, ROB-12)")
    dlg = s1_form()
    profile = dlg.profile
    changed = counter(profile.layersChanged)
    y = _mid(profile, 1)
    menu = profile.context_menu(QPoint(150, y))
    actions, assign = _menu_actions(menu)
    check({"splitLayer", "deleteLayer", "addLayer", "toggleAquifer"} <= set(actions)
          and assign is not None and len(assign.actions()) == len(profile.materials),
          f"menu on layer 2: split, delete, add below, aquifer, assign material {sorted(actions)}")
    depth = round(profile._depth_at(y), 1)  # pylint: disable=protected-access
    check(actions["splitLayer"].text() == text("Split layer here (at %1 m)", f"{depth:g}")
          and actions["deleteLayer"].text() == text("Delete layer %1 (%2)", 2, "Sandstein")
          and actions["toggleAquifer"].text() == text("Unmark as aquifer"),
          f"texts: {actions['splitLayer'].text()!r}, {actions['deleteLayer'].text()!r}, "
          f"{actions['toggleAquifer'].text()!r}")
    old = dict(profile.layers[1])
    count = len(changed)
    actions["splitLayer"].trigger()
    settle(2)
    upper, lower = profile.layers[1], profile.layers[2]
    check(depths(profile) == [30.0, depth, 70.0, 120.0]
          and all(upper[k] == old[k] for k in ("material", "lam", "cv", "gw"))
          and lower == old and len(changed) == count + 1,
          f"split at {depth:g} m: the new layer copies material, λ, cᵥ and the aquifer mark")
    menu = profile.context_menu(QPoint(150, _mid(profile, 1)))
    actions, _assign = _menu_actions(menu)
    count = len(changed)
    actions["deleteLayer"].trigger()
    settle(2)
    check(depths(profile) == [30.0, 70.0, 120.0] and len(changed) == count + 1,
          "delete layer 2: the layer below moves up to its top")
    count = len(changed)
    actions["addLayer"].trigger()
    settle(2)
    dlg._update_effective()  # pylint: disable=protected-access
    combo = profile._mat_combos[-1]  # pylint: disable=protected-access
    check(depths(profile) == [30.0, 70.0, 120.0, 130.0] and profile.layers[-1]["material"] == ""
          and combo.property("state") == "error" and len(changed) == count + 1,
          "add layer below: +10 m, no material yet (its drop-down is red)")
    profile.delete_layer(3)
    menu = profile.context_menu(QPoint(150, _mid(profile, 0)))
    actions, assign = _menu_actions(menu)
    check(actions["toggleAquifer"].text() == text("Mark as aquifer"), "layer 1: 'Mark as aquifer'")
    count = len(changed)
    actions["toggleAquifer"].trigger()
    check(profile.layers[0]["gw"] is True and len(changed) == count + 1, "marked as an aquifer")
    profile.toggle_aquifer(0)
    check(profile.layers[0]["gw"] is False, "and unmarked again")
    granite = [a for a in assign.actions() if a.text() == "Granit"]
    count = len(changed)
    granite[0].trigger()
    settle(2)
    check(profile.layers[0]["material"] == "Granit"
          and profile.layers[0]["lam"] == gui_adapter.material_defaults("Granit")[0]
          and len(changed) == count + 1,
          "assign material: Granit with its library λ")
    dlg.chk_gw.setChecked(False)
    settle(2)
    actions, _assign = _menu_actions(profile.context_menu(QPoint(150, _mid(profile, 0))))
    check("toggleAquifer" not in actions, "groundwater off: no aquifer action")
    dlg.chk_gw.setChecked(True)
    # double-click in a layer splits it
    count = len(changed)
    QTest.mouseDClick(profile, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      QPoint(92, _mid(profile, 2)))
    settle(2)
    check(len(profile.layers) == 4 and profile.layers[2]["material"] == "Granit"
          and profile.layers[3]["material"] == "Granit" and len(changed) > count,
          f"a double-click splits layer 3 ({depths(profile)})")
    profile.delete_layer(2)
    # a boundary dragged onto the next one stops before it
    handle = profile._handle_rect(0).center()  # pylint: disable=protected-access
    QTest.mousePress(profile, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, handle)
    frozen = profile._frozen_map is not None  # pylint: disable=protected-access
    target = QPoint(handle.x(), int(profile._y_of(70.0)) + 2)  # pylint: disable=protected-access
    QTest.mouseMove(profile, target)
    settle(2)
    during = depths(profile)
    QTest.mouseRelease(profile, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
    settle(2)
    check(frozen and during[0] == 69.5 and depths(profile)[0] == 69.5
          and profile._frozen_map is None,  # pylint: disable=protected-access
          f"a boundary dragged onto the next one stops 0.5 m before it ({during[:2]}), the axis "
          f"is frozen while dragging")
    # the only layer cannot be deleted
    profile.set_layers([["100", "Granit"]])
    actions, _assign = _menu_actions(profile.context_menu(QPoint(150, _mid(profile, 0))))
    check(not actions["deleteLayer"].isEnabled() and not profile.delete_layer(0)
          and len(profile.layers) == 1,
          "the only layer: 'Delete layer' disabled and refused")
    count = len(changed)
    dlg.btn_add_layer.click()
    settle(2)
    check(depths(profile) == [100.0, 110.0] and len(changed) == count + 1,
          f"'+ Layer' adds a layer of 10 m below ({dlg.btn_add_layer.text()!r})")
    hint = dlg.lbl_profile_hint
    check(hint.isVisible() and "▶" in hint.text() and dlg.btn_strat_table.isVisible()
          and dlg.btn_strat_table.parentWidget() is dlg._profile_card,  # pylint: disable=protected-access
          "the hint line and 'Layer table' are in the profile card")
    close(dlg)


# --- v21 ----------------------------------------------------------------------------------
def _button(dlg, name):
    return next((b for b in dlg._lib_buttons if b.text() == name), None)  # pylint: disable=protected-access


def part_v21():
    section("v21: own library materials (temporary data folder)")
    own = "Mein Ton (Prüfung)"
    gui_adapter.save_material(own, 1.9, 2.4)
    dlg = s1_form()
    mine, granite = _button(dlg, own), _button(dlg, "Granit")
    tags = [w.text() for w in mine.findChildren(QLabel) if w.objectName() == "libOwnTag"] if mine else []
    check(mine is not None and mine.property("own") == "true" and tags == [text("own")],
          f"the own material is marked (property own, tag {tags})")
    check(granite is not None and granite.property("own") != "true"
          and not granite.findChildren(QLabel, "libOwnTag"),
          "a supplied material is not marked")
    check(dlg.library_menu("Granit") is None, "a supplied material has no Edit / Delete menu")
    menu = dlg.library_menu(own)
    names = sorted(a.objectName() for a in menu.actions()) if menu else []
    check(names == ["deleteMaterial", "editMaterial"]
          and [a.text() for a in menu.actions()] == [text("Edit…"), text("Delete…")],
          f"the own material's menu: Edit… / Delete… {names}")
    granite.click()
    settle(2)
    check(not dlg.btn_delete_material.isEnabled() and not dlg.btn_edit_material.isEnabled(),
          "'Delete' and 'Edit…' are disabled while a supplied material is selected")
    mine.click()
    settle(2)
    check(dlg.btn_delete_material.isEnabled() and dlg.btn_edit_material.isEnabled(),
          "'Delete' and 'Edit…' are enabled while the own material is selected")
    # Edit…: the stored values, the name fixed, saved without a question
    form = dlg._material_form(own)  # pylint: disable=protected-access
    KEEP.append(form)
    check(form.inp_name.text() == own and form.inp_name.isReadOnly() and form.inp_lam.text() == "1.9",
          "Edit…: the form shows the stored values, the name cannot be changed")
    form.inp_lam.setText("2.1")
    form.inp_lam.textEdited.emit("2.1")
    BOXES.clear()
    form.btn_save.click()
    settle(2)
    check(not BOXES and gui_adapter.material_defaults(own)[0] == 2.1,
          "Edit… saves the new λ 2.1 without a question")
    # a layer that uses it
    profile = dlg.profile
    profile.assign_material(0, own)
    lam, cv = profile.layers[0]["lam"], profile.layers[0]["cv"]
    _button(dlg, own).click()
    settle(2)
    ANSWER[0] = QMessageBox.StandardButton.No
    BOXES.clear()
    dlg.btn_delete_material.click()
    settle(2)
    asked = [t for kind, _title, t in BOXES if kind == "question"]
    wanted = text("Delete your material “%1” from the library? Layers that use it keep their stored λ and cᵥ.", own)
    check(asked == [wanted] and own in gui_adapter.load_materials(),
          f"Delete asks ('{asked[0][:50] if asked else ''}…'); No keeps the material")
    ANSWER[0] = QMessageBox.StandardButton.Yes
    dlg.btn_delete_material.click()
    settle(2)
    check(own not in gui_adapter.load_materials() and _button(dlg, own) is None
          and own not in profile.materials,
          "Yes deletes it from the library and from the list")
    combo = profile._mat_combos[0]  # pylint: disable=protected-access
    check(profile.layers[0]["material"] == own and profile.layers[0]["lam"] == lam == 2.1
          and profile.layers[0]["cv"] == cv and combo.currentText() == own
          and dlg.collect_state()["layers"][0][:3] == ["30", own, "2.1"],
          "the layer keeps the name and its stored λ / cᵥ")
    check(not dlg.btn_delete_material.isEnabled() and profile.armed_material is None,
          "nothing is selected any more; 'Delete' is disabled")
    close(dlg)


ANSWER = [QMessageBox.StandardButton.Yes]


def _patch_boxes():
    """No box may wait for a click: they are recorded and answered."""

    def question(_parent, title, body, *_args, **_kwargs):
        BOXES.append(("question", title, body))
        return ANSWER[0]

    def warning(_parent, title, body, *_args, **_kwargs):
        BOXES.append(("warning", title, body))
        return QMessageBox.StandardButton.Ok

    def information(_parent, title, body, *_args, **_kwargs):
        BOXES.append(("information", title, body))
        return QMessageBox.StandardButton.Ok

    QMessageBox.question = question
    QMessageBox.warning = warning
    QMessageBox.information = information


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", default=",".join(PARTS))
    parser.add_argument("--lang", default="en", choices=("en", "de"))
    parser.add_argument("--widths", type=int, default=None)
    args = parser.parse_args()
    LANG[0] = args.lang
    apply_language(args.lang)
    if args.lang == "de":
        APP.installTranslator(_Proposals(APP))
    _patch_boxes()
    if args.widths:
        report = {"widths": _width_report(), "thin": _thin_report()}
        print("WIDTHS " + json.dumps(report, ensure_ascii=False))
        sys.stdout.flush()
        close_windows()
        os._exit(0)
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        parser.error(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
    start = time.perf_counter()
    for name, func in (("popup", part_popup), ("paste", part_paste), ("refuse", part_refuse),
                       ("widths", part_widths), ("thin", part_thin), ("menu", part_menu),
                       ("v21", part_v21)):
        if name in parts:
            func()
    print(f"\n{time.perf_counter() - start:.1f} s, language {args.lang}")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    close_windows()
    os._exit(1 if FAILED else 0)


def close_windows():
    """Close and delete every window before the process ends."""
    for widget in QApplication.topLevelWidgets():
        if hasattr(widget, "leave_without_asking"):
            widget.leave_without_asking()
        if hasattr(widget, "_closing_confirmed"):
            widget._closing_confirmed = True  # pylint: disable=protected-access
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    settle(4)
    shutil.rmtree(TMP, ignore_errors=True)  # the temporary data and log folders


if __name__ == "__main__":
    main()
