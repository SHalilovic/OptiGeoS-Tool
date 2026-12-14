# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Image documentation: the photos and plans of one BHE system.

Opened from the 'Image documentation' card of the system page.  The user adds photos
(PNG, JPG) and plans (a page of a PDF, :func:`gui.core.photos.pdf_supported`), sees
them as thumbnails, edits their captions, puts them in order (buttons or drag and drop)
and deletes them.  Each image is reduced on import and stored inside the project file
(:mod:`gui.core.photos`); the footer shows what the images add to the file.  A click on
the preview or a double-click in the list shows the image large in a window of its own
(:meth:`PhotoDialog.open_viewer`, from PR #7).

The window edits a copy: Save hands the photos in their order to the system page
(``data_saved``), which stores them in the project.  Back, Cancel and Esc ask first when
the images were changed (Save · Discard · Cancel,
:class:`~gui.widgets.leave_guard.GuardedForm`; batch T3); Discard drops the changes.
"""

from __future__ import annotations

import datetime as _dt
import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from gui.core import photos, ui_utils
from gui.core.i18n import bind
from gui.style import apply_style, fit_px
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets.icons import icon
from gui.widgets.leave_guard import GuardedForm
from gui.widgets.page_chrome import add_back_row, add_title_details_row, open_project_details
from gui.widgets.scalable_image_label import ScalableImageLabel

#: the photos of a project above this size [bytes] make the size line a warning
LARGE_PROJECT_BYTES = 20 * 1024 * 1024
_ID_ROLE = Qt.ItemDataRole.UserRole
# the image viewer opens at this share of the screen
VIEWER_SCREEN_SHARE = 0.8


class _PreviewLabel(QLabel):
    """The preview of the chosen image; a left click on it emits ``clicked``."""

    clicked = Signal()

    def mouseReleaseEvent(self, event):  # noqa: N802 (Qt API)
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class PhotoDialog(GuardedForm, QDialog):
    """The photo and plan manager of one system (see the module doc).

    ``entries``: the system's photos as stored (:func:`gui.core.photos.photos_of`);
    ``system_name``: shown under the title; ``project_bytes``: what all photos of the
    project take in its file now (the other systems' count too).
    """

    data_saved = Signal(list)

    def __init__(self, parent=None, entries=None, system_name="", project_bytes=0):
        super().__init__(parent)
        bind(self, self, "OptiGeoS - Image documentation", how="window")
        self.setObjectName("photoDialog")
        apply_style(self, "photos.qss")
        self._entries = {}
        self._order = []
        for entry in entries or []:
            if photos.is_photo(entry):
                entry = dict(entry)
                entry.setdefault("id", os.urandom(16).hex())
                self._entries[entry["id"]] = entry
                self._order.append(entry["id"])
        self._initial = [dict(self._entries[pid]) for pid in self._order]
        self._initial_bytes = photos.stored_bytes(self._initial)
        self._others_bytes = max(0, int(project_bytes or 0) - self._initial_bytes)
        self._status = ""

        main = QVBoxLayout(self)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(10)
        self.btn_back = add_back_row(main, self.reject)
        _heading, title_lbl, self._subtitle, self.btn_details = add_title_details_row(
            main,
            "",
            subtitle=str(system_name or ""),
            on_details=lambda: open_project_details(self),
            translucent=True,
            wrap=True,
        )
        bind(self, title_lbl, "Image documentation")
        self._build_toolbar(main)
        self._build_body(main)

        self.lbl_size = QLabel()
        self.lbl_size.setObjectName("photoSize")
        self.lbl_size.setWordWrap(True)
        _cancel, self.btn_save = add_dialog_footer(
            main,
            self.reject,
            self.save_and_close,
            extra_leading=((self.lbl_size, Qt.AlignmentFlag.AlignLeft),),
        )
        self._fill_list()
        ui_utils.setup_dialog(self, scrollable=False, min_w=720, min_h=560)

    # ------------------------------------------------------------------ UI
    def _build_toolbar(self, parent_layout):
        row = QHBoxLayout()
        row.setSpacing(12)
        self.btn_add = QPushButton()
        bind(self, self.btn_add, "Add images…")
        self.btn_add.setObjectName("photoAdd")
        self.btn_add.setIcon(icon("plus", "#3E6313", 16))
        self.btn_add.setIconSize(QSize(16, 16))
        self.btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add.clicked.connect(self._on_add)
        row.addWidget(self.btn_add, 0, Qt.AlignmentFlag.AlignTop)
        self.lbl_hint = QLabel()
        self.lbl_hint.setObjectName("photoHint")
        self.lbl_hint.setWordWrap(True)
        row.addWidget(self.lbl_hint, 1)
        parent_layout.addLayout(row)

    def _build_body(self, parent_layout):
        body = QHBoxLayout()
        body.setSpacing(16)

        self.list = QListWidget()
        self.list.setObjectName("photoList")
        self.list.setViewMode(QListWidget.ViewMode.ListMode)
        self.list.setIconSize(QSize(fit_px(120), fit_px(90)))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.setWordWrap(True)
        self.list.setSpacing(2)
        self.list.currentItemChanged.connect(lambda *_: self._show_current())
        self.list.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.list.model().rowsMoved.connect(lambda *_: self._update_buttons())
        body.addWidget(self.list, 1)

        card = QFrame()
        card.setObjectName("photoCard")
        card.setFixedWidth(fit_px(380))
        card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        column = QVBoxLayout(card)
        column.setContentsMargins(14, 14, 14, 14)
        column.setSpacing(8)
        self.lbl_preview = _PreviewLabel()
        self.lbl_preview.setObjectName("photoPreview")
        self.lbl_preview.clicked.connect(self.open_viewer)
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setFixedSize(fit_px(350), fit_px(262))
        column.addWidget(self.lbl_preview, 0, Qt.AlignmentFlag.AlignHCenter)
        cap_lbl = QLabel()
        bind(self, cap_lbl, "Caption")
        cap_lbl.setObjectName("photoFieldLabel")
        column.addWidget(cap_lbl)
        self.inp_caption = QLineEdit()
        self.inp_caption.setObjectName("photoCaption")
        bind(
            self,
            self.inp_caption,
            "Caption shown under the image in the report",
            how="placeholder",
        )
        self.inp_caption.textEdited.connect(self._on_caption_edited)
        column.addWidget(self.inp_caption)
        self.lbl_info = QLabel()
        self.lbl_info.setObjectName("photoInfo")
        self.lbl_info.setWordWrap(True)
        column.addWidget(self.lbl_info)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.btn_up = self._small_button("Move up", self._move_up)
        self.btn_down = self._small_button("Move down", self._move_down)
        self.btn_delete = self._small_button("Delete", self._delete)
        self.btn_delete.setObjectName("photoDelete")
        for button in (self.btn_up, self.btn_down, self.btn_delete):
            buttons.addWidget(button)
        column.addLayout(buttons)
        self.lbl_order = QLabel()
        self.lbl_order.setObjectName("photoHint")
        self.lbl_order.setWordWrap(True)
        bind(
            self,
            self.lbl_order,
            "The report shows the images in this order; you can also drag them in the list.",
        )
        column.addWidget(self.lbl_order)
        column.addStretch(1)
        body.addWidget(card, 0)
        parent_layout.addLayout(body, 1)

    def _small_button(self, text, slot):
        button = QPushButton()
        bind(self, button, text)
        button.setObjectName("photoButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    def retranslateUi(self):
        """The texts made in code, in the new language."""
        self._show_hint()
        self._refresh_items()
        self._show_current()

    # --------------------------------------------------------------- content
    def collect_state(self) -> list:
        """The photos in the order of the list, with their captions (copies)."""
        out = []
        for row in range(self.list.count()):
            pid = self.list.item(row).data(_ID_ROLE)
            if pid in self._entries:
                out.append(dict(self._entries[pid]))
        return out

    def has_changes(self) -> bool:
        """Photos, captions or their order differ from what the system has stored."""
        return self.collect_state() != self._initial

    def take_snapshot(self) -> None:
        """The state a close compares with (``GuardedForm``): the photos as the system
        stores them, i.e. as the window opened."""
        self._guard_snapshot = [dict(entry) for entry in self._initial]

    def _fill_list(self):
        self.list.clear()
        for pid in self._order:
            self._add_item(self._entries[pid])
        if self.list.count():
            self.list.setCurrentRow(0)
        self._show_hint()
        self._show_current()

    def _item_text(self, entry) -> str:
        caption = str(entry.get("caption") or "").strip()
        return caption or self.tr("(no caption) %1").replace("%1", str(entry.get("name") or ""))

    def _add_item(self, entry):
        item = QListWidgetItem(self._item_text(entry))
        item.setData(_ID_ROLE, entry["id"])
        thumb = photos.thumbnail(entry, fit_px(120), fit_px(90))
        if not thumb.isNull():
            item.setIcon(QIcon(QPixmap.fromImage(thumb)))
        item.setToolTip(self._item_tip(entry))
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsDragEnabled)
        self.list.addItem(item)
        return item

    def _refresh_items(self):
        for row in range(self.list.count()):
            item = self.list.item(row)
            entry = self._entries.get(item.data(_ID_ROLE))
            if entry is not None:
                item.setText(self._item_text(entry))
                item.setToolTip(self._item_tip(entry))

    def _item_tip(self, entry) -> str:
        name = str(entry.get("name") or "")
        tip = self.tr("Double-click to enlarge")
        return f"{name}\n{tip}" if name else tip

    def _current_entry(self):
        item = self.list.currentItem()
        return None if item is None else self._entries.get(item.data(_ID_ROLE))

    def _show_hint(self):
        if photos.pdf_supported():
            text = self.tr(
                "Photos (PNG, JPG) and plans (PDF, one page each). Each image is reduced to "
                "%1 px on its longest side and stored in the project file, so it travels "
                "with the project. The report shows the images with their captions (section "
                "'Photos and plans')."
            )
        else:
            text = self.tr(
                "Photos and plans as PNG or JPG (add a PDF plan as an image). Each image is "
                "reduced to %1 px on its longest side and stored in the project file, so it "
                "travels with the project. The report shows the images with their captions "
                "(section 'Photos and plans')."
            )
        self.lbl_hint.setText(text.replace("%1", str(photos.MAX_SIDE)))

    def _show_current(self):
        entry = self._current_entry()
        self.inp_caption.setEnabled(entry is not None)
        shown = False
        if entry is None:
            self.lbl_preview.setPixmap(QPixmap())
            self.lbl_preview.setText(
                self.tr("No images yet.") if not self.list.count() else self.tr("Choose an image.")
            )
            self.inp_caption.setText("")
            self.lbl_info.setText("")
        else:
            image = photos.thumbnail(entry, self.lbl_preview.width(), self.lbl_preview.height())
            if image.isNull():
                self.lbl_preview.setPixmap(QPixmap())
                self.lbl_preview.setText(self.tr("The image cannot be shown."))
            else:
                self.lbl_preview.setText("")
                self.lbl_preview.setPixmap(QPixmap.fromImage(image))
                shown = True
            if self.inp_caption.text() != str(entry.get("caption") or ""):
                self.inp_caption.setText(str(entry.get("caption") or ""))
            self.lbl_info.setText(self._info_text(entry))
        # a click on the preview shows the image large (open_viewer)
        self.lbl_preview.setToolTip(self.tr("Click to enlarge") if shown else "")
        if shown:
            self.lbl_preview.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.lbl_preview.unsetCursor()
        self._update_buttons()
        self._show_size()

    def _info_text(self, entry) -> str:
        source = str(entry.get("name") or "")
        if entry.get("source") == "pdf" and entry.get("page"):
            page = str(entry.get("page"))
            source = self.tr("%1, page %2").replace("%2", page).replace("%1", source)
        lines = [
            self.tr("File: %1").replace("%1", source),
            self.tr("Stored: %1 × %2 px, %3, %4")
            .replace("%4", photos.size_text(photos.stored_bytes([entry])))
            .replace("%3", str(entry.get("format") or "").upper())
            .replace("%2", str(entry.get("height") or "?"))
            .replace("%1", str(entry.get("width") or "?")),
        ]
        added = _local_time(entry.get("added_utc"))
        if added:
            lines.append(self.tr("Added: %1").replace("%1", added))
        return "\n".join(lines)

    def _update_buttons(self):
        row = self.list.currentRow()
        has = row >= 0 and self.list.count() > 0
        self.btn_up.setEnabled(has and row > 0)
        self.btn_down.setEnabled(has and row < self.list.count() - 1)
        self.btn_delete.setEnabled(has)

    def _show_size(self):
        """The footer line: the images of this system and what all photos add to the file."""
        state = self.collect_state()
        mine = photos.stored_bytes(state)
        total = self._others_bytes + mine
        text = (
            self.tr("Images of this system: %1 (%2). All images add %3 to the project file.")
            .replace("%3", photos.size_text(total))
            .replace("%2", photos.size_text(mine))
            .replace("%1", str(len(state)))
        )
        change = mine - self._initial_bytes
        if state != self._initial:
            sign = "+" if change >= 0 else "−"
            text += " " + self.tr("Not saved yet: %1.").replace(
                "%1", f"{sign}{photos.size_text(abs(change))}"
            )
        if self._status:
            text = f"{self._status} {text}"
        large = total > LARGE_PROJECT_BYTES
        if large:
            text += " " + self.tr(
                "A large project file is slow to open and to mail: consider fewer images."
            )
        self.lbl_size.setProperty("state", "warn" if large else "")
        self.lbl_size.style().unpolish(self.lbl_size)
        self.lbl_size.style().polish(self.lbl_size)
        self.lbl_size.setText(text)

    # --------------------------------------------------------------- viewer
    def _on_item_double_clicked(self, item):
        self.open_viewer(self._entries.get(item.data(_ID_ROLE)))

    def open_viewer(self, entry=None):
        """Show ``entry`` (default: the chosen image) large in a window of its own (PR #7):
        about 80 % of the screen, fitted to the window as it is resized, never enlarged
        beyond 100 %.  Title: the caption, else the file name.  The stored image is shown
        as it is (already turned upright on import).  Returns the window (None: no image)."""
        if not isinstance(entry, dict):
            entry = self._current_entry()
        if entry is None:
            return None
        pixmap = QPixmap.fromImage(photos.image_of(entry))
        if pixmap.isNull():
            return None
        viewer = QDialog(self)
        viewer.setObjectName("photoViewer")
        viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        apply_style(viewer, "photos.qss")
        caption = str(entry.get("caption") or "").strip()
        viewer.setWindowTitle(caption or str(entry.get("name") or ""))
        layout = QVBoxLayout(viewer)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addWidget(ScalableImageLabel(pixmap, viewer), 1)
        screen = self.screen()
        if screen is not None:
            area = screen.availableGeometry()
            viewer.resize(
                int(area.width() * VIEWER_SCREEN_SHARE), int(area.height() * VIEWER_SCREEN_SHARE)
            )
        else:
            viewer.resize(960, 720)
        # centred over the app window, inside the screen; size grip and maximize button
        ui_utils.setup_popup(viewer, min_w=320, min_h=240, frac=VIEWER_SCREEN_SHARE)
        viewer.open()
        return viewer

    # --------------------------------------------------------------- actions
    def _file_filter(self) -> str:
        patterns = " ".join(f"*{suffix}" for suffix in photos.IMAGE_SUFFIXES)
        if photos.pdf_supported():
            text = self.tr("Images and plans (%1 *.pdf);;Images (%2);;PDF plans (*.pdf)")
            return text.replace("%2", patterns).replace("%1", patterns)
        return self.tr("Images (%1)").replace("%1", patterns)

    def _on_add(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, self.tr("Add images"), os.path.expanduser("~"), self._file_filter()
        )
        if paths:
            self.add_files(paths)

    def _pdf_page(self, path):
        """The page of the PDF ``path`` to import (1 when it has one page; None: cancelled)."""
        count = photos.pdf_page_count(path)
        if count <= 1:
            return 1
        page, ok = QInputDialog.getInt(
            self,
            self.tr("Plan page"),
            self.tr("%1 has %2 pages. Which page should be added?")
            .replace("%2", str(count))
            .replace("%1", os.path.basename(path)),
            1,
            1,
            count,
        )
        return page if ok else None

    def add_files(self, paths) -> list:
        """Import the images / PDF plans ``paths`` (reduced, :mod:`gui.core.photos`) and add
        them at the end of the list; a file that cannot be read is named in one message.
        Returns the photos added."""
        added, failed = [], []
        before = photos.stored_bytes(self.collect_state())
        for path in paths:
            try:
                if os.path.splitext(path)[1].lower() == photos.PDF_SUFFIX:
                    if not photos.pdf_supported():
                        raise photos.PhotoError(
                            self.tr("%1: PDF plans cannot be read here; add it as an image.")
                            .replace("%1", os.path.basename(path))
                        )
                    page = self._pdf_page(path)
                    if page is None:
                        continue
                    entry = photos.import_pdf_page(path, page)
                else:
                    entry = photos.import_image(path)
            except photos.PhotoError as exc:
                failed.append(str(exc))
                continue
            self._entries[entry["id"]] = entry
            self._add_item(entry)
            added.append(entry)
        if added:
            self.list.setCurrentRow(self.list.count() - 1)
            grown = photos.stored_bytes(self.collect_state()) - before
            self._status = (
                self.tr("Images added: %1 (+%2).")
                .replace("%2", photos.size_text(grown))
                .replace("%1", str(len(added)))
            )
        self._show_current()
        if failed:
            QMessageBox.warning(self, self.tr("Add images"), "\n".join(failed))
        return added

    def _on_caption_edited(self, text):
        item = self.list.currentItem()
        entry = self._current_entry()
        if entry is None or item is None:
            return
        entry["caption"] = text
        item.setText(self._item_text(entry))
        self._show_size()

    def _move(self, step):
        row = self.list.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < self.list.count():
            return
        item = self.list.takeItem(row)
        self.list.insertItem(target, item)
        self.list.setCurrentRow(target)
        self._show_current()

    def _move_up(self):
        self._move(-1)

    def _move_down(self):
        self._move(1)

    def _delete(self):
        row = self.list.currentRow()
        if row < 0:
            return
        item = self.list.takeItem(row)
        self._entries.pop(item.data(_ID_ROLE), None)
        self._status = ""
        if self.list.count():
            self.list.setCurrentRow(min(row, self.list.count() - 1))
        self._show_current()

    def save_and_close(self):
        """Hand the photos in their order to the system page and close (Save, also from
        the question when the page closes with changes)."""
        self.data_saved.emit(self.collect_state())
        self.accept()


def _local_time(iso_utc):
    """An ISO time (UTC) as local "dd.mm.yyyy HH:MM" ("" when not known)."""
    if not iso_utc:
        return ""
    try:
        moment = _dt.datetime.fromisoformat(str(iso_utc))
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone().strftime("%d.%m.%Y %H:%M")
