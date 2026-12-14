# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Scenarios — one list of named project snapshots.

Define a snapshot of the current project, select one to load, and compare two.
The same list is used by the simulation results chart.

A results display can show the run a version keeps without loading the version
(:func:`run_of_version`, :class:`VersionRunCombo`): the Results window uses it, the
report window can use it the same way.

The action buttons stand in one row when it fits the page, else in two (batch T3): the
primary button and Close above, the six actions below, so a narrow page or large text
does not scroll sideways.
"""

from __future__ import annotations

import logging
import zlib

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QInputDialog,
    QMessageBox,
    QTextEdit,
    QFrame,
)
from PySide6.QtGui import QColor
from PySide6.QtCore import Qt, QSize, Signal

from gui.core import project as pm
from gui.core import run_cache
from gui.core.i18n import bind
from gui.style import apply_style, fit_width
from gui.widgets.icons import icon
from gui.widgets import run_source_ui
from gui.widgets.page_chrome import add_back_row
from gui.core import ui_utils

_log = logging.getLogger(__name__)

_COLS = ["Baseline", "Name", "Created", "Results", "Summary"]


def _summary_of(version) -> dict:
    """The key figures a version keeps ({}: none, or not a dict in an edited file)."""
    summ = (version or {}).get("summary")
    return summ if isinstance(summ, dict) else {}


# --------------------------------------------------------------------------- stored runs
# what reading a stored run can raise (the record format, base64 / zlib, numpy)
_READ_ERRORS = (ValueError, TypeError, KeyError, IndexError, AttributeError, zlib.error)


def stored_run_versions(project) -> list:
    """The scenarios of ``project`` that keep a calculated run, in list order."""
    return [
        v
        for v in (project or {}).get("versions") or []
        if isinstance(v, dict) and v.get("run") and v.get("id")
    ]


def version_inputs(version):
    """``{"arrays", "site", "timeline"}`` of a version's snapshot (a copy): the inputs its
    run was calculated with; None when the snapshot has no plants."""
    snapshot = (version or {}).get("snapshot") or {}
    if not snapshot.get("arrays"):
        return None
    return run_cache.copy_inputs(snapshot)


def run_of_version(version, shown_run=None):
    """The run ``version`` keeps, as a results cache to show, without loading the version
    into the project (its inputs and the project's stay as they are).

    The stored record is read (``run_cache.decode_run``); its inputs are the version's
    snapshot (:func:`version_inputs`) and its ``source`` names the version, so the source
    line of a results window says which version is shown.  ``shown_run``: the run the
    project window shows; a version that keeps that very run (same ``run_id``) gives it
    back as it is (the simulation of its final layout still lands in it).  None: the
    version keeps no run, or it could not be read (logged).
    """
    record = (version or {}).get("run")
    if not record:
        return None
    run_id = record.get("run_id")
    if run_id and (shown_run or {}).get("run_id") == run_id:
        return shown_run
    try:
        run = run_cache.decode_run(record)
    except _READ_ERRORS:
        _log.exception("the results of scenario %s could not be read", version.get("id"))
        return None
    inputs = version_inputs(version)
    if inputs is not None:
        try:
            run_cache.set_inputs(run, inputs)
        except (TypeError, ValueError, KeyError, AttributeError):
            _log.warning("the inputs of scenario %s could not be read",
                         version.get("id"), exc_info=True)
    run["source"] = {
        "version_id": version.get("id"),
        "name": version.get("name"),
        "created_utc": version.get("created_utc"),
    }
    return run


class VersionRunCombo(QComboBox):
    """Which run a results display shows: the current results of the project, or the run a
    scenario keeps (:func:`run_of_version`; its inputs are not loaded).

    ``project_of()``: the project dict (its versions); ``current_run``: the run shown as
    "Current results".  ``runChosen(run)`` follows a choice; a stored run that cannot be
    read keeps the previous choice (``readFailed(name)`` names the version).  The list is
    made anew each time it opens, so versions saved meanwhile appear.
    """

    runChosen = Signal(object)
    readFailed = Signal(str)

    def __init__(self, project_of, current_run, parent=None):
        super().__init__(parent)
        self.setObjectName("versionRunSelect")
        self._project_of = project_of
        self._current = current_run
        self._runs = {}  # version id -> run read for this combo
        self._last = 0
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(18)
        self.refresh()
        self.currentIndexChanged.connect(self._on_chosen)

    def set_current_run(self, run):
        """The project's current results changed (``run``); shown when chosen."""
        self._current = run
        if self.currentData() is None:
            self.runChosen.emit(run)

    def refresh(self):
        """List the current results and every scenario with a stored run; the
        choice stays (the current results when its version is gone)."""
        chosen = self.currentData()
        self.blockSignals(True)
        self.clear()
        self.addItem(self.tr("Current results"), None)
        for version in stored_run_versions(self._project_of()):
            label = (
                f"{version.get('name') or version.get('id')} "
                f"({run_source_ui.record_label(version)})"
            )
            self.addItem(label, version.get("id"))
        index = max(0, self.findData(chosen)) if chosen is not None else 0
        self.setCurrentIndex(index)
        self._last = index
        self.blockSignals(False)

    def showPopup(self):
        """List the versions anew before the list opens."""
        self.refresh()
        super().showPopup()

    def retranslateUi(self):
        """The first entry and the record labels in the new language."""
        self.refresh()

    def chosen_version_id(self):
        """The id of the version shown (None: the current results)."""
        return self.currentData()

    def _on_chosen(self, index):
        vid = self.itemData(index)
        if vid is None:
            self._last = index
            self.runChosen.emit(self._current)
            return
        version = pm.get_version(self._project_of() or {}, vid)
        record = (version or {}).get("run")
        cached = self._runs.get(vid)
        if cached is None or cached[0] is not record:
            run = run_of_version(version, self._current)
            cached = (record, run)
            self._runs[vid] = cached
        run = cached[1]
        if run is None:
            name = str((version or {}).get("name") or vid)
            self.blockSignals(True)
            self.setCurrentIndex(self._last)
            self.blockSignals(False)
            self.readFailed.emit(name)
            return
        self._last = index
        self.runChosen.emit(run)


class ScenariosDialog(QDialog):
    """The Scenarios page: the scenario list, its details, A/B(/C) comparison and the
    actions (save the current state, rename, clone, baseline, load, compare, delete)."""

    def __init__(self, project_window, parent=None):
        super().__init__(parent)
        self.pw = project_window
        # Ensure the project holds the current (unsaved) edits before we snapshot.
        self.project = project_window._collect_project()

        bind(self, self, "OptiGeoS - Scenarios", how="window")
        self.setObjectName("scenariosDialog")
        self.resize(1100, 640)
        apply_style(self, "scenarios.qss")

        main = QVBoxLayout(self)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(12)
        self._main = main

        self.btn_back = add_back_row(main, self.reject)
        title = QLabel()
        title.setObjectName("pageTitle")
        self.lbl_title = title
        main.addWidget(title)

        body = QHBoxLayout()
        body.setSpacing(16)

        table_col = QVBoxLayout()
        table_col.setSpacing(8)
        self.table = QTableWidget(0, len(_COLS))
        self.table.setObjectName("scenariosTable")
        self._apply_headers()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMinimumHeight(220)
        self.table.itemSelectionChanged.connect(self._update_details)
        table_col.addWidget(self.table, 1)

        compare = QFrame()
        compare.setObjectName("compareCard")
        cmp_l = QVBoxLayout(compare)
        cmp_l.setContentsMargins(16, 14, 16, 14)
        cmp_l.setSpacing(8)
        cmp_title = QLabel()
        bind(self, cmp_title, "Compare scenarios (A/B)")
        cmp_title.setObjectName("cardTitle")
        cmp_l.addWidget(cmp_title)
        cmp_hint = QLabel()
        bind(
            self,
            cmp_hint,
            "Select two or three scenarios in the list (Ctrl+click) and click Compare.",
        )
        cmp_hint.setObjectName("hintLabel")
        cmp_hint.setWordWrap(True)
        cmp_l.addWidget(cmp_hint)
        self.diff_view = QTextEdit()
        self.diff_view.setObjectName("diffView")
        self.diff_view.setReadOnly(True)
        bind(
            self,
            self.diff_view,
            "A/B/C comparison: select two or three scenarios and click Compare.",
            how="placeholder",
        )
        self.diff_view.setMaximumHeight(140)
        cmp_l.addWidget(self.diff_view)
        table_col.addWidget(compare)
        body.addLayout(table_col, 1)

        details = QFrame()
        details.setObjectName("detailsCard")
        fit_width(details, 280)  # grows with the text size (also a live change)
        det = QVBoxLayout(details)
        det.setContentsMargins(16, 16, 16, 16)
        det.setSpacing(10)
        head = QHBoxLayout()
        det_title = QLabel()
        bind(self, det_title, "Scenario")
        det_title.setObjectName("cardTitle")
        head.addWidget(det_title, 1)
        self.lbl_badge = QLabel("")
        self.lbl_badge.setObjectName("badgeLabel")
        self.lbl_badge.setVisible(False)
        head.addWidget(self.lbl_badge, 0, Qt.AlignmentFlag.AlignRight)
        det.addLayout(head)

        self.lbl_detail_name = QLabel("–")
        self.lbl_detail_name.setObjectName("detailValue")
        self.lbl_detail_name.setWordWrap(True)
        self.lbl_detail_created = QLabel("–")
        self.lbl_detail_created.setObjectName("detailValue")
        self.lbl_detail_summary = QLabel("–")
        self.lbl_detail_summary.setObjectName("detailValue")
        self.lbl_detail_summary.setWordWrap(True)
        for caption, widget in (
            ("Name", self.lbl_detail_name),
            ("Created", self.lbl_detail_created),
            ("Summary", self.lbl_detail_summary),
        ):
            cap = QLabel()
            bind(self, cap, caption)
            cap.setObjectName("fieldLabel")
            det.addWidget(cap)
            det.addWidget(widget)

        param_cap = QLabel()
        bind(self, param_cap, "Parameters (excerpt)")
        param_cap.setObjectName("cardTitle")
        det.addWidget(param_cap)
        self.lbl_detail_params = QLabel()
        bind(self, self.lbl_detail_params, "No scenario selected.")
        self.lbl_detail_params.setObjectName("hintLabel")
        self.lbl_detail_params.setWordWrap(True)
        det.addWidget(self.lbl_detail_params)
        det.addStretch()
        body.addWidget(details)
        main.addLayout(body, 1)

        # the action buttons: one row, or two on a narrow page (_arrange_actions)
        actions = QVBoxLayout()
        actions.setSpacing(8)
        self._action_rows = (QHBoxLayout(), QHBoxLayout())
        for row in self._action_rows:
            row.setSpacing(8)
            actions.addLayout(row)
        self._actions_one_row = None
        btn_new = QPushButton()
        bind(self, btn_new, "Save the current state as a new scenario")
        btn_new.setObjectName("dialogPrimary")
        btn_new.setIcon(icon("save", "#FFFFFF", 16))
        btn_new.setIconSize(QSize(16, 16))
        btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_new.clicked.connect(self._save_new)
        self._btn_new = btn_new

        self._action_buttons = []
        for label, slot, name in (
            ("Rename", self._rename, "outlineButton"),
            ("Clone", self._clone, "outlineButton"),
            ("Set as baseline", self._baseline, "outlineButton"),
            ("Load", self._load, "outlineButton"),
            ("Compare (A/B)", self._compare, "outlineButton"),
            ("Delete", self._delete, "dangerButton"),
        ):
            b = QPushButton()
            bind(self, b, label)
            b.setObjectName(name)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(slot)
            self._action_buttons.append(b)
        btn_close = QPushButton()
        bind(self, btn_close, "Close")
        btn_close.setObjectName("dialogCancel")
        btn_close.setIcon(icon("close", "#0F172A", 16))
        btn_close.setIconSize(QSize(16, 16))
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.close)
        self._btn_close = btn_close
        main.addLayout(actions)
        self._arrange_actions()

        self.refresh()

        ui_utils.setup_dialog(self, scrollable=True, min_w=820, min_h=520)

    # --- layout ---
    def _available_width(self):
        """The width the action rows have: the page (the viewport of its scroll area, see
        ``ui_utils.setup_dialog``) without the page margins."""
        content = self._main.parentWidget()
        host = content.parentWidget() if content is not self else None
        width = host.width() if host is not None else self.width()
        margins = self._main.contentsMargins()
        return width - margins.left() - margins.right()

    def _one_row_width(self):
        """The width all action buttons need in one row."""
        buttons = [self._btn_new, *self._action_buttons, self._btn_close]
        spacing = self._action_rows[0].spacing()
        return sum(b.sizeHint().width() for b in buttons) + spacing * len(buttons)

    def _arrange_actions(self, force=False):
        """One row of action buttons when they fit the page; else the primary button and
        Close in the first row and the six actions in the second."""
        one_row = self._one_row_width() <= self._available_width()
        if one_row == self._actions_one_row and not force:
            return
        self._actions_one_row = one_row
        first, second = self._action_rows
        for row in (first, second):
            while row.count():
                row.takeAt(0)  # the buttons stay; the stretch items go
        first.addWidget(self._btn_new)
        target = first if one_row else second
        for button in self._action_buttons:
            target.addWidget(button)
        if not one_row:
            second.addStretch()
        first.addStretch()
        first.addWidget(self._btn_close)

    def resizeEvent(self, event):
        """Arrange the action buttons for the new width."""
        super().resizeEvent(event)
        self._arrange_actions()

    def showEvent(self, event):
        """Arrange the action buttons for the width the page is shown at."""
        super().showEvent(event)
        self._arrange_actions()

    def text_size_changed(self):
        """The text size changed (``gui.style.live``): the buttons have new widths."""
        self._arrange_actions(force=True)

    # --- rendering ---
    def refresh(self):
        """Reload the scenario table from the open project."""
        versions = pm.list_versions(self.project)
        self.lbl_title.setText(
            self.tr("Scenarios (%1)").replace("%1", str(len(versions)))
        )
        self.table.setRowCount(len(versions))
        for r, v in enumerate(versions):
            base = "★" if v.get("baseline") else ""
            created = (v.get("created_utc", "") or "")[:19].replace("T", " ")
            summ = _summary_of(v)
            summ_txt = ", ".join(f"{k}={v2}" for k, v2 in summ.items()) if summ else "–"
            # the run the version keeps (made here: it follows the language)
            cells = [base, v.get("name", ""), created, run_source_ui.record_label(v), summ_txt]
            for c, val in enumerate(cells):
                item = QTableWidgetItem(str(val))
                item.setData(Qt.ItemDataRole.UserRole, v["id"])
                if v.get("baseline"):
                    item.setBackground(QColor("#E4EBD4"))
                self.table.setItem(r, c, item)
        self._update_details()

    def _apply_headers(self):
        self.table.setHorizontalHeaderLabels(
            [
                self.tr("Baseline"),
                self.tr("Name"),
                self.tr("Created"),
                self.tr("Results"),
                self.tr("Summary"),
            ]
        )

    def retranslateUi(self):
        """Update the visible labels for the current language."""
        self._apply_headers()
        self.refresh()
        self._arrange_actions(force=True)  # the button texts have new widths

    def _update_details(self):
        vid = self._selected_id()
        v = pm.get_version(self.project, vid) if vid else None
        if not v:
            self.lbl_detail_name.setText("–")
            self.lbl_detail_created.setText("–")
            self.lbl_detail_summary.setText(self.tr("No scenario selected."))
            self.lbl_detail_params.setText(self.tr("Select a scenario in the list."))
            self.lbl_badge.setVisible(False)
            return
        created = (v.get("created_utc", "") or "")[:19].replace("T", " ") or "–"
        summ = _summary_of(v)
        summ_txt = ", ".join(f"{k}={v2}" for k, v2 in summ.items()) if summ else "–"
        self.lbl_detail_name.setText(v.get("name", "–"))
        self.lbl_detail_created.setText(created)
        self.lbl_detail_summary.setText(summ_txt)
        if summ:
            lines = [f"{k}: {v2}" for k, v2 in summ.items()]
            self.lbl_detail_params.setText("\n".join(lines))
        else:
            self.lbl_detail_params.setText(self.tr("No parameters in the excerpt."))
        self.lbl_badge.setText(self.tr("Active baseline"))
        self.lbl_badge.setVisible(bool(v.get("baseline")))

    def _selected_ids(self):
        ids = []
        for r in sorted({i.row() for i in self.table.selectedItems()}):
            item = self.table.item(r, 1)
            if item:
                ids.append(item.data(Qt.ItemDataRole.UserRole))
        return ids

    def _selected_id(self):
        ids = self._selected_ids()
        return ids[0] if ids else None

    # --- actions ---
    def _changed(self):
        self.refresh()
        self.pw._refresh_scenario_views(self)

    def _require_one(self):
        vid = self._selected_id()
        if vid:
            return vid
        QMessageBox.information(
            self,
            self.tr("Scenarios"),
            self.tr("Select a scenario in the list."),
        )
        return None

    def _default_name(self):
        number = int(self.project.get("_version_counter", 0)) + 1
        return self.tr("Scenario %1").replace("%1", str(number))

    def _save_new(self):
        default = self._default_name()
        name, ok = QInputDialog.getText(
            self, self.tr("New scenario"), self.tr("Name:"), text=default
        )
        if not ok:
            return
        chosen = name.strip() or default
        # the run shown goes with it when it was calculated with exactly these inputs
        _version, with_run, had_run = self.pw.save_current_state_as_version(chosen)
        self.project = self.pw.project
        self._changed()
        if had_run and not with_run:
            QMessageBox.information(
                self,
                self.tr("Scenarios"),
                self.tr(
                    "“%1” was saved without results: the inputs were changed after the last "
                    "calculation. To keep that calculation, save it from its results window."
                ).replace("%1", chosen),
            )
        elif with_run:
            # an optimization whose final layout is still being simulated
            pending = self.pw.final_layout_pending_note(self.pw._last_result, chosen)
            if pending:
                QMessageBox.information(self, self.tr("Scenarios"), pending)

    def _rename(self):
        vid = self._require_one()
        if not vid:
            return
        v = pm.get_version(self.project, vid)
        name, ok = QInputDialog.getText(
            self, self.tr("Rename"), self.tr("New name:"), text=v.get("name", "")
        )
        if ok and name.strip():
            pm.rename_version(self.project, vid, name.strip())
            # the run shown came from this version: its source line names it anew
            source = (getattr(self.pw, "_last_result", None) or {}).get("source") or {}
            if source.get("version_id") == vid:
                source["name"] = name.strip()
            self._changed()

    def _clone(self):
        vid = self._require_one()
        if not vid:
            return
        created = pm.clone_version(self.project, vid)
        if created is None:
            return
        raw = created.get("name") or ""
        suffix = " (Kopie)"
        base = raw[: -len(suffix)] if raw.endswith(suffix) else raw
        created["name"] = self.tr("%1 (copy)").replace("%1", base)
        self._changed()

    def _baseline(self):
        vid = self._require_one()
        if not vid:
            return
        pm.set_baseline(self.project, vid)
        self._changed()

    def _delete(self):
        vid = self._require_one()
        if not vid:
            return
        if (
            QMessageBox.question(
                self, self.tr("Delete"), self.tr("Delete this scenario?")
            )
            == QMessageBox.StandardButton.Yes
        ):
            pm.delete_version(self.project, vid)
            self._changed()

    def _load(self):
        vid = self._require_one()
        if not vid:
            return
        if self.pw.calculation_running():
            # its result would replace the loaded run at once
            QMessageBox.information(
                self,
                self.tr("Load scenario"),
                self.tr(
                    "A calculation is running. Load the scenario when it has "
                    "finished or after cancelling it."
                ),
            )
            return
        v = pm.get_version(self.project, vid)
        label = v.get("name") or vid
        if v.get("run"):
            question = self.tr(
                "Load %1? Its inputs and its saved results replace the current state. "
                "Save the current state first if you still need it."
            ).replace("%1", label)
        else:
            question = self.tr(
                "Load %1? Its inputs replace the current state. It has no saved results: "
                "Results and the report stay empty until you calculate again. Save the "
                "current state first if you still need it."
            ).replace("%1", label)
        if not self._shown_run_kept():
            question += "\n\n" + self.tr(
                "The results of the last calculation are not saved in any scenario."
            )
        if (
            QMessageBox.question(self, self.tr("Load scenario"), question)
            != QMessageBox.StandardButton.Yes
        ):
            return
        pm.apply_version(self.project, vid)
        if not self.pw._apply_loaded_version(v):
            QMessageBox.warning(
                self,
                self.tr("Load scenario"),
                self.tr(
                    "The results saved with %1 could not be read; only its inputs were loaded."
                ).replace("%1", label),
            )
            return
        QMessageBox.information(
            self,
            self.tr("Loaded"),
            self.tr("%1 was loaded.").replace("%1", label),
        )

    def _shown_run_kept(self):
        """The run the project window shows is kept in a scenario (True when
        it shows none)."""
        run = getattr(self.pw, "_last_result", None) or {}
        if not run_cache.has_results(run):
            return True
        run_id = run.get("run_id")
        return any(
            (v.get("run") or {}).get("run_id") == run_id for v in pm.list_versions(self.project)
        )

    def _compare(self):
        ids = self._selected_ids()
        if len(ids) not in (2, 3):
            QMessageBox.information(
                self,
                self.tr("Compare"),
                self.tr("Select two or three scenarios (Ctrl+click)."),
            )
            return
        versions = [pm.get_version(self.project, vid) for vid in ids]
        if len(ids) == 2:
            a, b = versions
            diffs = pm.diff_versions(self.project, ids[0], ids[1])
            lines = [
                self.tr("A = %1    B = %2")
                .replace("%1", str(a.get("name")))
                .replace("%2", str(b.get("name"))),
                "",
            ]
            if not diffs:
                lines.append(self.tr("No differences in the inputs."))
            for d in diffs:
                lines.append(f"• {d['path']}:  A={d['a']!r}  →  B={d['b']!r}")
            self.diff_view.setPlainText("\n".join(lines))
            return
        a, b, c = versions
        lines = [
            self.tr("A = %1    B = %2    C = %3")
            .replace("%1", str(a.get("name")))
            .replace("%2", str(b.get("name")))
            .replace("%3", str(c.get("name"))),
            "",
        ]
        rows = self._three_diffs(ids)
        if not rows:
            lines.append(self.tr("No differences in the inputs."))
        for path, va, vb, vc in rows:
            lines.append(f"• {path}:  A={va!r}  B={vb!r}  C={vc!r}")
        self.diff_view.setPlainText("\n".join(lines))

    def _three_diffs(self, ids):
        """Values that differ across three scenarios, in A, B, C order."""
        ab = {d["path"]: d for d in pm.diff_versions(self.project, ids[0], ids[1])}
        ac = {d["path"]: d for d in pm.diff_versions(self.project, ids[0], ids[2])}
        rows = []
        for path in sorted(set(ab) | set(ac)):
            if path in ab and path in ac:
                rows.append((path, ab[path]["a"], ab[path]["b"], ac[path]["b"]))
            elif path in ab:
                rows.append((path, ab[path]["a"], ab[path]["b"], ab[path]["a"]))
            else:
                rows.append((path, ac[path]["a"], ac[path]["a"], ac[path]["b"]))
        return rows
