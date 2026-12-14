# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Report details (batch T2): what the report needs and the tool cannot know.

Company, version, status, people, task, scope and assumptions, the list of documents,
site / use / energy concept, geology, the origin of the building data, the reason for the
variants, the recommendation, further validity conditions and the open points: entered
once, used by both documents ("Bericht" and "Kurzbericht").  The window edits a copy;
the report window stores it on OK (:func:`gui.core.report_details.set_details`).

Batch T3: the texts appear in the report as entered, also in a report written in the other
language (the (i) says so).  The window opens centred over the app window and inside the
screen (:func:`gui.core.ui_utils.setup_popup`); each tab page scrolls
(:func:`gui.core.ui_utils.popup_scroll`), so the word-wrapped captions cannot make the
window taller than the screen.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gui.core import report_details
from gui.core.i18n import bind
from gui.core.ui_utils import popup_scroll, setup_popup
from gui.style import apply_style, fit_px
from gui.widgets.info_tip import InfoTip


def _scroll_page(page) -> QWidget:
    """A tab page in a frameless scroll area (no height-for-width: the window keeps its
    size) that shows the tab's background."""
    area = popup_scroll(page)
    area.viewport().setAutoFillBackground(False)
    page.setAutoFillBackground(False)
    return area


class ReportDetailsDialog(QDialog):
    """The report details in five tabs; :meth:`details` gives what was entered."""

    def __init__(self, parent=None, details=None):
        super().__init__(parent)
        self.setObjectName("reportDetailsDialog")
        bind(self, self, "OptiGeoS - Report details", how="window")
        apply_style(self, "report.qss")
        # centred over the app window and fitted to the screen once it is shown (size grip,
        # maximize button); its size is set after it, so it is fitted only on the screen
        # it opens on
        setup_popup(self, min_w=fit_px(640), min_h=fit_px(560))
        self.resize(fit_px(780), fit_px(660))
        self._details = report_details.normalize(details)
        self.lines = {}  # details key -> QLineEdit
        self.texts = {}  # details key -> QPlainTextEdit

        main = QVBoxLayout(self)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel()
        title.setObjectName("sectionTitle")
        bind(self, title, "Report details")
        head.addWidget(title)
        self.tip_hint = InfoTip(lambda: QCoreApplication.translate("ReportDetailsDialog", "The texts appear in the report as entered; they are not translated when the report language changes. Empty texts appear as a marked gap in a draft."))
        head.addWidget(self.tip_hint, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        main.addLayout(head)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("detailsTabs")
        for page in (
            self._document_tab(),
            self._task_tab(),
            self._site_tab(),
            self._variants_tab(),
            self._open_points_tab(),
        ):
            self.tabs.addTab(_scroll_page(page), "")
        main.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.btn_cancel = QPushButton()
        self.btn_cancel.setObjectName("dialogCancel")
        bind(self, self.btn_cancel, "Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        footer.addWidget(self.btn_cancel)
        self.btn_ok = QPushButton()
        self.btn_ok.setObjectName("dialogPrimary")
        bind(self, self.btn_ok, "OK")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        footer.addWidget(self.btn_ok)
        main.addLayout(footer)

        self._load(self._details)
        self.retranslateUi()

    # ------------------------------------------------------------------ the tabs
    def _field_label(self, text) -> QLabel:
        """A caption of a field (``text``: its English source, context of this window)."""
        label = QLabel()
        label.setObjectName("fieldCaption")
        label.setWordWrap(True)
        bind(self, label, text)
        return label

    def _text_edit(self, key, height=90) -> QPlainTextEdit:
        edit = QPlainTextEdit()
        edit.setObjectName("detailsText")
        edit.setMinimumHeight(height)
        edit.setTabChangesFocus(True)
        self.texts[key] = edit
        return edit

    def _document_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(14, 14, 14, 14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.addRow(self._field_label("Company"), self._line("company"))
        form.addRow(self._field_label("Version"), self._line("doc_version"))
        form.addRow(self._field_label("Date"), self._line("doc_date"))
        self.cmb_status = QComboBox()
        self.cmb_status.setObjectName("detailsStatus")
        for code in report_details.STATUSES:
            self.cmb_status.addItem("", code)
        form.addRow(self._field_label("Status"), self.cmb_status)
        form.addRow(self._field_label("Place"), self._line("place"))
        form.addRow(self._field_label("Prepared by"), self._line("author"))
        form.addRow(self._field_label("Checked by"), self._line("checker"))
        form.addRow(self._field_label("Released by"), self._line("approver"))
        return page

    def _line(self, key) -> QLineEdit:
        edit = QLineEdit()
        edit.setObjectName("detailsLine")
        self.lines[key] = edit
        return edit

    def _table(self, columns) -> QTableWidget:
        table = QTableWidget(0, columns)
        table.setObjectName("detailsTable")
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setMinimumHeight(140)
        return table

    def _table_buttons(self, table, layout):
        row = QHBoxLayout()
        add = QPushButton()
        add.setObjectName("outlineButton")
        bind(self, add, "Add")
        add.clicked.connect(lambda: self._add_row(table))
        remove = QPushButton()
        remove.setObjectName("outlineButton")
        bind(self, remove, "Remove")
        remove.clicked.connect(lambda: self._remove_rows(table))
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        layout.addLayout(row)

    def _task_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(6)
        col.addWidget(self._field_label("Task"))
        col.addWidget(self._text_edit("task"))
        col.addWidget(self._field_label("Scope, data status and assumptions"))
        col.addWidget(self._text_edit("scope"))
        col.addWidget(self._field_label("Documents"))
        self.tbl_documents = self._table(len(report_details.DOCUMENT_FIELDS))
        col.addWidget(self.tbl_documents, 1)
        self._table_buttons(self.tbl_documents, col)
        return page

    def _site_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(6)
        col.addWidget(self._field_label("Site, building use and energy concept"))
        col.addWidget(self._text_edit("site", 110), 1)
        col.addWidget(self._field_label("Geology and hydrogeology"))
        col.addWidget(self._text_edit("geology", 110), 1)
        col.addWidget(self._field_label("Origin of the heating, hot water and cooling data"))
        col.addWidget(self._text_edit("building", 110), 1)
        return page

    def _variants_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(6)
        col.addWidget(self._field_label("Reason for the variants"))
        col.addWidget(self._text_edit("variants", 100), 1)
        col.addWidget(self._field_label("Recommendation"))
        col.addWidget(self._text_edit("recommendation", 100), 1)
        col.addWidget(self._field_label("Further validity conditions (one per line)"))
        col.addWidget(self._text_edit("validity", 100), 1)
        return page

    def _open_points_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(6)
        self.tbl_points = self._table(len(report_details.OPEN_POINT_FIELDS))
        col.addWidget(self.tbl_points, 1)
        self._table_buttons(self.tbl_points, col)
        return page

    # ------------------------------------------------------------------ rows
    @staticmethod
    def _add_row(table, values=None):
        row = table.rowCount()
        table.insertRow(row)
        for column in range(table.columnCount()):
            text = "" if values is None else str(values[column] or "")
            table.setItem(row, column, QTableWidgetItem(text))
        if values is None:
            table.setCurrentCell(row, 0)
            table.editItem(table.item(row, 0))

    @staticmethod
    def _remove_rows(table):
        rows = sorted({index.row() for index in table.selectedIndexes()}, reverse=True)
        if not rows and table.currentRow() >= 0:
            rows = [table.currentRow()]
        for row in rows:
            table.removeRow(row)

    @staticmethod
    def _rows_of(table, fields) -> list:
        out = []
        for row in range(table.rowCount()):
            values = {}
            for column, field in enumerate(fields):
                item = table.item(row, column)
                values[field] = item.text().strip() if item is not None else ""
            if any(values.values()):
                out.append(values)
        return out

    # ------------------------------------------------------------------ data
    def _load(self, details):
        for key, edit in self.lines.items():
            edit.setText(str(details.get(key) or ""))
        index = self.cmb_status.findData(details.get("status"))
        self.cmb_status.setCurrentIndex(max(0, index))
        for key, edit in self.texts.items():
            edit.setPlainText(str(details.get(key) or ""))
        self.tbl_documents.setRowCount(0)
        for row in details.get("documents") or []:
            self._add_row(self.tbl_documents, [row.get(f) for f in report_details.DOCUMENT_FIELDS])
        self.tbl_points.setRowCount(0)
        for row in details.get("open_points") or []:
            self._add_row(self.tbl_points, [row.get(f) for f in report_details.OPEN_POINT_FIELDS])

    def details(self) -> dict:
        """The details as entered (normalized; keys of an earlier version kept)."""
        out = dict(self._details)
        for key, edit in self.lines.items():
            out[key] = edit.text().strip()
        out["status"] = self.cmb_status.currentData() or "draft"
        for key, edit in self.texts.items():
            out[key] = edit.toPlainText().strip()
        out["documents"] = self._rows_of(self.tbl_documents, report_details.DOCUMENT_FIELDS)
        out["open_points"] = self._rows_of(self.tbl_points, report_details.OPEN_POINT_FIELDS)
        return report_details.normalize(out)

    # ------------------------------------------------------------------ language
    def retranslateUi(self):
        """Tab titles, the status names, table headers and placeholders in the current language."""
        titles = (
            self.tr("Document"),
            self.tr("Task and sources"),
            self.tr("Site and system"),
            self.tr("Variants and recommendation"),
            self.tr("Open points"),
        )
        for index, text in enumerate(titles):
            self.tabs.setTabText(index, text)
        names = {"draft": self.tr("Draft"), "checked": self.tr("Checked"), "released": self.tr("Released")}
        for index in range(self.cmb_status.count()):
            self.cmb_status.setItemText(index, names.get(self.cmb_status.itemData(index), ""))
        self.tbl_documents.setHorizontalHeaderLabels(
            [self.tr("Title"), self.tr("Issuer"), self.tr("Date"), self.tr("Use")]
        )
        self.tbl_points.setHorizontalHeaderLabels(
            [self.tr("Point"), self.tr("Responsible"), self.tr("Due")]
        )
        self.lines["doc_date"].setPlaceholderText(self.tr("DD.MM.YYYY (blank: the day the report is made)"))
        self.lines["company"].setPlaceholderText(self.tr("Name of the company that issues the report"))


__all__ = ["ReportDetailsDialog"]
