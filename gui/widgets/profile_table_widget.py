# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The read-only load table of the demand window (batch T2).

The demand window shows its view (resolution and period) as a table: the monthly table
(:mod:`gui.widgets.monthly_table_widget`) for the months of one year, this table for
everything else: hourly or daily mean power, the months of the whole simulation, the
operating years.  The rows come from :func:`gui.core.demand_export.table_rows`, so the
table shows exactly what Export writes.

The widget is a title line over a :class:`QTableView` with a lazy model: a cell is turned
into text only when it is shown, so a whole year of hourly values (8760 rows) or more is
set at once.  Whole numbers (year, hour, month, duration) are shown as they are, other
numbers with up to three decimals, an empty cell (None, NaN) as nothing.
"""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSizePolicy,
    QTableView,
    QVBoxLayout,
    QWidget,
)

#: decimals of a number that is not whole
DECIMALS = 3


def cell_text(value, decimals: int = DECIMALS) -> str:
    """A cell as shown: "" for None or a number that is not finite, an int as it is, a
    float with up to ``decimals`` decimals (no trailing zeros), anything else as text."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) or hasattr(value, "dtype"):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        if not math.isfinite(number):
            return ""
        if hasattr(value, "dtype") and getattr(value.dtype, "kind", "") in "iu":
            return str(int(number))
        text = f"{number:.{decimals}f}".rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    return str(value)


class _RowsModel(QAbstractTableModel):
    """Rows of cells (lists), read-only; the text of a cell is made when it is shown."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._headers: list = []
        self._rows: list = []

    def set_rows(self, headers, rows) -> None:
        """Show ``headers`` and ``rows`` (a list of rows, each a list of cells)."""
        self.beginResetModel()
        self._headers = [str(h) for h in (headers or [])]
        self._rows = list(rows or [])
        self.endResetModel()

    def headers(self) -> list:
        return list(self._headers)

    def rowCount(self, parent=QModelIndex()):  # noqa: N802 (Qt API)
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802 (Qt API)
        return 0 if parent.isValid() else len(self._headers)

    def _value(self, row: int, col: int):
        cells = self._rows[row]
        return cells[col] if col < len(cells) else None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return cell_text(self._value(index.row(), index.column()))
        if role == Qt.ItemDataRole.TextAlignmentRole:
            value = self._value(index.row(), index.column())
            if isinstance(value, str):
                return int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            return int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self._headers[section] if 0 <= section < len(self._headers) else None
        return str(section + 1)

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


class ProfileTableWidget(QWidget):
    """The read-only load table of the demand window (see the module text)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("profileTableWidget")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.lbl_title = QLabel()
        self.lbl_title.setObjectName("fieldLabel")
        bold = QFont(self.lbl_title.font())
        bold.setBold(True)
        self.lbl_title.setFont(bold)
        top.addWidget(self.lbl_title)
        top.addStretch(1)
        self.lbl_rows = QLabel()
        self.lbl_rows.setObjectName("hintLabel")
        top.addWidget(self.lbl_rows)
        layout.addLayout(top)

        self.model = _RowsModel(self)
        self.table = QTableView()
        self.table.setObjectName("profileTable")
        self.table.setModel(self.model)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ContiguousSelection)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(60)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.table.setMinimumHeight(160)
        layout.addWidget(self.table, 1)

    def set_table(self, headers, rows, title: str = "", rows_text: str = "") -> None:
        """Show ``headers`` and ``rows`` (:func:`gui.core.demand_export.table_rows`) under
        ``title``; ``rows_text`` is shown at the right of the title line."""
        self.model.set_rows(headers, rows)
        self.lbl_title.setText(title)
        self.lbl_rows.setText(rows_text)
        header = self.table.horizontalHeader()
        mode = (
            QHeaderView.ResizeMode.Stretch
            if len(self.model.headers()) <= 9
            else QHeaderView.ResizeMode.ResizeToContents
        )
        header.setSectionResizeMode(mode)

    def clear(self) -> None:
        """Show no rows."""
        self.set_table([], [], "", "")

    # ------------------------------------------------------------------ for checks
    def row_count(self) -> int:
        """The number of rows shown."""
        return self.model.rowCount()

    def column_count(self) -> int:
        """The number of columns shown."""
        return self.model.columnCount()

    def headers(self) -> list:
        """The column headers shown."""
        return self.model.headers()

    def text(self, row: int, col: int) -> Optional[str]:
        """The text of a cell as shown (None outside the table)."""
        if not (0 <= row < self.row_count() and 0 <= col < self.column_count()):
            return None
        return self.model.data(self.model.index(row, col))


__all__ = ["ProfileTableWidget", "cell_text", "DECIMALS"]
