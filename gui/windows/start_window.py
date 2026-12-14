# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Start screen: open a saved project, or create a new one."""

import json
import os
from datetime import datetime
from math import ceil

from PySide6.QtCore import QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QFileDialog,
)

from gui.core import paths
from gui.core import project as project_mod
from gui.core.layout import is_stacked, layout_mode
from gui.style import apply_style, fit_px, scale_px
from gui.widgets.controls import make_vscroll
from gui.widgets.icons import icon_pixmap
from gui.widgets.layout_button import LayoutButton
from gui.widgets.window_chrome import install_start_chrome
from gui.widgets.window_chrome import retranslate_chrome
from gui.dialogs.library_dialog import LibraryDialog
from gui.dialogs.new_project_dialog import NewProjectDialog
from gui.dialogs.settings_dialog import SettingsDialog

# number, project name, client, location, last modified, actions
_COLUMN_COUNT = 6
_ACTIONS_COLUMN = 5
_ROW_H = 46
# Rows per table page: at least _MIN_ROWS, more when the window is tall enough.
_MIN_ROWS = 5
_MAX_ROWS = 12
# A short window (its page area lower than _SHORT_H at 100 % text, fit_px): the hero is as
# low as its content allows (margins _SHORT_HERO_MARGIN) and a table page has at least
# _MIN_ROWS_SHORT rows, so the start page fits 1280 x 730 without scrolling (batch T3).
_SHORT_H = 760
_SHORT_HERO_MARGIN = 20
_MIN_ROWS_SHORT = 3
# A narrow window (narrower than _NARROW_W): a light veil over the hero photo keeps the
# welcome text readable where the text runs over the photo.
_NARROW_W = 700
_VEIL = QColor(247, 250, 244, 205)  # the hero's own background #F7FAF4, mostly opaque
# the text of a recent project that cannot be read (greyed, its reason as the tool tip)
_UNREADABLE = "#94A3B8"

# On wide screens the page content is a centred column; the photo stays full width.
_CONTENT_MAX_W = 1440
_SIDE_MARGIN = 32
# The two action cards side by side are at most this wide (at 100 % text, fit_px): room
# for each hint on one line, also in German; a narrower window wraps the hints.
_CARDS_MAX_W = 760
# The hero grows with the width (_HERO_W_RATIO) as long as the table still fits below it.
_HERO_MIN_H = 340
_HERO_MIN_H_STACKED = 420
_HERO_W_RATIO = 0.27
# Part of the hero photo that should stay in view, as fractions of its height:
# from the roof of the house down to the bottom of the borehole heat exchangers.
_FOCUS_TOP = 0.19
_FOCUS_BOTTOM = 0.91


def _row(name, client, location, modified, path):
    return {
        "name": name,
        "client": client,
        "location": location,
        "modified": modified,
        "path": path,
    }


def _format_modified(value):
    """The file's modification time (a datetime) as shown in the table."""
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    return str(value)


def _fmt_latlon(lat, lon):
    try:
        return f"{float(lat):.4f}, {float(lon):.4f}"
    except (TypeError, ValueError):
        return "—"


def _unreadable_reason(path, exc):
    """The plain reason why the recent project ``path`` cannot be read (the text of
    ``project.ProjectFileError``)."""
    if isinstance(exc, PermissionError):
        kind = "no_access"
    elif isinstance(exc, FileNotFoundError):
        kind = "not_found"
    elif isinstance(exc, (TypeError, AttributeError, KeyError)):
        kind = "not_project"
    else:  # not UTF-8, not JSON, another read error
        kind = "unreadable"
    return project_mod.ProjectFileError(kind, path, str(exc)).message()


def _recent_rows():
    """The rows of the table: the recent project files that still exist, newest first
    (``project.recent_projects``).  The details are read as a project file is (UTF-8 with
    or without a byte order mark); a file that cannot be read stays in the list, greyed,
    with the reason as its tool tip (batch P1, ROB-20: it disappeared without a word)."""
    rows = []
    for path in project_mod.recent_projects():
        try:
            modified = datetime.fromtimestamp(os.path.getmtime(path))
        except OSError:
            modified = "—"
        try:
            with open(path, encoding="utf-8-sig") as handle:
                data = json.load(handle)
            if not isinstance(data, dict) or not ("meta" in data or "arrays" in data):
                raise TypeError("not an OptiGeoS project")
            meta = data.get("meta") or {}
            if not isinstance(meta, dict):
                raise TypeError("the project details are not readable")
            rows.append(
                _row(
                    str(meta.get("name") or os.path.basename(path)),
                    str(meta.get("customer") or "—"),
                    _fmt_latlon(meta.get("lat"), meta.get("lon")),
                    modified,
                    path,
                )
            )
        # ValueError: not JSON (UnicodeDecodeError: not UTF-8 text)
        except (OSError, ValueError, TypeError, AttributeError, RecursionError) as exc:
            row = _row(os.path.basename(path), "—", "—", modified, path)
            row["error"] = _unreadable_reason(path, exc)
            rows.append(row)
    return rows


def _badge_pixmap(glyph: str, filled: bool) -> QPixmap:
    """Green-disc plus / outlined folder, drawn as pixels so QSS cannot hide them."""
    box, scale = 36, 4
    pixmap = QPixmap(box * scale, box * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    if filled:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#3E6313"))
        painter.drawEllipse(1, 1, 34, 34)
        mark = icon_pixmap(glyph, "#FFFFFF", 16, scale=1)
    else:
        painter.setPen(QPen(QColor("#C5CDD6"), 1.6))
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(1, 1, 34, 34)
        mark = icon_pixmap(glyph, "#3E6313", 16, scale=1)
    painter.drawPixmap(10, 10, mark)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


class _CardHint(QLabel):
    """The wrapping hint of an action card; it asks for the width of its text on one line.

    A word-wrapped QLabel asks for a narrower width with the text on two lines; this one
    wraps only when the card has no room for the line.
    """

    def __init__(self, text=""):
        super().__init__(text)
        self.setWordWrap(True)

    def sizeHint(self):
        margins = self.contentsMargins()
        width = (
            ceil(QFontMetricsF(self.font()).horizontalAdvance(self.text()))
            + margins.left()
            + margins.right()
            + 2 * self.margin()
            + 2  # rounding: the line must not wrap at exactly its own width
        )
        width = max(width, self.minimumSizeHint().width())
        return QSize(width, self.heightForWidth(width))


class _RowButton(QPushButton):
    """The Open / Show button of a recent-projects row.  The table puts a cell widget inside
    the item padding (8 px each side, ``QTableWidget#recentTable::item``), but sizes the
    column to the widget's own hint: the hint holds the padding, so the button keeps the
    width of its text (batch P3, S001: "Anzeigen" was cut at both ends)."""

    _CELL_PADDING = 16

    def sizeHint(self):  # pylint: disable=invalid-name  # Qt override
        hint = super().sizeHint()
        return QSize(hint.width() + self._CELL_PADDING, hint.height())


class _ActionCard(LayoutButton):
    """A start-page button holding a badge, a title, a hint and a chevron in a layout.

    A QPushButton asks for the size of its own text (none here), which cut the hint; the
    card asks for the size of its layout instead (:class:`LayoutButton`, its minimum).
    The hint stays on one line when there is room and wraps, the card growing taller, when
    there is not. The cards in ``peers`` ask for the same width, so cards side by side are
    equally wide.
    """

    def __init__(self):
        super().__init__(min_width=0)
        self.peers = (self,)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def sizeHint(self):
        width = max(card.layout().totalSizeHint().width() for card in self.peers)
        width = max(width, self.minimumWidth())
        return QSize(width, self.heightForWidth(width))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return max(self.minimumHeight(), self.layout().totalHeightForWidth(width))


class _HeroBanner(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("heroBanner")
        # until the page lays it out (StartWindow._relayout); a text size change builds the
        # whole start page again (AppShell.text_size_changed)
        self.setFixedHeight(fit_px(_HERO_MIN_H))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._pix = QPixmap(paths.resource_image("borehole.png"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(48, 36, 48, 36)
        layout.setSpacing(6)

        title = QLabel()
        title.setObjectName("heroLogo")
        title.setTextFormat(Qt.TextFormat.RichText)
        tag = QLabel()
        tag.setObjectName("heroTag")
        sub = QLabel()
        sub.setObjectName("heroSub")
        self.welcome = title
        self.tag = tag
        self.sub = sub

        for widget in (title, tag, sub):
            widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            layout.addWidget(widget)
        layout.addStretch()

        self.cards_host = QWidget()
        self.cards_host.setObjectName("cardsHost")
        self.cards_host.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.cards_host.setMaximumWidth(fit_px(_CARDS_MAX_W))
        self.cards_grid = QGridLayout(self.cards_host)
        self.cards_grid.setContentsMargins(0, 8, 0, 0)
        self.cards_grid.setHorizontalSpacing(16)
        self.cards_grid.setVerticalSpacing(12)
        layout.addWidget(self.cards_host, 0, Qt.AlignmentFlag.AlignLeft)

    def paintEvent(self, _event):
        """Draw the banner photo so it covers the banner, anchored right (house and BHEs).

        Vertically the house-to-BHE part is centred; when the banner is too flat for all
        of it, its top (the house) stays in view. The photo is drawn from the full-size
        source, so it stays sharp on high-DPI screens.  On a narrow window the welcome
        text runs over the photo: a light veil keeps it readable.
        """
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor("#F7FAF4"))
        if not self._pix.isNull():
            width, height = self.width(), self.height()
            scale = max(width / self._pix.width(), height / self._pix.height())
            image_w, image_h = self._pix.width() * scale, self._pix.height() * scale
            top = max(
                height / 2 - image_h * (_FOCUS_TOP + _FOCUS_BOTTOM) / 2,
                -image_h * _FOCUS_TOP,
            )
            top = min(0.0, max(height - image_h, top))
            painter.drawPixmap(
                QRectF(width - image_w, top, image_w, image_h),
                self._pix,
                QRectF(self._pix.rect()),
            )
            if width < _NARROW_W:
                painter.fillRect(self.rect(), _VEIL)
        painter.end()


class StartWindow(QMainWindow):
    """List saved projects and open the project window."""

    def __init__(self):
        super().__init__()
        self.setObjectName("startWindow")
        self.setWindowTitle(self.tr("OptiGeoS - Start"))
        apply_style(self, "start_window.qss")

        self._rows = _recent_rows()
        self._filtered = list(self._rows)
        self._page = 0
        self._page_size = _MIN_ROWS
        # first row of the page the user chose (pager, search); a new page size only
        # derives the page from it, so resizing never drifts to another page
        self._anchor = 0
        self._compact = None
        self._table_compact = None

        page = QWidget()
        page.setObjectName("startPage")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)

        self.hero = _HeroBanner()
        self.cards_host = self.hero.cards_host
        self.cards_grid = self.hero.cards_grid
        self.card_new = self._action_card(
            "plus",
            self.tr("New project"),
            self.tr("Create a new project"),
            lambda: self._new_project(False),
            filled=True,
        )
        self.card_open = self._action_card(
            "folder",
            self.tr("Open project"),
            self.tr("Open an existing project file"),
            self._open_from_file,
        )
        self.card_new.peers = self.card_open.peers = (self.card_new, self.card_open)
        page_layout.addWidget(self.hero)

        body = QWidget()
        body.setObjectName("startBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(_SIDE_MARGIN, 20, _SIDE_MARGIN, 12)
        body_layout.setSpacing(12)
        page_layout.addWidget(body, 1)
        self._body_layout = body_layout

        recent_bar = QWidget()
        recent_bar.setObjectName("recentBar")
        recent_bar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._recent_bar = recent_bar
        recent_row = QHBoxLayout(recent_bar)
        recent_row.setContentsMargins(0, 0, 0, 0)
        recent_title = QLabel(self.tr("Recent projects"))
        recent_title.setObjectName("recentHeader")
        self.recent_title = recent_title
        search_host = QWidget()
        search_host.setObjectName("projectSearchHost")
        search_host.setMaximumWidth(280)
        search_row = QHBoxLayout(search_host)
        search_row.setContentsMargins(12, 0, 10, 0)
        search_row.setSpacing(8)
        search_icon = QLabel()
        search_icon.setObjectName("projectSearchIcon")
        search_icon.setFixedSize(16, 16)
        search_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        search_icon.setPixmap(icon_pixmap("search", "#94A3B8", 16))
        self.search = QLineEdit()
        self.search.setObjectName("projectSearch")
        self.search.setPlaceholderText(self.tr("Search projects…"))
        self.search.setClearButtonEnabled(True)
        self.search.setFrame(False)
        self.search.textChanged.connect(self._on_search)
        search_icon.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        search_row.addWidget(search_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        search_row.addWidget(self.search, 1)
        self._search_host = search_host
        self.search.installEventFilter(self)
        recent_row.addWidget(recent_title)
        recent_row.addStretch()
        recent_row.addWidget(search_host)
        body_layout.addWidget(recent_bar)

        self.table = QTableWidget(0, _COLUMN_COUNT)
        self.table.setObjectName("recentTable")
        self.table.setHorizontalHeaderLabels(self._header_labels())
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setStretchLastSection(False)
        self._desktop_columns()
        self.table.verticalHeader().setDefaultSectionSize(_ROW_H)
        self.table.setWordWrap(False)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._header_h = max(32, self.table.horizontalHeader().sizeHint().height())
        self.table.setFixedHeight(self._table_height(self._page_size))
        # shown over the empty table: no recent project yet, or none matches the search
        self.empty_hint = QLabel(self.table.viewport())
        self.empty_hint.setObjectName("recentEmpty")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.empty_hint.hide()
        self.table.viewport().installEventFilter(self)
        body_layout.addWidget(self.table)
        body_layout.addStretch(1)

        scroll = make_vscroll()
        scroll.setWidget(page)
        self._scroll = scroll
        scroll.installEventFilter(self)

        pager = QWidget()
        pager.setObjectName("pagerBar")
        pager_row = QHBoxLayout(pager)
        pager_row.setContentsMargins(_SIDE_MARGIN, 8, _SIDE_MARGIN, 8)
        self._pager_row = pager_row
        self.page_hint = QLabel()
        self.page_hint.setObjectName("pageHint")
        self.pager_box = QWidget()
        self.pager_layout = QHBoxLayout(self.pager_box)
        self.pager_layout.setContentsMargins(0, 0, 0, 0)
        self.pager_layout.setSpacing(6)
        pager_row.addWidget(self.page_hint)
        pager_row.addStretch()
        pager_row.addWidget(self.pager_box)

        central = QWidget()
        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        central_layout.addWidget(scroll, 1)
        central_layout.addWidget(pager)
        self.setCentralWidget(central)

        self._arrange_cards(compact=False)
        self._render_table()

        install_start_chrome(self)
        self._refresh_nav()
        self.retranslateUi()

    def changeEvent(self, event):
        """Refresh translated text when the language changes."""
        if event.type() == QEvent.Type.LanguageChange:
            self.retranslateUi()
        super().changeEvent(event)

    def _header_labels(self):
        return [
            "#",
            self.tr("Project name"),
            self.tr("Client"),
            self.tr("Location"),
            self.tr("Last modified"),
            self.tr("Actions"),
        ]

    def refresh_projects(self):
        """Read the recent projects again (a project saved since shows; a deleted file
        goes), keeping the search."""
        self._rows = _recent_rows()
        self._on_search(self.search.text())

    def retranslateUi(self):
        """Update the welcome text, table headers, and buttons."""
        self.setWindowTitle(self.tr("OptiGeoS - Start"))
        welcome = self.tr("Welcome to")
        small, large = scale_px(22), scale_px(42)  # the chosen text size (gui.style)
        self.hero.welcome.setText(
            f'<span style="color:#202020; font-size:{small}px; font-weight:600;">'
            f"{welcome}</span><br/>"
            f'<span style="color:#202020; font-size:{large}px; font-weight:700;">Opti</span>'
            f'<span style="color:#3E6313; font-size:{large}px; font-weight:700;">GeoS</span>'
        )
        self.hero.tag.setText(self.tr("Design. Simulate. Optimize."))
        self.hero.sub.setText(self.tr("Borehole heat exchanger systems."))
        self.card_new.title_label.setText(self.tr("New project"))
        self.card_new.subtitle_label.setText(self.tr("Create a new project"))
        self.card_open.title_label.setText(self.tr("Open project"))
        self.card_open.subtitle_label.setText(self.tr("Open an existing project file"))
        for card in (self.card_new, self.card_open):
            card.updateGeometry()  # each card asks for the width of the wider one
        self.recent_title.setText(self.tr("Recent projects"))
        self.search.setPlaceholderText(self.tr("Search projects…"))
        self.table.setHorizontalHeaderLabels(self._header_labels())
        retranslate_chrome(self)
        self._render_table()

    def refresh_nav(self):
        """Back to project (in the toolbar) is shown while a project is open.

        This page is a page of the app window (``gui.windows.app_shell.AppShell``),
        which holds the open project."""
        action = getattr(self, "_nav_project", None)
        if action is None:
            return
        action.setVisible(getattr(self.window(), "project_page", None) is not None)

    _refresh_nav = refresh_nav  # the name the window chrome calls

    def _go_project(self):
        """Show the open project's overview again (Back to project)."""
        shell = self.window()
        if getattr(shell, "project_page", None) is None:
            return
        shell.project_page.show_overview()
        shell.show_project()

    def _action_card(self, glyph, title, subtitle, slot, *, filled=False):
        card = _ActionCard()
        card.setObjectName("actionCard")
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.clicked.connect(slot)
        layout = QHBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        badge = QLabel()
        badge.setObjectName("cardIconFilled" if filled else "cardIcon")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(36, 36)
        badge.setPixmap(_badge_pixmap(glyph, filled))

        text = QWidget()
        text.setObjectName("cardText")
        text_col = QVBoxLayout(text)
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        hint = _CardHint(subtitle)
        hint.setObjectName("cardSub")
        text_col.addWidget(heading)
        text_col.addWidget(hint)

        chevron = QLabel()
        chevron.setObjectName("cardChevron")
        chevron.setPixmap(icon_pixmap("chevron-right", "#3E6313", 18))

        for widget in (badge, text, heading, hint, chevron):
            widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            widget.setAutoFillBackground(False)
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(text, 1)
        layout.addWidget(chevron, 0, Qt.AlignmentFlag.AlignVCenter)
        card.title_label = heading
        card.subtitle_label = hint
        return card

    def _arrange_cards(self, compact):
        if self._compact == compact:
            return
        self._compact = compact
        self.cards_grid.removeWidget(self.card_new)
        self.cards_grid.removeWidget(self.card_open)
        if compact:
            self.cards_grid.addWidget(self.card_new, 0, 0)
            self.cards_grid.addWidget(self.card_open, 1, 0)
        else:
            self.cards_grid.addWidget(self.card_new, 0, 0)
            self.cards_grid.addWidget(self.card_open, 0, 1)

    def eventFilter(self, obj, event):
        """Restyle the search box on focus; lay the page out again when its scroll area resizes."""
        if obj is self.search and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self._search_host.setProperty("focused", event.type() == QEvent.Type.FocusIn)
            self._search_host.style().unpolish(self._search_host)
            self._search_host.style().polish(self._search_host)
        elif event.type() == QEvent.Type.Resize and obj is self._scroll:
            self._relayout()
        elif event.type() == QEvent.Type.Resize and obj is self.table.viewport():
            self.empty_hint.setGeometry(obj.rect().adjusted(16, 0, -16, 0))
        return super().eventFilter(obj, event)

    def _table_height(self, rows):
        return self._header_h + rows * _ROW_H + 4

    def _relayout(self):
        """Fit the page to the scroll area's size.

        Narrow: stacked cards, scrolling table. Wide: a centred content column. The hero
        grows with the width as long as a table page of _MIN_ROWS still fits below it;
        height left over below the table becomes extra rows per page.  A short window
        (lower than _SHORT_H, fit_px) gets a compact hero (its content's own height, small
        margins) and pages of at least _MIN_ROWS_SHORT rows instead.
        The scroll area's own size is used (not its viewport's), so the vertical
        scroll bar appearing cannot feed back into the layout.
        """
        width, height = self._scroll.width(), self._scroll.height()
        compact = is_stacked(width, 980)
        short = height < fit_px(_SHORT_H)
        self._arrange_cards(compact=compact)
        self._apply_table_mode(layout_mode(width) != "desktop")

        side = max(_SIDE_MARGIN, (width - _CONTENT_MAX_W) // 2)
        hero_margin = _SHORT_HERO_MARGIN if short else 36
        self._body_layout.setContentsMargins(side, 20, side, 12)
        self.hero.layout().setContentsMargins(side + 16, hero_margin, side + 16, hero_margin)
        self.cards_host.setMaximumWidth(fit_px(_CARDS_MAX_W))
        self._pager_row.setContentsMargins(side, 8, side, 8)

        min_rows = _MIN_ROWS_SHORT if short else _MIN_ROWS
        margins = self._body_layout.contentsMargins()
        body_min = (
            margins.top()
            + margins.bottom()
            + self._recent_bar.sizeHint().height()
            + self._body_layout.spacing()
            + self._table_height(min_rows)
        )
        if short:  # as low as the hero's content allows
            floor = self.hero.layout().totalMinimumSize().height()
        else:  # the text in the hero grows with the chosen text size (fit_px)
            floor = fit_px(_HERO_MIN_H_STACKED if compact else _HERO_MIN_H)
        hero_h = max(floor, min(round(width * _HERO_W_RATIO), height - body_min))
        self.hero.setFixedHeight(hero_h)
        spare_rows = max(0, height - hero_h - body_min) // _ROW_H
        self._set_page_size(min(_MAX_ROWS, min_rows + spare_rows))

    def _set_page_size(self, rows):
        """Show ``rows`` projects per page: the page holding the first row of the page the
        user last chose (``_anchor``), so any sequence of sizes and a return to the old
        size come back to the same page."""
        if rows == self._page_size:
            return
        self._page_size = rows
        self._page = min(self._anchor, max(0, len(self._filtered) - 1)) // rows
        self.table.setFixedHeight(self._table_height(rows))
        self._render_table()

    def _desktop_columns(self):
        """Desktop: name and client share the spare width, the others fit their text."""
        header = self.table.horizontalHeader()
        for column in range(_COLUMN_COUNT):
            mode = QHeaderView.ResizeMode.ResizeToContents
            if column in (1, 2):
                mode = QHeaderView.ResizeMode.Stretch
            header.setSectionResizeMode(column, mode)

    def _apply_table_mode(self, compact):
        """Tablet/mobile: table scrolls on X and Y. Desktop layout stays as-is."""
        header = self.table.horizontalHeader()
        if compact:
            header.setMinimumSectionSize(80)
            for column in range(self.table.columnCount()):
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
            self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            if self.table.rowCount():
                self.table.resizeColumnsToContents()
        elif self._table_compact:
            header.setMinimumSectionSize(0)
            self._desktop_columns()
            self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._table_compact = compact

    def _on_search(self, text):
        query = text.strip().casefold()
        if not query:
            self._filtered = list(self._rows)
        else:
            self._filtered = [
                row
                for row in self._rows
                if query in " ".join((row["name"], row["client"], row["location"])).casefold()
            ]
        self._page = self._anchor = 0
        self._render_table()

    def _page_count(self):
        return max(1, (len(self._filtered) + self._page_size - 1) // self._page_size)

    def _go_page(self, page):
        self._page = max(0, min(page, self._page_count() - 1))
        self._anchor = self._page * self._page_size
        self._render_table()

    def _render_table(self):
        total = len(self._filtered)
        pages = self._page_count()
        self._page = min(self._page, pages - 1)
        start = self._page * self._page_size
        visible = self._filtered[start : start + self._page_size]

        self.table.setRowCount(len(visible))
        for index, row in enumerate(visible):
            values = (
                str(start + index + 1),
                row["name"],
                row["client"],
                row["location"],
                _format_modified(row["modified"]),
            )
            error = row.get("error")
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if column == 1:
                    item.setToolTip(row["path"])
                if error:  # a file that cannot be read: greyed, the reason as its tip
                    item.setForeground(QColor(_UNREADABLE))
                    font = item.font()
                    font.setItalic(True)
                    item.setFont(font)
                    item.setToolTip(f"{row['path']}\n{error}" if column == 1 else error)
                self.table.setItem(index, column, item)
            self.table.setCellWidget(index, _ACTIONS_COLUMN, self._open_button(row))

        self._sync_empty_hint(total)
        if total == 0:
            self.page_hint.clear()  # the table says why it is empty
        else:
            last = start + len(visible)
            self.page_hint.setText(
                self.tr("Showing %1 to %2 of %3 projects")
                .replace("%1", str(start + 1))
                .replace("%2", str(last))
                .replace("%3", str(total))
            )
        self._render_pager(pages)
        if self._table_compact:
            self.table.resizeColumnsToContents()

    def _sync_empty_hint(self, total):
        """The text over the empty table: no recent project yet, or none matches."""
        if total:
            self.empty_hint.hide()
            return
        if self._rows:
            text = self.tr("No project matches the search.")
        else:
            text = self.tr("No recent projects yet. Create a new project or open a project file.")
        self.empty_hint.setText(text)
        self.empty_hint.setGeometry(self.table.viewport().rect().adjusted(16, 0, -16, 0))
        self.empty_hint.show()
        self.empty_hint.raise_()

    def _open_project_path(self):
        """The file of the project open in the app window (None: none, or not saved)."""
        page = getattr(self.window(), "project_page", None)
        return getattr(page, "project_path", None) if page is not None else None

    def _is_open_row(self, row):
        """``row`` is the project open in the app window (its button shows it)."""
        open_path = self._open_project_path()
        path = row.get("path")
        if not open_path or not path:
            return False
        return (os.path.normcase(os.path.abspath(open_path))
                == os.path.normcase(os.path.abspath(path)))

    def _open_button(self, row):
        shown = self._is_open_row(row)
        button = _RowButton(self.tr("Show") if shown else self.tr("Open"))
        button.setObjectName("openRowButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if shown:
            button.setToolTip(self.tr("This project is open: show it"))
        elif row.get("error"):
            button.setToolTip(row["error"])
        button.clicked.connect(lambda: self._open_row(row))
        return button

    def _render_pager(self, pages):
        while self.pager_layout.count():
            item = self.pager_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        prev_btn = QPushButton("‹")
        prev_btn.setObjectName("pageButton")
        prev_btn.setEnabled(self._page > 0)
        prev_btn.clicked.connect(lambda: self._go_page(self._page - 1))
        self.pager_layout.addWidget(prev_btn)

        for number in range(pages):
            button = QPushButton(str(number + 1))
            button.setObjectName("pageButtonActive" if number == self._page else "pageButton")
            button.setProperty("active", number == self._page)
            button.clicked.connect(lambda checked=False, n=number: self._go_page(n))
            self.pager_layout.addWidget(button)

        next_btn = QPushButton("›")
        next_btn.setObjectName("pageButton")
        next_btn.setEnabled(self._page < pages - 1)
        next_btn.clicked.connect(lambda: self._go_page(self._page + 1))
        self.pager_layout.addWidget(next_btn)

    def _open_row(self, row):
        path = row.get("path")
        if not path:
            return
        self._open_path(path)

    def _open_path(self, path):
        """Open the project file ``path`` in the app window (``AppShell.open_path``: the
        open project's questions first, then the file is read, batch P1).  Without the app
        window (a script): read it, then show it."""
        opener = getattr(self.window(), "open_path", None)
        if callable(opener):
            return opener(path)
        try:
            project = project_mod.load_project(path)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # a plain message
            # pylint: disable-next=import-outside-toplevel,cyclic-import  # app_shell imports us
            from gui.windows.app_shell import show_open_error

            show_open_error(self, exc, path)
            return False
        self._launch(project, path)
        return True

    def _launch(self, project, path=None):
        """Show ``project`` in the app window instead of the project open so far."""
        self.window().open_project(project, path)

    def _new_project(self, template=False):

        title = self.tr("New project (template)") if template else self.tr("New project")
        dlg = NewProjectDialog(self, title=title)
        try:
            meta = dict(dlg.meta) if dlg.exec() and dlg.meta else None
        finally:
            # the start page lasts the whole session: delete the closed form now
            dlg.deleteLater()
        if meta:
            self._launch(project_mod.new_project(meta))

    def _open_from_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Open project"),
            # the open project's folder, else the newest recent project's, else Documents
            project_mod.default_project_folder(self._open_project_path()),
            self.tr("OptiGeoS project (*%1);;All files (*)").replace("%1", project_mod.PROJECT_EXT),
        )
        if not path:
            return
        self._open_path(path)

    def open_settings(self):
        """Open the settings dialog."""
        SettingsDialog(self).exec()

    def open_library(self):
        """Open the shared library of materials, grouts, fluids and pipe types."""
        LibraryDialog(self).exec()
