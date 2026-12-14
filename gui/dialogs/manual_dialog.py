# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The user manual in a window of its own (Help > User manual, F1; batch 17).

One source for the PDF and the window (batch P2, decision 13 C): the Markdown of the PDF
manual with its pictures, ``docs/manual/pdf/user_manual_en.md`` and ``handbuch_de.md``
(:func:`gui.core.paths.manual_path`, found the same way the app finds ``data/``), turned
into HTML by the converter of the PDF (:mod:`gui.core.manual_markup`, ``target="app"``):
the same numbered chapters and sections, numbered figures with their captions, boxes and
tables.  The window shows the file of the interface language (``settings["language"]``,
English by default; the other language when that file is missing) in a QTextBrowser.  The
table of contents at the top, below the title, is built from the chapters and sections each
time the file is read; a click on an entry, or on a figure reference, scrolls to it.  The
pictures fit the window: at most their natural size and their share of the text width,
fitted again after the window is resized.  The window is not modal, so it can stay open next
to the forms; when the language changes, it shows the manual in the new language.
"""

from __future__ import annotations

import html
import os
import re
from typing import Optional

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QImageReader,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from gui.core import paths, settings
from gui.core.manual_markup import APP_CSS, TEXTS, Converter
from gui.core.ui_utils import setup_popup
from gui.style import C, fit_px

#: a heading target of the converter: ``hN`` is the N-th heading of the text
_HEADING_ID = re.compile(r"^h(\d+)$")
#: the natural width of a picture file (read once, without decoding the picture)
_NATURAL_WIDTH: dict = {}


def manual_language(code=None) -> str:
    """The language of the manual for ``code`` (None: the interface language of the
    settings, German by default)."""
    raw = settings.get("language") if code is None else code
    return settings.normalize_language(raw)


def manual_file(language: str) -> tuple:
    """``(path, language)`` of the manual in ``language``, else of the other language;
    ``(None, language)`` when neither file exists."""
    order = [language] + [code for code in settings.LANGUAGES if code != language]
    for code in order:
        path = paths.manual_path(code)
        if os.path.isfile(path):
            return path, code
    return None, language


def manual_html(text: str, base_dir: str, language: str) -> tuple:
    """``(html, converter)`` of the manual's Markdown ``text`` for the window: the title
    block from the front matter, the contents (one row per chapter and section, linked to
    ``#hN``; the appendix rows unnumbered as in the PDF) and the body
    (:class:`gui.core.manual_markup.Converter` with ``target="app"``; picture paths relative
    to ``base_dir``)."""
    lang = language if language in TEXTS else "en"
    conv = Converter(text, base_dir, lang, target="app")
    body = conv.convert()
    texts = TEXTS[lang]
    title = conv.meta.get("title") or texts["title"]
    head = [f"<h1>{html.escape(title)}</h1>"]
    for key in ("subtitle", "version"):
        if conv.meta.get(key):
            head.append(f'<p class="caption">{html.escape(conv.meta[key])}</p>')
    rows = [f'<p style="font-size: x-large; font-weight: bold; margin-top: 12px;">'
            f'{html.escape(texts["contents"])}</p>']
    for level, number, heading, anchor in conv.headings:
        label = re.sub(r"<[^>]+>", "", conv.inline(heading))
        shown = (f"{number}&nbsp;&nbsp;" if number else "") + label
        link = f'<a href="#{anchor}">{shown}</a>'
        if level == 1:
            rows.append(f'<p style="margin-top: 8px; margin-bottom: 0px;"><b>{link}</b></p>')
        else:
            rows.append(f'<p style="margin-left: 24px; margin-top: 0px; margin-bottom: 0px;">'
                        f"{link}</p>")
    document = "\n".join(head + rows + ["<hr/>", body])
    return document, conv


def _natural_width(path: str) -> int:
    """The width of the picture ``path`` in pixels (0: unreadable)."""
    if path not in _NATURAL_WIDTH:
        _NATURAL_WIDTH[path] = max(0, QImageReader(path).size().width())
    return _NATURAL_WIDTH[path]


def fit_figures(document: QTextDocument, text_width: float, figures: dict) -> int:
    """Give every picture of ``document`` whose name is in ``figures`` (URL -> (path, width
    in % of the text width), :attr:`Converter.figure_files`) the width
    ``min(natural width, pct / 100 · text_width)`` in pixels (the height follows); one edit
    block.  Returns the number of pictures fitted."""
    found = []
    block = document.firstBlock()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            if fragment.isValid() and fragment.charFormat().isImageFormat():
                fmt = fragment.charFormat().toImageFormat()
                entry = figures.get(fmt.name())
                if entry is not None:
                    found.append((fragment.position(), fragment.length(), fmt, entry))
            it += 1
        block = block.next()
    changes = []
    for position, length, fmt, (path, pct) in found:
        share = max(1, int(text_width * min(pct, 100.0) / 100.0))
        natural = _natural_width(path)
        width = min(natural, share) if natural > 0 else share
        if fmt.width() != width or fmt.hasProperty(QTextFormat.Property.ImageHeight):
            fmt.setWidth(width)
            fmt.clearProperty(QTextFormat.Property.ImageHeight)
            changes.append((position, length, fmt))
    if changes:
        cursor = QTextCursor(document)
        cursor.beginEditBlock()
        for position, length, fmt in changes:
            cursor.setPosition(position)
            cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
            cursor.setCharFormat(fmt)
        cursor.endEditBlock()
    return len(found)


def color_links(document: QTextDocument, color: Optional[str] = None) -> int:
    """Give every link of ``document`` the brand colour (``color``; None: ``C["brand"]``)
    and an underline; returns the number of link fragments.  The text import takes the
    link colour from the application palette (a palette on the text browser does not
    change it): with a dark system palette the links were light cyan on white (batch P1,
    B-10)."""
    link = QTextCharFormat()
    link.setForeground(QColor(color or C["brand"]))
    link.setFontUnderline(True)
    found = []
    block = document.firstBlock()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            if fragment.isValid() and fragment.charFormat().isAnchor():
                found.append((fragment.position(), fragment.length()))
            it += 1
        block = block.next()
    if found:
        cursor = QTextCursor(document)
        cursor.beginEditBlock()
        for position, length in found:
            cursor.setPosition(position)
            cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
            cursor.mergeCharFormat(link)
        cursor.endEditBlock()
    return len(found)


class ManualDialog(QDialog):
    """The manual window: a contents button, a search field and the manual text."""

    def __init__(self, parent: Optional[QWidget] = None, language: Optional[str] = None):
        super().__init__(parent)
        self.setObjectName("manualDialog")
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setModal(False)
        # None: the interface language (follows a change); else this language
        self._fixed_language = language
        #: the language of the manual shown and its file (None: not found)
        self.language: Optional[str] = None
        self.path: Optional[str] = None
        #: the pictures of the text shown (URL -> (path, width in %)), the converter's
        #: figure names (name -> number) and the text width they were fitted to
        self._figures: dict = {}
        self._figure_numbers: dict = {}
        self._fitted_width = -1
        self.setStyleSheet(
            f"QDialog#manualDialog {{ background: {C['canvas']}; }}"
            f"QTextBrowser#manualText {{ background: {C['surface']}; color: {C['ink']};"
            f" border: 1px solid {C['line']}; border-radius: 8px; }}"
            f"QLabel#manualStatus {{ color: {C['muted']}; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_contents = QPushButton()
        self.btn_contents.setObjectName("outlineButton")
        self.btn_contents.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_contents.clicked.connect(self.show_contents)
        bar.addWidget(self.btn_contents)
        bar.addStretch(1)
        self.inp_find = QLineEdit()
        self.inp_find.setObjectName("formInput")
        self.inp_find.setClearButtonEnabled(True)
        self.inp_find.setMinimumWidth(fit_px(220))
        self.inp_find.returnPressed.connect(self.find_next)
        self.inp_find.textChanged.connect(lambda *_: self.lbl_status.clear())
        bar.addWidget(self.inp_find)
        self.btn_find = QPushButton()
        self.btn_find.setObjectName("outlineButton")
        self.btn_find.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_find.clicked.connect(self.find_next)
        bar.addWidget(self.btn_find)
        layout.addLayout(bar)

        self.browser = QTextBrowser()
        self.browser.setObjectName("manualText")
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._follow)
        self.browser.document().setDocumentMargin(fit_px(18))
        layout.addWidget(self.browser, 1)
        self.lbl_status = QLabel()
        self.lbl_status.setObjectName("manualStatus")
        layout.addWidget(self.lbl_status)
        # the pictures follow the width of the window, once the resizing has paused
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(120)
        self._fit_timer.timeout.connect(self._fit)

        self.resize(fit_px(900), fit_px(820))
        # centred over the app window and inside the screen, also once it is shown
        setup_popup(self, min_w=520, min_h=400)
        self._retranslate()
        self.load()

    # --- content ---------------------------------------------------------------------
    def load(self, language: Optional[str] = None) -> bool:
        """Read the manual (``language``; None: the window's language) and show it from the
        top; False when no manual file was found."""
        wanted = manual_language(language if language is not None else self._fixed_language)
        path, used = manual_file(wanted)
        self.language, self.path = used, path
        self.lbl_status.clear()
        self._figures, self._figure_numbers, self._fitted_width = {}, {}, -1
        if path is None:
            self.browser.setPlainText(
                self.tr("The user manual was not found: %1").replace(
                    "%1", paths.manual_path(wanted)
                )
            )
            return False
        with open(path, encoding="utf-8-sig") as handle:
            text = handle.read()
        document, conv = manual_html(text, os.path.dirname(os.path.abspath(path)), used)
        self.browser.document().setDefaultStyleSheet(APP_CSS)
        self.browser.setHtml(document)
        self._figures = dict(conv.figure_files)
        self._figure_numbers = dict(conv.figures)
        self._fit()
        color_links(self.browser.document())
        self.show_contents()
        return True

    def text_width(self) -> int:
        """The width the text and the pictures have: the viewport less the margins."""
        margin = self.browser.document().documentMargin()
        return max(1, int(self.browser.viewport().width() - 2 * margin))

    def _fit(self) -> None:
        """Fit the pictures to the text width (only when it changed), keeping the reader's
        place: the block at the top of the view stays at the top."""
        width = self.text_width()
        if not self._figures or width == self._fitted_width:
            return
        bar = self.browser.verticalScrollBar()
        block = None
        if bar.value() > 0:
            block = self.browser.cursorForPosition(QPoint(0, 0)).block()
        fit_figures(self.browser.document(), width, self._figures)
        self._fitted_width = width
        if block is not None and block.isValid():
            self._scroll_to_block(block, move_cursor=False)

    def resizeEvent(self, event):  # noqa: N802 (Qt name)
        """Fit the pictures again shortly after the window was resized."""
        super().resizeEvent(event)
        self._fit_timer.start()

    def _scroll_to_block(self, block, move_cursor: bool = True) -> None:
        if move_cursor:
            self.browser.setTextCursor(QTextCursor(block))
        top = self.browser.document().documentLayout().blockBoundingRect(block).top()
        self.browser.verticalScrollBar().setValue(int(top))

    def _target_block(self, name: str):
        """The text block of the target ``name``: ``hN`` the N-th heading of the text (the
        converter numbers them in order; the manual's title is the only ``<h1>``), ``fig-x``
        the picture of that figure (the block above the caption "Figure n:"); None when
        there is no such target."""
        document = self.browser.document()
        match = _HEADING_ID.match(name)
        if match:
            wanted, count = int(match.group(1)), 0
            block = document.firstBlock()
            while block.isValid():
                if block.blockFormat().headingLevel() >= 2:
                    count += 1
                    if count == wanted:
                        return block
                block = block.next()
            return None
        number = self._figure_numbers.get(name)
        if number is None:
            return None
        word = TEXTS.get(self.language or "en", TEXTS["en"])["figure"]
        caption = f"{word} {number}:"
        block = document.firstBlock()
        while block.isValid():
            if block.text().startswith(caption):
                previous = block.previous()
                return previous if previous.isValid() else block
            block = block.next()
        return None

    def scroll_to_anchor(self, name: str) -> bool:
        """Scroll so that the target ``name`` (a contents link ``hN`` or a figure
        ``fig-x``) is at the top; False when the text has no such target."""
        block = self._target_block(name)
        if block is None:
            return False
        self._scroll_to_block(block)
        return True

    def show_contents(self) -> None:
        """Back to the top: the table of contents."""
        cursor = self.browser.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.browser.setTextCursor(cursor)
        self.browser.verticalScrollBar().setValue(0)

    def find_next(self) -> bool:
        """Select the next place of the search text (from the top again at the end)."""
        text = self.inp_find.text().strip()
        if not text:
            return False
        found = self.browser.find(text)
        if not found:
            cursor = self.browser.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            self.browser.setTextCursor(cursor)
            found = self.browser.find(text)
        self.lbl_status.setText("" if found else self.tr("Not found: %1").replace("%1", text))
        return found

    def _follow(self, url: QUrl) -> None:
        """A link of the manual: a chapter or section of the contents, a figure, or a web
        page in the browser."""
        fragment = url.fragment()
        if not url.scheme() and fragment:
            self.scroll_to_anchor(fragment)
        elif url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)

    # --- language ----------------------------------------------------------------------
    def _retranslate(self) -> None:
        self.setWindowTitle(self.tr("OptiGeoS - User manual"))
        self.btn_contents.setText(self.tr("Contents"))
        self.btn_contents.setToolTip(self.tr("Back to the table of contents"))
        self.inp_find.setPlaceholderText(self.tr("Find in the manual"))
        self.btn_find.setText(self.tr("Find"))

    def changeEvent(self, event):
        """Follow a change of language: the texts of the window and the manual file."""
        if event.type() == QEvent.Type.LanguageChange:
            self._retranslate()
            if self._fixed_language is None and manual_language() != self.language:
                self.load()
        super().changeEvent(event)


def show_manual(parent: Optional[QWidget] = None) -> ManualDialog:
    """Show the manual window of ``parent``'s main window (one per main window: an open one
    is raised, in the current interface language)."""
    host = parent.window() if parent is not None else None
    dialog = getattr(host, "_manual_dialog", None) if host is not None else None
    if dialog is None:
        dialog = ManualDialog(host)
        if host is not None:
            host._manual_dialog = dialog  # pylint: disable=protected-access
    elif dialog.language != manual_language():
        dialog.load()
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog


__all__ = [
    "ManualDialog",
    "color_links",
    "fit_figures",
    "manual_file",
    "manual_html",
    "manual_language",
    "show_manual",
]
