# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pop-out table: editable (subsurface, plant configuration) or read-only (optimization).

Editable (batch P1, V-13 / B-05 / ROB-12; the layer table and the T-log of the Subsurface
window, the BHE positions of the System configuration): the table opens with one empty row
below the data (``min_rows``); "Insert row" adds a row below the current one, "Delete rows"
removes the selected rows (the Delete key too); the right-click menu inserts above / below,
deletes, copies and pastes; Ctrl+V pastes a block of cells (tab- or semicolon-separated, as a
spreadsheet copies them; a decimal comma stays as typed) at the current cell and adds rows
as needed; Ctrl+C copies the selected rows.  A column can offer its values in an editable
drop-down (``column_choices``).  Save checks the rows (``validate``: a list of messages,
nothing is applied while there is one), applies them (``on_save``) and closes the table;
``on_save`` returning False keeps it open.  The pop-up is at least as wide as its button row
(German buttons are not cut at a larger text size).
"""

from __future__ import annotations

import csv

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtCore import QLocale
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QFileDialog,
    QMessageBox,
)

from gui.core import paths
from gui.core.i18n import bind
from gui.core.numbers import parse_number
from gui.core.ui_utils import setup_popup
from gui.style import apply_style

__all__ = ["_TablePopup"]

# where a row's tag is kept: the data of the row's first cell
_TAG_ROLE = Qt.ItemDataRole.UserRole + 1


def _num(text, default=None):
    """A number of a cell (:func:`gui.core.numbers.parse_number`: a decimal comma is read);
    ``default`` when it is blank or not one finite number."""
    number, status = parse_number(text)
    return default if status else number


def _split_block(text):
    """The cells of a copied block: one list per line (trailing empty lines dropped), the
    cells split at tabs, else at semicolons, else one column (a decimal comma is kept as
    text)."""
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if any("\t" in line for line in lines):
        separator = "\t"
    elif any(";" in line for line in lines):
        separator = ";"
    else:
        separator = None
    if separator is None:
        return [[line.strip()] for line in lines]
    return [[cell.strip() for cell in line.split(separator)] for line in lines]


def _without_header(block):
    """``block`` without a header line: the first of several lines when none of its cells is
    a number while a later line has one (as an import skips it)."""
    if len(block) < 2 or any(_num(cell) is not None for cell in block[0]):
        return block
    if any(_num(cell) is not None for line in block[1:] for cell in line):
        return block[1:]
    return block


class _ChoiceDelegate(QStyledItemDelegate):
    """An editable drop-down for the cells of one column (e.g. the material names of the
    library); any other text can still be typed."""

    def __init__(self, choices, parent=None):
        super().__init__(parent)
        self._choices = [str(c) for c in choices or ()]

    def createEditor(self, parent, option, index):
        """An editable combo box with the choices."""
        combo = QComboBox(parent)
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.addItems(self._choices)
        return combo

    def setEditorData(self, editor, index):
        """Show the cell's text in the combo box."""
        text = index.data(Qt.ItemDataRole.EditRole)
        editor.setCurrentText("" if text is None else str(text))

    def setModelData(self, editor, model, index):
        """Write the chosen or typed text back into the cell."""
        model.setData(index, editor.currentText().strip(), Qt.ItemDataRole.EditRole)


class DeletableTableWidget(QTableWidget):
    """The pop-up's table: Delete removes the selected rows, Ctrl+C / Ctrl+V copy and paste
    (the pop-up's handlers; Delete and paste in an editable table only)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.copy_handler = None
        self.paste_handler = None
        self.delete_handler = None

    def keyPressEvent(self, event):
        """Delete / Ctrl+C / Ctrl+V, every other key as a table takes it."""
        editable = self.editTriggers() != QTableWidget.EditTrigger.NoEditTriggers
        if event.matches(QKeySequence.StandardKey.Copy) and self.copy_handler is not None:
            self.copy_handler()
            event.accept()
        elif (
            event.matches(QKeySequence.StandardKey.Paste)
            and editable
            and self.paste_handler is not None
        ):
            self.paste_handler()
            event.accept()
        elif event.key() == Qt.Key.Key_Delete and editable:
            if self.delete_handler is not None:
                self.delete_handler()
            else:
                rows = sorted({index.row() for index in self.selectedIndexes()}, reverse=True)
                for row in rows:
                    self.removeRow(row)
            event.accept()
        else:
            super().keyPressEvent(event)


class _TablePopup(QDialog):
    """Table in a pop-out window: editable with CSV import, or read-only with Copy."""

    def __init__(
        self,
        parent,
        title,
        headers,
        rows,
        *,
        on_save=None,
        material_choices=None,
        read_only=False,
        row_tags=None,
        min_rows=None,
        column_choices=None,
        validate=None,
    ):
        """``on_save(rows)`` gets the filled rows on Save.  With ``row_tags`` (one tag per
        row of ``rows``) it gets ``on_save(rows, tags)``: each saved row's tag, which stays
        with its row when rows are deleted, inserted or edited, and None for a row added,
        pasted or imported here.  ``on_save`` returning False keeps the table open (any
        other result closes it).

        ``min_rows``: rows of an editable table at least (default: the rows plus one empty
        row, at least 3).  ``column_choices``: ``{column: [texts]}`` offered in an editable
        drop-down (``material_choices``: the same for column 1).  ``validate(rows)``: the
        messages of rows that must not be applied (they are shown; nothing is applied)."""
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setObjectName("subsurfaceDialog")
        apply_style(self, "subsurface.qss")
        self._headers = headers
        self._on_save = on_save
        self._material_choices = material_choices
        self._tagged = row_tags is not None
        self._validate = validate
        self._read_only = bool(read_only)
        self._bulk = False  # rows are being filled: no automatic empty row

        layout = QVBoxLayout(self)
        if read_only:
            n_rows = len(rows)
        else:
            if min_rows is None:
                min_rows = max(3, len(rows) + 1)
            n_rows = max(int(min_rows), len(rows))
        self.table = DeletableTableWidget(n_rows, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setObjectName("dataTable")
        for r, row in enumerate(rows):
            for c, value in enumerate(row[: len(headers)]):
                self.table.setItem(r, c, QTableWidgetItem("" if value is None else str(value)))
        for r, tag in enumerate((row_tags or [])[: len(rows)]):
            # the tag rides on the row's first cell, so it moves and goes with the row
            item = self.table.item(r, 0)
            if item is None:
                item = QTableWidgetItem("")
                self.table.setItem(r, 0, item)
            item.setData(_TAG_ROLE, tag)
        choices = dict(column_choices or {})
        if material_choices and 1 not in choices and len(headers) > 1:
            choices[1] = material_choices
        self._delegates = []
        for column, names in choices.items():
            if 0 <= int(column) < len(headers) and not read_only:
                delegate = _ChoiceDelegate(names, self.table)
                self.table.setItemDelegateForColumn(int(column), delegate)
                self._delegates.append(delegate)
        layout.addWidget(self.table, 1)

        hint = QLabel()
        bind(self, hint, "Ctrl+V pastes cells copied from a spreadsheet, Ctrl+C copies the selected rows; right-click for more. Save applies the changes and closes the table.")
        hint.setObjectName("mutedHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QHBoxLayout()
        b_open = QPushButton()
        bind(self, b_open, "Open…")
        b_open.setObjectName("outlineButton")
        b_open.setCursor(Qt.CursorShape.PointingHandCursor)
        b_open.clicked.connect(self._import)
        b_add = QPushButton()
        bind(self, b_add, "Insert row")
        b_add.setObjectName("outlineButton")
        b_add.setCursor(Qt.CursorShape.PointingHandCursor)
        # one bind per widget (the text); the tooltips are set once (a modal pop-up)
        b_add.setToolTip(self.tr("Insert an empty row below the current row"))
        b_add.clicked.connect(lambda: self.insert_row(below=True))
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        b_delete = QPushButton()
        bind(self, b_delete, "Delete rows")
        b_delete.setObjectName("outlineButton")
        b_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        b_delete.setToolTip(self.tr("Delete the selected rows (also with the Delete key)"))
        b_delete.clicked.connect(self.delete_selected_rows)
        b_save = QPushButton()
        bind(self, b_save, "Save")
        b_save.setObjectName("dialogPrimary")
        b_save.setCursor(Qt.CursorShape.PointingHandCursor)
        b_save.clicked.connect(self._save)
        b_close = QPushButton()
        bind(self, b_close, "Close")
        b_close.setObjectName("dialogCancel")
        b_close.setCursor(Qt.CursorShape.PointingHandCursor)
        b_close.clicked.connect(self.accept)
        # the parts a check script uses
        self.btn_open, self.btn_insert, self.btn_delete = b_open, b_add, b_delete
        self.btn_save, self.btn_close = b_save, b_close
        self.table.copy_handler = self.copy_selection
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        if read_only:
            self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            hint.hide()
            b_copy = QPushButton()
            bind(self, b_copy, "Copy")
            b_copy.setObjectName("outlineButton")
            b_copy.setCursor(Qt.CursorShape.PointingHandCursor)
            b_copy.setToolTip(self.tr("Copy the table (for Excel and other programs)"))
            b_copy.clicked.connect(self._copy)
            buttons.addWidget(b_copy)
            for b in (b_open, b_add, b_delete, b_save):
                b.hide()
        else:
            self.table.paste_handler = self.paste
            self.table.delete_handler = self.delete_selected_rows
            self.table.itemSelectionChanged.connect(self._update_buttons)
            self.table.itemChanged.connect(self._on_item_changed)
            buttons.addWidget(b_open)
            buttons.addWidget(b_add)
            buttons.addWidget(b_delete)
        buttons.addStretch()
        if not read_only:
            buttons.addWidget(b_save)
        buttons.addWidget(b_close)
        layout.addLayout(buttons)
        self._update_buttons()
        # at least as wide as the button row (German at 130 % text: no button is cut),
        # centred over the app window and inside the screen, also once it is shown
        need = self.layout().sizeHint().width()
        self.resize(max(760 if len(headers) > 2 else 380, need), 460)
        setup_popup(self, min_w=max(360, need), min_h=300)

    # ------------------------------------------------------------------ rows
    def _selected_rows(self):
        """The selected rows, top to bottom."""
        return sorted({index.row() for index in self.table.selectedIndexes()})

    def _update_buttons(self):
        """"Delete rows" only while rows are selected."""
        self.btn_delete.setEnabled(not self._read_only and bool(self._selected_rows()))

    def _row_filled(self, row):
        """True when a cell of ``row`` holds text."""
        for column in range(self.table.columnCount()):
            item = self.table.item(row, column)
            if item is not None and item.text().strip():
                return True
        return False

    def _ensure_blank_row(self):
        """Keep one empty row at the end of an editable table (to type the next row in)."""
        if self._read_only:
            return
        count = self.table.rowCount()
        if count == 0 or self._row_filled(count - 1):
            self._bulk = True
            try:
                self.table.insertRow(count)
            finally:
                self._bulk = False

    def _on_item_changed(self, item):
        """Typing into the last row adds the next empty row."""
        if self._bulk or item is None or item.row() != self.table.rowCount() - 1:
            return
        if item.text().strip():
            self._ensure_blank_row()

    def insert_row(self, below=True, row=None):
        """Insert an empty row below (or above) ``row`` (default: the current row; at the
        end when there is none) and make it the current row; returns its index."""
        if row is None:
            row = self.table.currentRow()
        if row is None or row < 0:
            at = self.table.rowCount()
        else:
            at = row + 1 if below else row
        self._bulk = True
        try:
            self.table.insertRow(at)
        finally:
            self._bulk = False
        self.table.setCurrentCell(at, 0)
        self._update_buttons()
        return at

    def delete_selected_rows(self):
        """Delete the selected rows (their tags go with them); returns how many."""
        rows = self._selected_rows()
        self._bulk = True
        try:
            for row in reversed(rows):
                self.table.removeRow(row)
        finally:
            self._bulk = False
        self._ensure_blank_row()
        self._update_buttons()
        return len(rows)

    def paste(self, text=None):
        """Paste a block of cells (default: the clipboard's text) at the current cell (the
        first empty row when there is none), adding rows as needed; returns the number of
        rows written.  Cells keep their text (a decimal comma too); a row keeps its tag."""
        if self._read_only:
            return 0
        if text is None:
            text = QGuiApplication.clipboard().text()
        block = _without_header(_split_block(text))
        if not block:
            return 0
        row0 = self.table.currentRow()
        col0 = self.table.currentColumn()
        if row0 < 0:
            row0 = next(
                (r for r in range(self.table.rowCount()) if not self._row_filled(r)),
                self.table.rowCount(),
            )
            col0 = 0
        col0 = max(0, col0)
        self._bulk = True
        try:
            for i, cells in enumerate(block):
                row = row0 + i
                if row >= self.table.rowCount():
                    self.table.insertRow(row)
                for j, value in enumerate(cells):
                    column = col0 + j
                    if column >= self.table.columnCount():
                        break
                    item = self.table.item(row, column)
                    if item is None:
                        self.table.setItem(row, column, QTableWidgetItem(value))
                    else:
                        item.setText(value)
        finally:
            self._bulk = False
        self._ensure_blank_row()
        self.table.clearSelection()
        self.table.setCurrentCell(row0, col0)
        self._update_buttons()
        return len(block)

    def copy_selection(self):
        """Copy the selected rows (every filled row when none is selected) as tab-separated
        text, numbers in the system's format (as :meth:`_copy`); returns the rows copied."""
        selected = self._selected_rows()
        out = []
        for r in selected or range(self.table.rowCount()):
            row = []
            for c in range(self.table.columnCount()):
                item = self.table.item(r, c)
                row.append(item.text().strip() if item else "")
            if any(row):
                out.append(row)
        lines = ["\t".join(self._cell(cell) for cell in row) for row in out]
        QGuiApplication.clipboard().setText("\n".join(lines))
        return len(out)

    # ------------------------------------------------------------------ menu
    def context_menu(self, pos=None) -> QMenu:
        """The right-click menu at ``pos`` (viewport coordinates; None: the current row):
        insert above / below, delete the selected rows, copy, paste (read-only: copy).
        Not shown yet (:meth:`_context_menu` shows it)."""
        menu = QMenu(self)
        row = self.table.rowAt(pos.y()) if pos is not None else self.table.currentRow()
        if row >= 0 and row not in self._selected_rows():
            self.table.selectRow(row)
        if not self._read_only:
            above = menu.addAction(self.tr("Insert row above"))
            above.setObjectName("insertAbove")
            above.triggered.connect(lambda: self.insert_row(below=False, row=row))
            below = menu.addAction(self.tr("Insert row below"))
            below.setObjectName("insertBelow")
            below.triggered.connect(lambda: self.insert_row(below=True, row=row))
            delete = menu.addAction(self.tr("Delete selected rows"))
            delete.setObjectName("deleteRows")
            delete.setEnabled(bool(self._selected_rows()))
            delete.triggered.connect(self.delete_selected_rows)
            menu.addSeparator()
        copy = menu.addAction(self.tr("Copy"))
        copy.setObjectName("copy")
        copy.setShortcut(QKeySequence(QKeySequence.StandardKey.Copy))
        copy.triggered.connect(self.copy_selection)
        if not self._read_only:
            paste = menu.addAction(self.tr("Paste"))
            paste.setObjectName("paste")
            paste.setShortcut(QKeySequence(QKeySequence.StandardKey.Paste))
            paste.triggered.connect(lambda: self.paste())
        return menu

    def _context_menu(self, pos):
        self.context_menu(pos).exec(self.table.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ copy / import
    @staticmethod
    def _cell(text):
        """A cell for the clipboard: a number in the system's format (a German Excel wants
        a decimal comma) with the decimals as typed (a decimal comma counts too) and no
        group separator (pasted back, "1,234" would read as 1.234); a number with an
        exponent and any other text as it is."""
        v = _num(text)
        if v is None:
            return text
        plain = str(text).strip().replace(",", ".")
        if "e" in plain.lower():
            return text
        digits = len(plain.split(".")[1]) if "." in plain else 0
        loc = QLocale.system()
        loc.setNumberOptions(loc.numberOptions() | QLocale.NumberOption.OmitGroupSeparator)
        return loc.toString(v, "f", digits)

    def _copy(self):
        """Copy headers and rows as tab-separated text, numbers in the system's format.

        Spreadsheets read pasted numbers with the operating system's locale (a
        German Excel wants a decimal comma).
        """
        lines = ["\t".join(self._headers)]
        lines += ["\t".join(self._cell(c) for c in row) for row in self.rows()]
        QGuiApplication.clipboard().setText("\n".join(lines))

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import table"),
            paths.data_dir(),
            self.tr("CSV/Text (*.csv *.txt);;All files (*)"),
        )
        if not path:
            return
        try:
            with open(path, newline="", encoding="utf-8") as f:
                sample = f.read(2048)
                f.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t ")
                except csv.Error:
                    dialect = csv.excel
                data = [r for r in csv.reader(f, dialect) if any(str(c).strip() for c in r)]
        except OSError as exc:
            QMessageBox.warning(
                self,
                self.tr("Import"),
                self.tr("Could not read the file:\n%1").replace("%1", str(exc)),
            )
            return
        # skip a header row: no cell of it is numeric (data rows may start with a name)
        if data and all(_num(cell) is None for cell in data[0]):
            data = data[1:]
        self._bulk = True
        try:
            self.table.setRowCount(len(data) + 1)
            self.table.clearContents()
            for r, row in enumerate(data):
                for c in range(min(len(self._headers), len(row))):
                    self.table.setItem(r, c, QTableWidgetItem(str(row[c]).strip()))
        finally:
            self._bulk = False
        self._update_buttons()
        self._imported_path = path

    def rows(self):
        """Return the text currently stored in the popup table."""
        return [row for _tag, row in self.tagged_rows()]

    def tagged_rows(self):
        """``[(tag, row)]`` of the filled rows: the row's text and the tag it was opened
        with (None for a row added or imported here)."""
        out = []
        for r in range(self.table.rowCount()):
            row = []
            for c in range(self.table.columnCount()):
                item = self.table.item(r, c)
                row.append(item.text().strip() if item else "")
            if any(row):
                first = self.table.item(r, 0)
                out.append((first.data(_TAG_ROLE) if first is not None else None, row))
        return out

    def _compact(self):
        """Remove the empty rows between filled rows (a message's row numbers are then the
        table's), keeping one empty row at the end."""
        self._bulk = True
        try:
            for r in reversed(range(self.table.rowCount())):
                if not self._row_filled(r):
                    self.table.removeRow(r)
        finally:
            self._bulk = False
        self._ensure_blank_row()

    def _save(self):
        """Check the rows (``validate``), apply them (``on_save``) and close the table;
        nothing is applied while a row is refused.  Returns True when it was applied."""
        if self.table.state() == QTableWidget.State.EditingState:
            # the cell being typed in counts: close its editor (the text is committed)
            self.table.setCurrentItem(None)
        self._compact()
        tagged = self.tagged_rows()
        rows = [row for _tag, row in tagged]
        if self._validate is not None:
            problems = [str(p) for p in (self._validate(rows) or []) if p]
            if problems:
                shown = problems[:12]
                if len(problems) > len(shown):
                    more = self.tr("… and %1 more.").replace("%1", str(len(problems) - len(shown)))
                    shown.append(more)
                QMessageBox.warning(
                    self,
                    self.windowTitle(),
                    self.tr("Please correct the table; nothing was applied:")
                    + "\n\n"
                    + "\n".join(shown),
                )
                return False
        result = None
        if self._on_save is not None:
            if self._tagged:
                result = self._on_save(rows, [tag for tag, _row in tagged])
            else:
                result = self._on_save(rows)
        if result is False:
            return False
        self.accept()
        return True
