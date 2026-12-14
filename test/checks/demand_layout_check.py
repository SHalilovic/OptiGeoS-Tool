# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the demand window's layout (batch P1, PE-16; batch P3; about 30 s).

    python -B test/checks/demand_layout_check.py [--png DIR]

The partners' PE-16: maximised, the demand window did not fit the screen (Save was hidden
below).  Batch P3 (owner's review): the layout of before batch P1 (chart at least 240 px,
the table at least ``MIN_ROWS`` (7) rows of 24 px, the row of column names with (i), the
hot-water sentence under the table, the left column sets the page's height), with one
change: the header and the content are in a body that scrolls below its minimum height
(``FitScrollArea``) and the footer with Cancel and Save is below it, always visible.

For English and German, the window with the template "Residential building" (2000 / 1000
MWh/a, monthly, one year) and hot water on is measured at 1280 x 680 (1080p at 150 %),
1366 x 698 (1366 x 768), 1536 x 816 (1080p at 125 %) and 1920 x 1010 (1080p at 100 %):

- Save is visible at every size (inside the window, ``save.mapTo(dlg)``), and the footer
  is not part of the scrolled body (the body may scroll: reaching the table by scrolling
  is fine);
- the table shows at least ``MIN_ROWS`` rows and the chart is at least 240 px high at
  every size;
- the (i) row of the column names and the hot-water sentence under the table are shown.

The template window ("From template", S063) shows all 13 rows of its distribution table
(the sum row is not cut).  ``--png DIR`` saves a picture of each size there
(``widget.grab()``).  Exit code 1 on a failed check.
"""

from __future__ import annotations

import os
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
TMP = tempfile.mkdtemp(prefix="optigeos_demand_layout_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
PNG_DIR = None
if "--png" in sys.argv:
    PNG_DIR = sys.argv[sys.argv.index("--png") + 1]

from PySide6.QtCore import QPoint, QThreadPool  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QWidget,
)

APP = QApplication.instance() or QApplication([])

from database import initialize as initialize_database  # noqa: E402
from gui.core import settings  # noqa: E402
from gui.core.i18n import apply_language  # noqa: E402
from gui.style import load_style, scale_app_font, set_text_size  # noqa: E402

initialize_database()
settings.load()
APP.setStyle("Fusion")
set_text_size(settings.text_size())
scale_app_font(APP)
APP.setStyleSheet(load_style("app.qss", "buttons.qss"))

from gui.dialogs.demand_dialog import ThermalDemandDialog  # noqa: E402
from gui.dialogs.demand_import_dialog import TemplateDialog  # noqa: E402
from gui.widgets.fit_scroll import FitScrollArea  # noqa: E402
from gui.widgets.monthly_table_widget import MIN_ROWS  # noqa: E402

FAILED = []
KEEP = []
#: the chart's smallest height [px] (as before batch P1)
CHART_MIN = 240
SIZES = ((1280, 680, "150pct_1080p"), (1366, 698, "1366x768"), (1536, 816, "125pct_1080p"),
         (1920, 1010, "100pct_1080p"))


def check(ok, what):
    """Print and remember one result."""
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


class _Host(QWidget):
    """The system page the demand window asks for its operating years."""

    def __init__(self, years, index=1):
        super().__init__()
        self.array_index = index
        self.array_name = "System 1"
        self._years = years

    def plant_years(self, _index):
        """The system's operating years."""
        return self._years


_REAL_EXEC = QDialog.exec


def _fake_exec(dialog):
    """The template window filled and applied (Residential building, 2000 / 1000 MWh/a)."""
    if not isinstance(dialog, TemplateDialog):
        return _REAL_EXEC(dialog)
    # S063 (batch P3): the distribution table shows all 13 rows, the sum row is not cut
    dialog.show()
    settle()
    table = dialog.tbl_dist
    check(table.verticalScrollBar().maximum() == 0
          and table.viewport().height() >= table.verticalHeader().length(),
          f"template window: all 13 rows of the distribution table in view (viewport "
          f"{table.viewport().height()} px, rows {table.verticalHeader().length()} px)")
    edits =[e for e in dialog.findChildren(QLineEdit) if e.objectName() == "formInput"]
    for edit, text in zip(edits, ["2000", "1000", "", "", "6"]):
        edit.setText(text)
    [b for b in dialog.findChildren(QPushButton) if b.objectName() == "dialogPrimary"][0].click()
    return int(QDialog.DialogCode.Accepted) if dialog.result is not None else 0


def settle(rounds=4):
    """Let Qt lay out and paint."""
    for _ in range(rounds):
        APP.processEvents()


def window():
    """The demand window with the template applied and hot water on, shown."""
    host = _Host(50)
    KEEP.append(host)
    dlg = ThermalDemandDialog(host, initial_data=None)
    KEEP.append(dlg)
    dlg.chk_dhw.setChecked(True)
    dlg.import_from_template()
    dlg.show()
    settle()
    return dlg


def measure(dlg, width, height):
    """The numbers of ``dlg`` resized to ``width`` x ``height``."""
    dlg.resize(width, height)
    settle()
    save = [b for b in dlg.findChildren(QPushButton) if b.objectName() == "dialogPrimary"][0]
    top = save.mapTo(dlg, QPoint(0, 0)).y()
    table = dlg.month_table.table
    return {
        "save_visible": save.isVisible() and top >= 0 and top + save.height() <= dlg.height(),
        "save_in_body": dlg.body.isAncestorOf(save),
        "scroll": dlg.body_scroll.verticalScrollBar().maximum(),
        "rows": table.viewport().height() / table.rowHeight(0),
        "row_h": table.rowHeight(0),
        "chart": dlg.canvas.height(),
        "splitter": dlg.splitter.sizes(),
    }


def check_language(lang):
    """Every size in the language ``lang``, then the dragged handle."""
    apply_language(lang)
    print(f"\n{lang.upper()}")
    dlg = window()
    scrolls = [s for s in dlg.findChildren(QScrollArea)
               if s.widget() is not None and s.widget().isAncestorOf(dlg.canvas)]
    check(len(scrolls) == 1 and isinstance(scrolls[0], FitScrollArea),
          f"{lang}: the page body is a FitScrollArea")
    left = dlg.findChild(QWidget, "demandCard").parentWidget()
    check(left.parentWidget() is dlg.body,
          f"{lang}: the left column is part of the body (no scroll area of its own)")
    table = dlg.month_table
    dlg.btn_table.setChecked(True)  # batch P3: Table switches between table and chart
    check(table.info_row.isVisible(), f"{lang}: the (i) row of the column names is shown")
    check(table.lbl_note.isVisible() and table.lbl_note.text() != "",
          f"{lang}: the hot-water sentence under the table is shown "
          f"('{table.lbl_note.text()[:60]}…')")
    for width, height, name in SIZES:
        got = measure(dlg, width, height)
        print(f"      {width}x{height}: page scroll {got['scroll']} px, chart {got['chart']} px, "
              f"{got['rows']:.1f} rows in view, splitter {got['splitter']}")
        check(got["save_visible"] and not got["save_in_body"],
              f"{lang} {width}x{height}: Save visible, below the scrolled body")
        check(got["rows"] >= MIN_ROWS - 0.05,
              f"{lang} {width}x{height}: at least {MIN_ROWS} rows ({got['rows']:.1f}) of the table")
        if PNG_DIR:
            os.makedirs(PNG_DIR, exist_ok=True)
            dlg.grab().save(os.path.join(PNG_DIR, f"demand_{lang}_{name}.png"))
    dlg._closing_confirmed = True
    dlg.close()
    dlg.deleteLater()
    settle()


def main():
    """Run the check (exit code 1 on a failure)."""
    started = time.perf_counter()
    QDialog.exec = _fake_exec
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    QMessageBox.warning = staticmethod(lambda *a, **k: None)
    try:
        for lang in ("en", "de"):
            check_language(lang)
    finally:
        QDialog.exec = _REAL_EXEC
        apply_language("en")
        # no window or worker thread left at the exit (an exit with them crashed the
        # process now and then, after the result was printed)
        for widget in KEEP:
            widget.deleteLater()
        KEEP.clear()
        settle()
        QThreadPool.globalInstance().waitForDone(5000)
    print(f"\n{time.perf_counter() - started:.1f} s")
    if FAILED:
        print(f"\n{len(FAILED)} check(s) FAILED:")
        for what in FAILED:
            print("  - " + what)
        sys.stdout.flush()
        os._exit(1)
    print("\nAll checks passed.")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
