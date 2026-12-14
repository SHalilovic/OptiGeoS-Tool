# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Läufe / Simulationen — the run-queue overview window.

Lists all simulation/optimization runs known to the shared ComputeBridge with
live status and progress, and lets the user cancel a run.  Statuses map to the
backend's queue states (pending / running / done / error / cancelled).

Not yet supported by the threaded backend (shown as disabled / noted):
pausing and re-prioritising queued runs — these need a QProcess/priority-queue
backend, a documented follow-up.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
)
from PySide6.QtGui import QColor

from gui.core.i18n import bind
from gui.style import scale_fonts
from gui.widgets.controls import title_label
from gui.core import ui_utils

_STATUS_COLORS = {
    "pending": "#FFF9C4",
    "running": "#BBDEFB",
    "done": "#C8E6C9",
    "error": "#FFCDD2",
    "cancelled": "#E0E0E0",
}
_COLS = ["ID", "BHE system / name", "Type", "Status", "Progress", "Info"]


class RunsDialog(QDialog):
    def __init__(self, bridge, parent=None):
        super().__init__(parent)
        self.bridge = bridge
        self._progress = {}  # job_id -> progress text

        bind(self, self, "OptiGeoS - Runs / simulations", how="window")
        self.resize(900, 500)
        self.setStyleSheet("background-color: #F4F5F5;")

        main = QVBoxLayout(self)
        main.setContentsMargins(20, 20, 20, 20)

        title = title_label("", extra="margin-bottom: 8px;")
        bind(self, title, "Runs / simulations")
        main.addWidget(title)

        self.table = QTableWidget(0, len(_COLS))
        self._apply_headers()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setStyleSheet("background-color: #FFFFFF;")
        main.addWidget(self.table)

        # Controls
        ctrl = QHBoxLayout()
        self.btn_cancel = QPushButton()
        bind(self, self.btn_cancel, "Cancel selected run")
        self.btn_cancel.clicked.connect(self._cancel_selected)
        btn_refresh = QPushButton()
        bind(self, btn_refresh, "Refresh")
        btn_refresh.clicked.connect(self.refresh)
        note = QLabel()
        bind(self, note, "Pause / change priority: not available yet.")
        note.setStyleSheet(scale_fonts("color: #888; font-size: 11px;"))  # the text size
        ctrl.addWidget(self.btn_cancel)
        ctrl.addWidget(btn_refresh)
        ctrl.addStretch()
        ctrl.addWidget(note)
        main.addLayout(ctrl)

        footer = QHBoxLayout()
        btn_close = QPushButton()
        bind(self, btn_close, "Close")
        btn_close.setObjectName("actionButton")
        btn_close.clicked.connect(self.close)
        footer.addStretch()
        footer.addWidget(btn_close)
        main.addLayout(footer)

        # Live updates from the shared bridge.
        self.bridge.runStatusChanged.connect(self._on_status)
        self.bridge.runProgress.connect(self._on_progress)
        self.bridge.runFinished.connect(lambda *_: self.refresh())
        self.bridge.runFailed.connect(lambda *_: self.refresh())

        self.refresh()

        self.table.setMinimumHeight(220)

        ui_utils.setup_dialog(self, scrollable=True, min_w=760, min_h=440)

    def _apply_headers(self):
        self.table.setHorizontalHeaderLabels(
            [
                self.tr("ID"),
                self.tr("BHE system / name"),
                self.tr("Type"),
                self.tr("Status"),
                self.tr("Progress"),
                self.tr("Info"),
            ]
        )

    def retranslateUi(self):
        """Update the visible labels for the current language."""
        self._apply_headers()
        self.refresh()

    # --- rendering ---
    def refresh(self):
        """Reload the run table from the compute bridge."""
        jobs = self.bridge.jobs()
        self.table.setRowCount(len(jobs))
        for row, job in enumerate(jobs):
            status = job.status.value if hasattr(job.status, "value") else str(job.status)
            info = ""
            if status == "error" and job.error:
                # the first line of the plain message and its code (batch P1); a lead
                # line ("... these inputs:") with the first item it introduces
                lines = [line.strip() for line in str(job.error).splitlines() if line.strip()]
                info = lines[0] if lines else ""
                if info.endswith(":") and len(lines) > 1:
                    info = f"{info} {lines[1].lstrip('- ')}" + (" …" if len(lines) > 2 else "")
                code = getattr(job, "error_code", None)
                if code:
                    info = f"{info} ({code})"
            elif status in ("done", "cancelled") and job.result is not None:
                length = getattr(job.result, "optimal_length", None)
                if length is not None:
                    info = (
                        self.tr("L=%1 m, %2 boreholes")
                        .replace("%1", f"{length:.1f}")
                        .replace("%2", str(job.result.n_boreholes))
                    )
                else:
                    rt = getattr(job.result, "runtime_seconds", None)
                    info = f"{rt:.1f}s" if rt else ""
            values = [job.id, job.name, job.kind, status, self._progress.get(job.id, ""), info]
            for col, val in enumerate(values):
                item = QTableWidgetItem(str(val))
                if col == 3:
                    color = _STATUS_COLORS.get(status)
                    if color:
                        item.setBackground(QColor(color))
                self.table.setItem(row, col, item)

    def _on_status(self, job_id, status):
        self.refresh()

    def _on_progress(self, job_id, progress):
        frac = getattr(progress, "fraction", None)
        it = getattr(progress, "iteration", None)
        if frac is not None:
            self._progress[job_id] = f"{int(frac * 100)} %"
        elif it is not None:
            length = getattr(progress, "length", None)
            self._progress[job_id] = f"Iter {it}" + (f", L={length:.1f} m" if length else "")
        # Update just the progress cell if the row is visible.
        for row in range(self.table.rowCount()):
            id_item = self.table.item(row, 0)
            if id_item and id_item.text() == job_id:
                self.table.setItem(row, 4, QTableWidgetItem(self._progress[job_id]))
                break

    def _cancel_selected(self):
        rows = {i.row() for i in self.table.selectedItems()}
        for row in rows:
            id_item = self.table.item(row, 0)
            if id_item:
                self.bridge.cancel(id_item.text())
        self.refresh()
