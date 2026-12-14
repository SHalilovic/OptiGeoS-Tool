# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bericht (report) — live preview and export of a real project report.

The preview and every export are rendered from the *same* HTML document
(:func:`gui.core.report_document.build_html`), so what is shown is exactly what is
written.

Batch T2: the user chooses the document ("Report" = Bericht, "Short report" =
Kurzbericht; one data basis), the recommended variant (the current results or a
scenario's stored run, :class:`gui.dialogs.scenarios_dialog.VersionRunCombo`; the other
runs are the variant comparison), the report details (:mod:`gui.dialogs.report_details_dialog`)
and the chapters of the document (a tree of the project partner's outline, :mod:`gui.core.report_outline`;
required parts are locked).  Each choice is stored with the project
(:func:`gui.core.project.report_settings`).

Batch T3:

- **The preview is the printed PDF.**  The HTML is printed in the background
  (:class:`gui.core.report_print.PdfPrinter`, A4 with the report's margins and the running
  footer "Seite n von N") and shown in a ``QPdfView`` page for page; a chip on the stage
  says when a new preview is on its way.  Saving a PDF writes the preview's bytes when they
  belong to the document shown, so the saved file is the preview.  Without QtPdf the
  earlier HTML sheet is shown (:meth:`ReportDialog._preview_html`).
- **Report language** (German / English, ``project["report"]["language"]``; none stored:
  the language of the program, :func:`gui.core.report_lang.effective`).  It sets the
  document's language and the file name ``<project>_<Bericht|Report…>_<date>``; the window
  itself stays in the language of the program.
- **BHE systems in the report** (a run of two or more BHE systems): the ticked systems are
  reported in full, the others named as neighbouring systems
  (``project["report"]["systems"]``, None for the default: every optimized system, in a
  joint simulation every system, :func:`gui.core.report_facts.resolve_systems`).
- Every message is a Qt text (context "ReportDialog"); DOCX is rendered from the same HTML
  (:func:`gui.core.report_docx.write_docx`).
"""

from __future__ import annotations

import datetime as _dt
import functools
import os

import shiboken6
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QMessageBox,
    QFileDialog,
    QApplication,
    QWidget,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QTreeWidget,
    QTreeWidgetItem,
)
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QCoreApplication,
    QEvent,
    QIODevice,
    QPointF,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QBrush, QColor, QIcon
from PySide6.QtWebEngineWidgets import QWebEngineView

from gui.core import paths, report_builder, report_details, report_document, report_outline
from gui.core import i18n, report_facts, report_lang, report_print, run_cache, settings
from gui.core import system_colors, system_names
from gui.core import project as project_mod
from gui.core.i18n import bind
from gui.dialogs.report_details_dialog import ReportDetailsDialog
from gui.dialogs.results_dialog import system_chip_pixmap
from gui.dialogs.scenarios_dialog import VersionRunCombo, stored_run_versions
from gui.core.layout import BP_STACK, QT_MAX, available_width, clear_grid, is_stacked
from gui.style import C, apply_style, fit_height, fit_px, fit_width, set_scaled_style
from gui.widgets.status_button import style_button
from gui.widgets.controls import make_vscroll
from gui.widgets.responsive_columns import elide_combo
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.widgets import run_source_ui
from gui.core import ui_utils

try:  # the PDF preview; without QtPdf the HTML sheet of earlier versions is shown
    from PySide6.QtPdf import QPdfDocument
    from PySide6.QtPdfWidgets import QPdfView
except ImportError:  # pragma: no cover - QtPdf ships with PySide6 6.4 and later
    QPdfDocument = QPdfView = None

_LEFT_W = 300
_RIGHT_W = 260
_BTN_GEN_H = 34
#: the preview's zoom: the steps of − / + and their limits
_ZOOM_STEP = 0.1
_ZOOM_MIN = 0.5
_ZOOM_MAX = 2.0

_KEY_ROLE = Qt.ItemDataRole.UserRole

#: the report's PDF printer, also for other documents in the report's style (blocking;
#: :func:`gui.core.report_print.write_pdf`)
write_pdf = report_print.write_pdf


def _run_states(run, index):
    """Plant ``index``'s states as the run read them: its inputs with the shared
    subsurface (as the project window gives them to a run); None when not known."""
    states = run_cache.plant_states(run, index)
    if not isinstance(states, dict):
        return None
    states = dict(states)
    shared = project_mod.shared_subsurface((run or {}).get("inputs"))
    if shared:
        states["subsurface"] = project_mod.plant_subsurface(shared, states.get("subsurface"))
    return states


def _plant_entry(run, index):
    """The entry of system ``index`` in a joint run's ``plants`` (None when not there)."""
    plants = (run or {}).get("plants") or {}
    entry = plants.get(index)
    if entry is None:
        entry = plants.get(str(index))
    return entry if isinstance(entry, dict) else None


def _has_results(run) -> bool:
    run = run or {}
    return run.get("sim") is not None or run.get("opt") is not None


def _ui_language() -> str:
    """The language of the program ("de" / "en")."""
    return i18n.normalize(settings.get("language"))


def _systems_style() -> str:
    """The style of the BHE system check boxes (report.qss has no check box): the boxes of
    the chapter tree, greyed when the box is locked (the only system ticked)."""
    check = paths.resource_image("check.png").replace("\\", "/")
    return f"""
QCheckBox#systemCheck {{
    background: transparent; color: {C['ink']}; font-size: 13px; font-weight: 600;
    spacing: 6px;
}}
QCheckBox#systemCheck:disabled {{ color: {C['ink-2']}; }}
QCheckBox#systemCheck::indicator {{
    width: 15px; height: 15px; border: 1px solid {C['line-hover']}; border-radius: 4px;
    background: {C['surface']};
}}
QCheckBox#systemCheck::indicator:checked {{
    border: 1px solid {C['brand']}; image: url("{check}");
}}
QCheckBox#systemCheck::indicator:disabled {{
    background: {C['mute-fill']}; border: 1px solid {C['line']};
}}
"""


#: the preview's tool bar on the dark stage
_TOOLBAR_STYLE = """
QFrame#previewBar { background: #2F3338; border: none; border-bottom: 1px solid #24282C; }
QPushButton { background: #3E444C; color: #F4F5F5; border: 1px solid #555C64;
  border-radius: 4px; padding: 2px 10px; min-width: 28px; min-height: 24px; }
QPushButton:hover { background: #4A515A; }
QLabel { color: #E8EAED; background: transparent; border: none; }
"""


def _scroll_card(col):
    """A side card (``sideCard``) whose content (layout ``col``) scrolls on its own: at a low
    window the card keeps the page's height and the preview stays whole."""
    body = QWidget()
    body.setObjectName("sideCardBody")
    body.setLayout(col)
    scroll = make_vscroll()
    scroll.setObjectName("sideCardScroll")
    scroll.setStyleSheet(
        "QScrollArea#sideCardScroll, QWidget#sideCardBody { background: transparent; border: none; }"
    )
    scroll.viewport().setAutoFillBackground(False)
    scroll.setWidget(body)
    holder = QWidget()
    holder.setObjectName("sideCard")
    outer = QVBoxLayout(holder)
    outer.setContentsMargins(1, 1, 1, 1)
    outer.setSpacing(0)
    outer.addWidget(scroll)
    return holder


class _ChapterDelegate(QStyledItemDelegate):
    """The chapter tree's items: a locked part (required: ticked, not checkable) is drawn
    as disabled, so its box is greyed (report.qss, ``#chapterTree::indicator:disabled``).
    The item itself stays enabled: its tooltip shows and its children stay usable."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if not index.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            option.state &= ~QStyle.StateFlag.State_Enabled


class ReportDialog(QDialog):
    """The report page of the project window: the choices on the left (document, report
    language, recommended variant, BHE systems, report details, chapters), the preview
    (the printed PDF) in the middle and the export on the right."""

    def __init__(self, parent=None):
        super().__init__(parent)
        bind(self, self, "OptiGeoS - Report", how="window")
        self.setObjectName("reportDialog")
        apply_style(self, "report.qss")

        self._parent_window = parent
        self._html = ""
        self._exporting = False  # a report is being written (generate_report)
        self._pending_done = None  # Back / Esc / close asked for during the export
        self._preview_zoom = 1.0  # the HTML preview's zoom (no PDF preview)
        self._responsive_mode = None
        self._layout_ready = False
        # the run reported: None for the project window's current results, else the run a
        # scenario keeps (VersionRunCombo; its inputs are not loaded)
        self._version_run = None
        self._preview_file = None  # temporary file of a large HTML preview (show_html)
        # the PDF preview: the printer, the number of the newest document asked for, the
        # PDF shown (html, bytes) and its document
        self._printer = None
        self._token = 0
        self._pdf = None
        self._pdf_document = None
        self._pdf_buffer = None
        self._goto_page = None  # the page to show again once the new PDF's pages are known
        self._loaded_token = -1  # the HTML preview: the document loaded
        self._state = (None, "")  # the chip on the stage: (kind, detail)
        self._build_error = ""  # why the last build failed ("" when it did not)
        # the choices of a window without a project (nothing to store them in)
        self._language = None
        self._systems = None
        self._system_checks = {}  # system number -> its QCheckBox
        self._systems_key = None  # the systems of the run the boxes show
        self._loading = True  # the stored choices are being shown: nothing is stored
        stored = project_mod.report_settings(self._project())
        self._document = stored["document"]
        self._parts = dict(stored["parts"])
        # a part ticked or a document chosen: the preview follows after a short pause
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(350)
        self._refresh_timer.timeout.connect(self.refresh_preview)

        main = QVBoxLayout(self)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(8)

        self.setup_header(main)

        self.content_scroll = make_vscroll()
        self.content_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self.content_container = QWidget()
        self.content_container.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.content_grid = QGridLayout(self.content_container)
        self.content_grid.setContentsMargins(0, 0, 0, 0)
        self.content_grid.setHorizontalSpacing(16)
        self.content_grid.setVerticalSpacing(14)

        self._setup_left()
        self._setup_preview()
        self._setup_export()

        self.content_scroll.setWidget(self.content_container)
        main.addWidget(self.content_scroll, 1)

        self._setup_footer(main)

        self.resize(1240, 800)

        ui_utils.setup_dialog(self, scrollable=False, min_w=480, min_h=560)

        self._choose_stored_variant(stored["recommended"])
        self._fill_systems()
        self._loading = False
        self._update_responsive_layout()
        self.refresh_preview()

    # ------------------------------------------------------------------ UI
    def setup_header(self, parent_layout):
        """Build the page header."""
        self.btn_back = add_back_row(parent_layout, self.reject)
        _, title_lbl, _, self.btn_details = add_title_details_row(
            parent_layout,
            "",
            on_details=self.open_project_details,
            heading_name="pageHeading",
            translucent=True,
            wrap=True,
        )
        bind(self, title_lbl, "Report preview")

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def _project(self):
        project = getattr(self._parent_window, "project", None)
        return project if isinstance(project, dict) else None

    @staticmethod
    def _title_row(col, title, tip):
        """A card title with its (i) after it (C26: the explanation is an InfoTip)."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(title)
        row.addWidget(tip, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        col.addLayout(row)

    @staticmethod
    def _segment(left, right):
        """Two segment buttons (``left`` / ``right``) in a row, in an exclusive group."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        group = QButtonGroup(left)
        group.setExclusive(True)
        for button, name in ((left, "segmentLeft"), (right, "segmentRight")):
            button.setObjectName(name)
            button.setCheckable(True)
            button.setMinimumHeight(fit_px(32))
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            group.addButton(button)
            row.addWidget(button, 1)
        return row, group

    def _setup_document(self, col):
        """The document: two segment buttons, "Report" (Bericht) and "Short report"."""
        title = QLabel()
        bind(self, title, "Document")
        title.setObjectName("cardTitle")
        self.tip_document = InfoTip(lambda: QCoreApplication.translate("ReportDialog", "Report: the full technical proof (how the result was reached). Short report: the result, the decisive inputs, the method, the proof and the validity conditions on 3–5 pages. Both use the same data."))
        self._title_row(col, title, self.tip_document)
        self.btn_bericht = QPushButton()
        bind(self, self.btn_bericht, "Report")
        self.btn_kurz = QPushButton()
        bind(self, self.btn_kurz, "Short report")
        row, self.grp_document = self._segment(self.btn_bericht, self.btn_kurz)
        self.btn_bericht.setProperty("document", report_outline.BERICHT)
        self.btn_kurz.setProperty("document", report_outline.KURZBERICHT)
        (self.btn_kurz if self._document == report_outline.KURZBERICHT else self.btn_bericht
         ).setChecked(True)
        self.grp_document.buttonToggled.connect(self._on_document_toggled)
        col.addLayout(row)
        col.addSpacing(6)

    def _setup_language(self, col):
        """The report language: "Deutsch" | "English" (the names stay as they are in every
        language of the program); the checked one is the language the report is written in."""
        title = QLabel()
        bind(self, title, "Report language")
        title.setObjectName("cardTitle")
        self.tip_language = InfoTip(lambda: QCoreApplication.translate("ReportDialog", "The language of the document: texts, tables, charts and numbers (decimal comma in German, decimal point in English). The texts of the report details appear as entered. The language of the program does not change."))
        self._title_row(col, title, self.tip_language)
        self.btn_lang_de = QPushButton(report_lang.LABELS["de"])
        self.btn_lang_en = QPushButton(report_lang.LABELS["en"])
        row, self.grp_language = self._segment(self.btn_lang_de, self.btn_lang_en)
        self.btn_lang_de.setProperty("language", "de")
        self.btn_lang_en.setProperty("language", "en")
        self._sync_language()
        # a click (also on the language already checked) stores the choice
        self.grp_language.buttonClicked.connect(self._on_language_clicked)
        col.addLayout(row)
        col.addSpacing(6)

    def _setup_versions(self, col):
        """The recommended variant: the current results or a scenario's stored run."""
        title = QLabel()
        bind(self, title, "Recommended variant")
        title.setObjectName("cardTitle")
        self.tip_version = InfoTip(lambda: QCoreApplication.translate("ReportDialog", "The results the report recommends: the current results or the stored results of a scenario. The other scenarios with results appear in the comparison of variants."))
        self._title_row(col, title, self.tip_version)
        pw = self._parent_window
        self.cmb_version = VersionRunCombo(
            lambda: getattr(self._parent_window, "project", None) or {},
            getattr(pw, "_last_result", None),
        )
        self.cmb_version.runChosen.connect(self._on_run_chosen)
        self.cmb_version.readFailed.connect(self._version_read_failed)
        elide_combo(self.cmb_version)
        col.addWidget(self.cmb_version)
        col.addSpacing(6)

    def _setup_systems(self, col):
        """The BHE systems in the report (a run of two or more systems): a box per system
        with its colour; the boxes are made by :meth:`_fill_systems`."""
        card = QWidget()
        card.setObjectName("systemsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(6)
        title = QLabel()
        bind(self, title, "BHE systems in the report")
        title.setObjectName("cardTitle")
        self.tip_systems = InfoTip(lambda: QCoreApplication.translate("ReportDialog", "Ticked BHE systems are reported in full: result, inputs, evaluation and validity conditions. The other BHE systems of the joint calculation are named as neighbouring systems with their key data. By default every optimized BHE system is reported."))
        self._title_row(layout, title, self.tip_systems)
        self.systems_list = QVBoxLayout()
        self.systems_list.setContentsMargins(0, 0, 0, 0)
        self.systems_list.setSpacing(4)
        layout.addLayout(self.systems_list)
        set_scaled_style(card, _systems_style())
        card.setVisible(False)
        self.systems_card = card
        col.addWidget(card)

    def _setup_details(self, col):
        """The report details: a button and the state of what is entered."""
        self.btn_report_details = QPushButton()
        bind(self, self.btn_report_details, "Report details…")
        self.btn_report_details.setIcon(icon("pencil", "#3E6313", 16))
        self.btn_report_details.setIconSize(QSize(16, 16))
        style_button(self.btn_report_details, "outlineButton", height=34)
        self.btn_report_details.clicked.connect(self.open_report_details)
        col.addWidget(self.btn_report_details)
        self.lbl_details = QLabel()
        self.lbl_details.setObjectName("hintLabel")
        self.lbl_details.setWordWrap(True)
        col.addWidget(self.lbl_details)
        col.addSpacing(6)

    def _setup_chapters(self, col):
        """The chapters of the document: a tree with their tables, figures and annexes."""
        title = QLabel()
        bind(self, title, "Chapters")
        title.setObjectName("cardTitle")
        self.tip_chapters = InfoTip(lambda: QCoreApplication.translate("ReportDialog", "Ticked chapters and figures are written and numbered in order. Locked ones are required."))
        self._title_row(col, title, self.tip_chapters)
        self.chapter_tree = QTreeWidget()
        self.chapter_tree.setObjectName("chapterTree")
        self.chapter_tree.setHeaderHidden(True)
        self.chapter_tree.setColumnCount(1)
        self.chapter_tree.setRootIsDecorated(True)
        self.chapter_tree.setIndentation(fit_px(16))
        self.chapter_tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chapter_tree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        self.chapter_tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chapter_tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chapter_tree.setItemDelegate(_ChapterDelegate(self.chapter_tree))
        self.chapter_tree.itemChanged.connect(self._on_part_changed)
        self.chapter_tree.itemExpanded.connect(lambda _item: self._fit_tree_height())
        self.chapter_tree.itemCollapsed.connect(lambda _item: self._fit_tree_height())
        col.addWidget(self.chapter_tree)
        self._fill_tree()

    def _fit_tree_height(self):
        """The chapter tree as tall as its rows: every row shows, the left card scrolls (a
        mouse wheel over the tree scrolls the card)."""
        tree = getattr(self, "chapter_tree", None)
        if tree is None or not shiboken6.isValid(tree):
            return
        rows = tree.viewportSizeHint().height()
        tree.setFixedHeight(max(fit_px(60), rows + 2 * tree.frameWidth() + 2))

    def _setup_left(self):
        """The left card: document, report language, recommended variant, BHE systems,
        report details, chapters and the data basis (in this order)."""
        col = QVBoxLayout()
        col.setContentsMargins(12, 12, 12, 12)
        col.setAlignment(Qt.AlignmentFlag.AlignTop)
        col.setSpacing(8)
        self._setup_document(col)
        self._setup_language(col)
        self._setup_versions(col)
        self._setup_systems(col)
        self._setup_details(col)
        self._setup_chapters(col)

        src_cap = QLabel()
        bind(self, src_cap, "Data basis")
        src_cap.setObjectName("cardTitle")
        col.addWidget(src_cap)
        self.lbl_source = QLabel("–")
        self.lbl_source.setWordWrap(True)
        self.lbl_source.setObjectName("hintLabel")
        col.addWidget(self.lbl_source)

        holder = _scroll_card(col)
        holder.setFixedWidth(_LEFT_W)
        self.left_panel = holder

    def _setup_preview(self):
        """The preview: the printed PDF on a dark stage (the HTML sheet without QtPdf), a
        tool bar above it and the state chip at its top right."""
        host = QWidget()
        col = QVBoxLayout(host)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)
        prev_title = QLabel()
        bind(self, prev_title, "Report preview")
        prev_title.setObjectName("cardTitle")
        if QPdfView is not None:
            self.tip_preview = InfoTip(lambda: QCoreApplication.translate("ReportDialog", "The preview shows the PDF as it is saved: A4 pages with margins, page numbers and page breaks. HTML and DOCX have the same content; Word sets its own page breaks."))
        else:
            self.tip_preview = InfoTip(lambda: QCoreApplication.translate("ReportDialog", "The preview shows the report in its original format. Use the zoom controls for the best view."))
        self._title_row(col, prev_title, self.tip_preview)

        stage = QFrame()
        stage.setObjectName("previewStage")
        stage.setStyleSheet(
            f"QFrame#previewStage {{ background: {report_print.STAGE_COLOR}; "
            "border: 1px solid #2A2E33; border-radius: 4px; }"
        )
        stage_l = QVBoxLayout(stage)
        stage_l.setContentsMargins(0, 0, 0, 0)
        stage_l.setSpacing(0)
        stage_l.addWidget(self._build_preview_toolbar())

        if QPdfView is not None:
            view = QPdfView(None)
            view.setObjectName("reportPdfView")
            view.setPageMode(QPdfView.PageMode.MultiPage)
            view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            view.setPageSpacing(12)
            report_print.stage_palette(view)
            self.lbl_state = QLabel(view)
            self.lbl_state.setObjectName("previewState")
            self.lbl_state.setWordWrap(True)
            self.lbl_state.hide()
            view.installEventFilter(self)
            self._printer = report_print.PdfPrinter(self)
            self._printer.printed.connect(self._on_printed)
            self._printer.failed.connect(self._on_print_failed)
        else:
            view = QWebEngineView()
            view.setStyleSheet(f"background: {report_print.STAGE_COLOR}; border: none;")
            view.loadFinished.connect(self._on_html_loaded)
            self.lbl_state = None
        self.preview = view
        view.setMinimumWidth(0)
        view.setMinimumHeight(360)
        view.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        stage_l.addWidget(view, 1)

        col.addWidget(stage, 1)
        host.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        host.setMinimumHeight(400)
        self.center_panel = host

    def _build_preview_toolbar(self):
        """− / zoom / + / "Fit width", and the number of pages at the right."""
        bar = QFrame()
        bar.setObjectName("previewBar")
        fit_height(bar, 40)
        set_scaled_style(bar, _TOOLBAR_STYLE)
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 4, 10, 4)
        row.setSpacing(6)

        btn_out = QPushButton("−")
        btn_out.clicked.connect(lambda: self._nudge_zoom(-_ZOOM_STEP))
        row.addWidget(btn_out)
        self.lbl_zoom = QLabel("100%")
        fit_width(self.lbl_zoom, 52)
        self.lbl_zoom.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.lbl_zoom)
        btn_in = QPushButton("+")
        btn_in.clicked.connect(lambda: self._nudge_zoom(_ZOOM_STEP))
        row.addWidget(btn_in)
        row.addSpacing(8)
        self.btn_fit = QPushButton()
        bind(self, self.btn_fit, "Fit width")
        self.btn_fit.clicked.connect(self._fit_preview)
        row.addWidget(self.btn_fit)
        row.addStretch()
        self.lbl_pages = QLabel()
        self.lbl_pages.setObjectName("hintLabel")
        row.addWidget(self.lbl_pages)
        self._show_pages()
        return bar

    # ------------------------------------------------------------- preview: zoom, state
    def _pdf_preview(self) -> bool:
        """The preview is the printed PDF (QtPdf is there)."""
        return self._printer is not None

    def _current_zoom(self) -> float:
        """The zoom of the preview (1 = the real size): set with − / +, else the zoom at
        which the page fills the width."""
        if not self._pdf_preview():
            return self._preview_zoom
        view = self.preview
        if view.zoomMode() == QPdfView.ZoomMode.Custom:
            return float(view.zoomFactor())
        document = self._pdf_document
        if document is None or document.pageCount() < 1:
            return 1.0
        page_pt = document.pagePointSize(0).width()
        margins = view.documentMargins()
        width = view.viewport().width() - margins.left() - margins.right()
        scale = view.logicalDpiX() / 72.0
        if page_pt <= 0 or width <= 0 or scale <= 0:
            return 1.0
        return width / (page_pt * scale)

    def _show_zoom(self):
        self.lbl_zoom.setText(f"{round(self._current_zoom() * 100)}%")

    def _nudge_zoom(self, delta):
        """Zoom in or out by ``delta`` (between 50 % and 200 %)."""
        zoom = max(_ZOOM_MIN, min(_ZOOM_MAX, round(self._current_zoom() + delta, 2)))
        if self._pdf_preview():
            self.preview.setZoomMode(QPdfView.ZoomMode.Custom)
            self.preview.setZoomFactor(zoom)
        else:
            self._preview_zoom = zoom
            self.preview.setZoomFactor(zoom)
        self._show_zoom()

    def _fit_preview(self):
        """"Fit width": the page fills the width of the preview (the HTML sheet: 100 %)."""
        if self._pdf_preview():
            self.preview.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        else:
            self._preview_zoom = 1.0
            self.preview.setZoomFactor(1.0)
        self._show_zoom()

    def _show_pages(self):
        """The hint of the tool bar: "A4 preview · n pages" once a PDF is shown."""
        pages = self.preview_pages()
        if pages:
            self.lbl_pages.setText(self.tr("A4 preview · %1 pages").replace("%1", str(pages)))
        else:
            self.lbl_pages.setText(self.tr("A4 preview"))

    def _state_text(self) -> str:
        kind, detail = self._state
        if kind == "preparing":
            return self.tr("Preparing the preview…")
        if kind == "updating":
            return self.tr("Updating the preview…")
        if kind == "failed":
            return self.tr("The preview could not be made:\n%1").replace("%1", detail)
        return ""

    def _set_state(self, kind, detail=""):
        """The chip on the stage: "preparing", "updating", "failed" (with ``detail``) or
        None (hidden)."""
        self._state = (kind, str(detail or ""))
        self._show_state()

    def _show_state(self):
        label = self.lbl_state
        if label is None:
            return
        text = self._state_text()
        label.setText(text)
        label.setVisible(bool(text))
        if text:
            self._place_state()

    def _place_state(self):
        """The chip at the top right of the pages (inside the view, left of its scroll bar)."""
        label = self.lbl_state
        if label is None or label.isHidden():
            return
        area = self.preview.viewport().geometry()
        margin = fit_px(10)
        label.setMaximumWidth(max(fit_px(120), area.width() - 2 * margin))
        label.adjustSize()
        label.move(area.right() + 1 - margin - label.width(), area.top() + margin)
        label.raise_()

    def eventFilter(self, watched, event):
        """The preview resized: the chip stays at its top right, the zoom shown follows."""
        if (
            event.type() == QEvent.Type.Resize
            and getattr(self, "preview", None) is not None
            and watched is self.preview
        ):
            QTimer.singleShot(0, self, self._after_preview_resize)
        return super().eventFilter(watched, event)

    def _after_preview_resize(self):
        self._place_state()
        self._show_zoom()

    def text_size_changed(self):
        """The text size changed (live): the stage, the chip and the zoom shown follow."""
        if self._pdf_preview():
            report_print.stage_palette(self.preview)
        self._show_state()
        self._show_zoom()
        QTimer.singleShot(0, self, self._fit_tree_height)

    # ------------------------------------------------------------- export card, footer
    def _option_section(self, title, last=False):
        frame = QFrame()
        frame.setObjectName("optionSectionLast" if last else "optionSection")
        outer = QVBoxLayout(frame)
        outer.setContentsMargins(0, 0, 0, 8)
        outer.setSpacing(6)
        cap = QLabel()
        bind(self, cap, title)
        cap.setObjectName("cardTitle")
        outer.addWidget(cap)
        body = QVBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(6)
        outer.addLayout(body)
        return frame, body

    def _setup_export(self):
        col = QVBoxLayout()
        col.setContentsMargins(12, 12, 12, 12)
        col.setAlignment(Qt.AlignmentFlag.AlignTop)
        col.setSpacing(10)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 4)
        title_row.setSpacing(8)
        title_ico = QLabel()
        title_ico.setPixmap(icon("sliders", "#0F172A", 18).pixmap(18, 18))
        title_ico.setFixedSize(18, 18)
        title_row.addWidget(title_ico, 0, Qt.AlignmentFlag.AlignVCenter)
        fmt_title = QLabel()
        bind(self, fmt_title, "Report options")
        fmt_title.setObjectName("sectionTitle")
        title_row.addWidget(fmt_title, 1)
        col.addLayout(title_row)

        fmt_sec, fmt_body = self._option_section("Report format")
        self.grp_format = QButtonGroup(self)
        self._formats = [
            ("PDF", "pdf", True),
            ("HTML", "html", True),
            ("DOCX", "docx", report_builder.docx_available()),
        ]
        missing = QCoreApplication.translate("ReportDialog", "python-docx missing")
        for i, (label, _ext, ok) in enumerate(self._formats):
            rad = QRadioButton(label if ok else f"{label}  ({missing})")
            rad.setObjectName("hpRadio")
            rad.setEnabled(ok)
            if i == 0:
                rad.setChecked(True)
            self.grp_format.addButton(rad, i)
            fmt_body.addWidget(rad)
        if not report_builder.docx_available():
            hint = QLabel()
            bind(self, hint, "DOCX needs: pip install python-docx.")
            hint.setObjectName("hintLabel")
            hint.setWordWrap(True)
            fmt_body.addWidget(hint)
        col.addWidget(fmt_sec)

        prev_sec, prev_body = self._option_section("Preview")
        self.btn_refresh = QPushButton()
        bind(self, self.btn_refresh, "Refresh preview")
        self.btn_refresh.setIcon(icon("refresh", "#3E6313", 16))
        self.btn_refresh.setIconSize(QSize(16, 16))
        style_button(self.btn_refresh, "outlineButton", height=36)
        self.btn_refresh.clicked.connect(self.refresh_preview)
        prev_body.addWidget(self.btn_refresh, 0, Qt.AlignmentFlag.AlignLeft)
        col.addWidget(prev_sec)

        act_sec, act_body = self._option_section("Actions", last=True)
        self.btn_generate = QPushButton()
        bind(self, self.btn_generate, "Generate report")
        self.btn_generate.setIcon(icon("document", "#FFFFFF", 16))
        self.btn_generate.setIconSize(QSize(16, 16))
        self.btn_generate.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        style_button(self.btn_generate, "generateButton", height=_BTN_GEN_H)
        self.btn_generate.clicked.connect(self.generate_report)
        act_row = QHBoxLayout()
        act_row.setContentsMargins(10, 0, 10, 0)
        act_row.addWidget(self.btn_generate)
        act_body.addLayout(act_row)
        col.addWidget(act_sec)
        col.addStretch()

        holder = _scroll_card(col)
        holder.setFixedWidth(_RIGHT_W)
        self.right_panel = holder

    def _setup_footer(self, parent_layout):
        """The footer: Close at the right (the preview's hint is its (i))."""
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 10, 0, 0)
        footer.setSpacing(12)
        footer.addStretch(1)
        self.btn_close = QPushButton()
        bind(self, self.btn_close, "Close")
        style_button(self.btn_close, "cancelButton", height=36)
        self.btn_close.setIcon(icon("close", "#0F172A", 16))
        self.btn_close.setIconSize(QSize(16, 16))
        self.btn_close.clicked.connect(self.accept)
        footer.addWidget(self.btn_close, 0, Qt.AlignmentFlag.AlignRight)
        parent_layout.addLayout(footer)

    # ------------------------------------------------------------- responsive
    def _available_width(self):
        return available_width(self, self.content_scroll, margin=40)

    def _apply_panel_policies(self, stacked):
        if stacked:
            for panel in (self.left_panel, self.right_panel):
                panel.setMinimumWidth(0)
                panel.setMaximumWidth(QT_MAX)
                panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        else:
            self.left_panel.setFixedWidth(_LEFT_W)
            self.right_panel.setFixedWidth(_RIGHT_W)
            self.left_panel.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
            self.right_panel.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def _set_wide_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self.left_panel, 0, 0)
        self.content_grid.addWidget(self.center_panel, 0, 1)
        self.content_grid.addWidget(self.right_panel, 0, 2)
        self.content_grid.setColumnStretch(0, 0)
        self.content_grid.setColumnStretch(1, 1)
        self.content_grid.setColumnStretch(2, 0)
        self.content_grid.setRowStretch(0, 1)

    def _set_stacked_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self.left_panel, 0, 0)
        self.content_grid.addWidget(self.center_panel, 1, 0)
        self.content_grid.addWidget(self.right_panel, 2, 0)
        self.content_grid.setColumnStretch(0, 1)
        self.content_grid.setRowStretch(0, 0)
        self.content_grid.setRowStretch(1, 1)
        self.content_grid.setRowStretch(2, 0)

    def _constrain_to_viewport(self):
        vw = self._available_width()
        if vw <= 0:
            return
        self.content_container.setMinimumWidth(0)
        self.content_container.setMaximumWidth(vw)
        spacing = self.content_grid.horizontalSpacing() or 16
        if self._responsive_mode == "stacked":
            preview_w = max(160, vw)
        else:
            preview_w = max(160, vw - _LEFT_W - _RIGHT_W - 2 * spacing)
        self.center_panel.setMinimumWidth(0)
        self.center_panel.setMaximumWidth(preview_w)

    def _update_responsive_layout(self):
        stacked = is_stacked(self._available_width(), BP_STACK)
        mode = "stacked" if stacked else "wide"
        if mode != self._responsive_mode:
            self._responsive_mode = mode
            self._apply_panel_policies(stacked)
            if stacked:
                self._set_stacked_layout()
            else:
                self._set_wide_layout()
            self.left_panel.show()
            self.center_panel.show()
            self.right_panel.show()
        self._constrain_to_viewport()

    def showEvent(self, event):
        """Apply the responsive layout after the window is shown."""
        super().showEvent(event)
        if not getattr(self, "_layout_ready", False):
            self._layout_ready = True
            QTimer.singleShot(0, self._update_responsive_layout)

    def resizeEvent(self, event):
        """Apply the layout that fits the new width."""
        super().resizeEvent(event)
        if getattr(self, "_layout_ready", False):
            self._update_responsive_layout()

    # ------------------------------------------------------------- the choices
    def current_document(self) -> str:
        """The document shown: "bericht" or "kurzbericht"."""
        return self._document

    def set_document(self, document):
        """Show ``document`` ("bericht" / "kurzbericht"), as a click on its button."""
        button = self.btn_kurz if document == report_outline.KURZBERICHT else self.btn_bericht
        button.setChecked(True)

    def _on_document_toggled(self, button, checked):
        if not checked:
            return
        document = button.property("document")
        if document not in report_outline.DOCUMENTS or document == self._document:
            return
        self._document = document
        self._fill_tree()
        self._store_report_settings()
        self._show_details_state()
        self._refresh_timer.start()

    # -- the report language
    def current_language(self) -> str:
        """The language the report is written in: "de" or "en" (the project's choice, else
        the language of the program)."""
        project = self._project()
        if project is None:
            stored = self._language
        else:
            stored = project_mod.report_settings(project)["language"]
        return report_lang.effective(stored, _ui_language())

    def set_language(self, code) -> bool:
        """Write the report in ``code`` ("de" / "en"), as a click on its button: stored with
        the project, the preview and the file name follow.  False for another code."""
        code = report_lang.normalize(code)
        if code is None:
            return False
        self._choose_language(code)
        return True

    def _sync_language(self):
        """Check the button of the language the report is written in."""
        code = self.current_language()
        for button in (self.btn_lang_de, self.btn_lang_en):
            if button.property("language") == code:
                button.setChecked(True)

    def _on_language_clicked(self, button):
        self._choose_language(button.property("language"))

    def _choose_language(self, code):
        code = report_lang.normalize(code)
        if code is None:
            return
        before = self.current_language()
        self._language = code
        project = self._project()
        if project is not None and not self._loading:
            project_mod.set_report_settings(project, language=code)
        self._sync_language()
        if self.current_language() != before:
            self._refresh_timer.start()

    # -- the BHE systems in the report
    def _stored_systems(self):
        project = self._project()
        if project is None:
            return self._systems
        return project_mod.report_settings(project)["systems"]

    def reported_systems(self) -> list:
        """The numbers of the BHE systems the report covers in full: the stored choice that
        are systems of the run reported, else the default (every optimized system; in a
        joint simulation every system); for a run without results the system shown."""
        run = self._shown_run()
        chosen = report_facts.resolve_systems(run, self._stored_systems())
        if chosen:
            return chosen
        index, _states = self._fallback_system(dict(run or {}))
        return [int(index)]

    def set_system(self, index, checked: bool) -> bool:
        """Tick or untick BHE system ``index``, as a click on its box.  False when the run
        has no such box or the box is locked (the only system ticked)."""
        try:
            index = int(index)
        except (TypeError, ValueError):
            return False
        box = self._system_checks.get(index)
        if box is None or not box.isEnabled():
            return False
        if box.isChecked() != bool(checked):
            box.setChecked(bool(checked))
        return True

    def _system_name(self, index) -> str:
        """``index``'s name in the language of the program: its own name in the project
        (batch P1, V-18: :func:`gui.core.system_names.display_name`), else "BHE system n"."""
        own = system_names.stored_name(self._project(), index)
        return own or self.tr("BHE system %1").replace("%1", str(index))

    def _fill_systems(self):
        """A box per BHE system of the run reported, ticked as :meth:`reported_systems`;
        the card shows only for a run of two or more systems.  Rebuilt when the run's
        systems change (another recommended variant, a new run)."""
        run = self._shown_run()
        systems = report_facts.run_systems(run)
        key = tuple(systems)
        if key == self._systems_key:
            return
        self._systems_key = key
        for box in self._system_checks.values():
            self.systems_list.removeWidget(box)
            box.deleteLater()
        self._system_checks = {}
        chosen = set(self.reported_systems())
        project = self._project()
        chip = fit_px(12)
        for index, role in systems:
            box = QCheckBox()
            box.setObjectName("systemCheck")
            box.setProperty("role", role)
            box.setIcon(QIcon(system_chip_pixmap(system_colors.color_of(project, index), chip)))
            box.setIconSize(QSize(chip, chip))
            box.setChecked(index in chosen)
            box.toggled.connect(functools.partial(self._on_system_toggled, index))
            self.systems_list.addWidget(box)
            self._system_checks[index] = box
        self.systems_card.setVisible(len(systems) >= 2)
        self._label_systems()

    def _label_systems(self):
        """The boxes' texts ("BHE system n · optimized"), tooltips and the lock of the only
        box ticked."""
        ticked = [index for index, box in self._system_checks.items() if box.isChecked()]
        for index, box in self._system_checks.items():
            if box.property("role") == "opt":
                text = self.tr("%1 · optimized")
            else:
                text = self.tr("%1 · simulated")
            box.setText(text.replace("%1", self._system_name(index)))
            locked = box.isChecked() and len(ticked) <= 1
            box.setEnabled(not locked)
            if locked:
                box.setToolTip(self.tr("At least one BHE system is reported."))
            elif not box.isChecked():
                box.setToolTip(self.tr("Not ticked: named as a neighbouring system with its key data."))
            else:
                box.setToolTip("")

    def _on_system_toggled(self, index, checked):
        """A system ticked or unticked: stored with the project (None when it is the
        default), the preview follows."""
        if self._loading:
            return
        ticked = sorted(i for i, box in self._system_checks.items() if box.isChecked())
        if not ticked:  # the last ticked system stays (its box is locked)
            box = self._system_checks.get(index)
            if box is not None and not checked:
                box.blockSignals(True)
                box.setChecked(True)
                box.blockSignals(False)
            self._label_systems()
            return
        default = sorted(report_facts.default_systems(self._shown_run()))
        choice = None if ticked == default else ticked
        project = self._project()
        if project is None:
            self._systems = choice
        else:
            project_mod.set_report_settings(project, systems=choice)
        self._label_systems()
        self._refresh_timer.start()

    # -- the chapters
    def _tree_items(self):
        """Every item of the chapter tree (chapters and their children), in outline order."""
        for row in range(self.chapter_tree.topLevelItemCount()):
            chapter = self.chapter_tree.topLevelItem(row)
            yield chapter
            for index in range(chapter.childCount()):
                yield chapter.child(index)

    def _fill_tree(self):
        """The chapter tree of the current document, ticked as stored (or its defaults)."""
        stored = self._parts.get(self._document)
        ticked = set(
            report_outline.default_parts(self._document) if stored is None else stored
        ) | report_outline.required_keys(self._document)
        tree = self.chapter_tree
        tree.blockSignals(True)
        try:
            tree.clear()
            for chapter in report_outline.chapters(self._document):
                parent = self._tree_item(chapter, ticked)
                tree.addTopLevelItem(parent)
                for entry in report_outline.children(chapter.key):
                    parent.addChild(self._tree_item(entry, ticked))
            tree.expandAll()
            self._label_tree()
            self._sync_tree_enabled()
        finally:
            tree.blockSignals(False)

    @staticmethod
    def _tree_item(entry, ticked):
        """A part of the tree: ticked as ``ticked`` says; a required one is locked (ticked,
        not checkable, greyed; its children stay usable)."""
        item = QTreeWidgetItem()
        item.setData(0, _KEY_ROLE, entry.key)
        flags = Qt.ItemFlag.ItemIsEnabled
        if not entry.required:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        item.setFlags(flags)
        checked = entry.required or entry.key in ticked
        item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        if entry.required:
            item.setForeground(0, QBrush(QColor(C["muted"])))
        return item

    def part_locked(self, key) -> bool:
        """The part ``key`` cannot be unticked (required by the report structure)."""
        for item in self._tree_items():
            if item.data(0, _KEY_ROLE) == key:
                return not item.flags() & Qt.ItemFlag.ItemIsUserCheckable
        return False

    def _label_tree(self):
        """The tree's texts in the current language (chapters with the project partner's numbers)."""
        for item in self._tree_items():
            entry = report_outline.item(item.data(0, _KEY_ROLE))
            if entry is None:
                continue
            label = QCoreApplication.translate("ReportOutline", entry.label)
            if entry.parent is None and entry.number is not None:
                label = f"{entry.number}  {label}"
            item.setText(0, label)
            if entry.required:
                item.setToolTip(0, self.tr("Required by the report structure."))
            elif entry.key == "a_photos":
                item.setToolTip(0, self.tr("Written when a system has photos or plans (card 'Image documentation' of the system page)."))
            else:
                item.setToolTip(0, "")
        QTimer.singleShot(0, self, self._fit_tree_height)

    def _sync_tree_enabled(self):
        """The tables, figures and annexes of an unticked chapter are greyed (their ticks
        stay and come back with the chapter)."""
        for row in range(self.chapter_tree.topLevelItemCount()):
            chapter = self.chapter_tree.topLevelItem(row)
            on = chapter.checkState(0) == Qt.CheckState.Checked
            for index in range(chapter.childCount()):
                chapter.child(index).setDisabled(not on)

    def ticked_parts(self) -> list:
        """The keys ticked in the tree, in outline order (children of an unticked chapter
        included: they come back with it)."""
        return [
            item.data(0, _KEY_ROLE)
            for item in self._tree_items()
            if item.checkState(0) == Qt.CheckState.Checked
        ]

    def chosen_parts(self) -> list:
        """The parts the document writes (:func:`report_outline.normalize_parts`)."""
        return report_outline.normalize_parts(self._document, self.ticked_parts())

    def set_part(self, key, checked: bool):
        """Tick or untick the part ``key`` (as a click on its box; a locked one stays)."""
        for item in self._tree_items():
            if item.data(0, _KEY_ROLE) != key:
                continue
            if item.isDisabled() or not item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                return False
            item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            return True
        return False

    def _on_part_changed(self, item, _column=0):
        """A part ticked or unticked: stored with the project, the preview follows."""
        if self._loading or not item.data(0, _KEY_ROLE):
            return
        self.chapter_tree.blockSignals(True)
        try:
            self._sync_tree_enabled()
        finally:
            self.chapter_tree.blockSignals(False)
        self._parts[self._document] = self.ticked_parts()
        self._store_report_settings()
        self._show_details_state()
        self._refresh_timer.start()

    def _store_report_settings(self):
        """Keep the document, its parts and the recommended variant in the project (saved
        with the project file; the report details and other keys stay)."""
        project = self._project()
        if project is None or self._loading:
            return
        parts = {}
        if self._parts.get(self._document) is not None:
            parts[self._document] = self._parts[self._document]
        project_mod.set_report_settings(
            project,
            document=self._document,
            parts=parts or None,
            recommended=self.cmb_version.chosen_version_id(),
        )

    # -- the recommended variant
    def _choose_stored_variant(self, vid):
        """Show the stored recommended variant (a scenario that is gone, or whose results
        cannot be read, leaves the current results)."""
        if not vid:
            return
        index = self.cmb_version.findData(vid)
        if index >= 0:
            self.cmb_version.setCurrentIndex(index)

    def _on_run_chosen(self, run):
        """The drop-down chose the recommended variant: stored, the preview follows (the
        boxes of the BHE systems follow the run's systems)."""
        if self.cmb_version.chosen_version_id() is None:
            self._version_run = None
        else:
            self._version_run = run
        if self._loading:
            return
        self._fill_systems()
        self._store_report_settings()
        self._show_details_state()
        self.refresh_preview()

    def _version_read_failed(self, name):
        if self._loading:
            return  # the stored choice: the current results are shown instead
        QMessageBox.warning(
            self,
            self.tr("Scenarios"),
            self.tr("The results saved with %1 could not be read.").replace("%1", name),
        )

    # ------------------------------------------------------------- report details
    def _variant_count(self) -> int:
        """The rows of the variant comparison: the current results and every scenario
        with a stored run (as :func:`gui.core.report_facts.collect` lists them)."""
        current = getattr(self._parent_window, "_last_result", None)
        return int(_has_results(current)) + len(stored_run_versions(self._project() or {}))

    def _show_details_state(self):
        """The line under "Report details…": status, version and the texts still missing
        (their names in the tooltip, in the language of the program)."""
        details = report_details.details_of(self._project())
        missing = report_details.missing_texts(
            details, self._document, self.ticked_parts(), variants=self._variant_count()
        )
        status = {
            "draft": self.tr("Draft"),
            "checked": self.tr("Checked"),
            "released": self.tr("Released"),
        }.get(details.get("status"), self.tr("Draft"))
        text = (
            self.tr("%1 · version %2 · %3 texts missing")
            .replace("%1", status)
            .replace("%2", str(details.get("doc_version") or "–"))
            .replace("%3", str(len(missing)))
        )
        self.lbl_details.setText(text)
        language = _ui_language()
        self.lbl_details.setToolTip(
            ", ".join(report_details.gap_text(key, language) for key in missing)
        )

    def open_report_details(self):
        """Edit the report details; OK stores them with the project."""
        project = self._project()
        if project is None:
            return
        dlg = ReportDetailsDialog(self, details=report_details.details_of(project))
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            if report_details.set_details(project, dlg.details()):
                self._show_details_state()
                self._refresh_timer.start()
        finally:
            dlg.deleteLater()

    # --------------------------------------------------------------- content
    def _shown_run(self):
        """The run reported: the scenario's run chosen in the drop-down, else the
        project window's current results."""
        if self._version_run is not None:
            return self._version_run
        return getattr(self._parent_window, "_last_result", None) or {}

    def _report_project(self, last):
        """The project the report is written for: the project window's (its metadata,
        photos, versions, report settings) with the plants and the site the run ``last``
        was calculated with (inputs edited after the run do not mix into its report; a
        scenario's run brings its snapshot)."""
        project = getattr(self._parent_window, "project", None) or {}
        inputs = last.get("inputs")
        if inputs:
            project = {
                **project,
                "arrays": inputs.get("arrays") or {},
                "site": inputs.get("site") or {},
            }
        return project

    def _active_panel(self, index=None):
        """The project window's panel of system ``index`` when it is active (None: the
        first active one); None when there is none."""
        pw = self._parent_window
        for attr in ("array1", "array2", "array3"):
            panel = getattr(pw, attr, None)
            if (
                panel is not None
                and getattr(panel, "chk_aktiv", None) is not None
                and panel.chk_aktiv.isChecked()
                and (index is None or getattr(panel, "index", None) == index)
            ):
                return panel
        return None

    def _fallback_system(self, last):
        """``(index, states)`` of a run of one system as before batch T3: the run's system
        with its inputs (a scenario's run: as the run read them), else the first active
        system of the project when nothing was calculated."""
        index = last.get("array_index") or 1
        states = last.get("array_states")
        if self._version_run is not None and last.get("inputs"):
            # the plant as the version's run read it (with the shared subsurface)
            states = _run_states(last, index) or states
        if states is None:  # nothing computed yet -> active array
            panel = self._active_panel()
            if panel is not None:
                states = panel.array_states
                index = panel.index
        return index, (states or {})

    def _system_states(self, last, index):
        """System ``index``'s inputs as the run ``last`` read them: from the run's inputs
        (with the shared subsurface), else the joint run's entry, else as for a run of one
        system, else the project's panel."""
        states = _run_states(last, index)
        if states is not None:
            return states
        entry = _plant_entry(last, index)
        if entry is not None and entry.get("array_states") is not None:
            return entry["array_states"]
        own, own_states = self._fallback_system(last)
        if own == index:
            return own_states
        panel = self._active_panel(index)
        return (panel.array_states if panel is not None else None) or {}

    def _report_systems(self, last):
        """The :class:`report_facts.ReportSystem` s the report covers (see
        :meth:`reported_systems`): each with its inputs and operating years."""
        chosen = report_facts.resolve_systems(last, self._stored_systems())
        if not chosen:  # a run without results: the system shown, as before
            index, states = self._fallback_system(last)
            years = self._profile_years(last, index, states)
            return [report_facts.ReportSystem(index, states, years)]
        out = []
        for index in chosen:
            states = self._system_states(last, index)
            view = report_facts.run_view(last, index) or last
            years = self._profile_years(view, index, states)
            out.append(report_facts.ReportSystem(index, states, years))
        return out

    def _context(self):
        """``(project, run, systems)`` of the report: the project (with the run's inputs,
        :meth:`_report_project`), the run reported (a copy of it) and the systems."""
        last = dict(self._shown_run() or {})
        return self._report_project(last), last, self._report_systems(last)

    def build_html(self):
        """Build the HTML of the chosen document for the current project, in the report
        language and for the BHE systems in the report."""
        return self._build(*self._context())

    def _build(self, project, last, systems):
        """The HTML of the chosen document for ``project``, the run ``last`` and the
        :class:`report_facts.ReportSystem` s ``systems`` (:meth:`_context`)."""
        primary = systems[0]
        return report_document.build_html(
            project,
            primary.states,
            last,
            document=self._document,
            parts=self.ticked_parts(),
            details=report_details.details_of(self._project()),
            array_index=primary.index,
            years=primary.years,
            recommended_id=self.cmb_version.chosen_version_id(),
            current=getattr(self._parent_window, "_last_result", None),
            language=self.current_language(),
            systems=systems,
        )

    def _profile_years(self, last, index, states=None):
        """The years the load profile is read for, as in the run: the plant's years on
        the run's timeline, else the project's (unless the profile, ``states`` or the
        run's, only fits the cached result's years), else a cached result's of this
        plant (None: not known; :func:`report_builder.profile_years`).  ``last``: the run
        (a joint run: the plant's view of it, :func:`report_facts.run_view`)."""
        timeline = run_cache.plant_years(last, index)
        pw = self._parent_window
        if timeline is None and pw is not None and hasattr(pw, "plant_years"):
            try:
                timeline = pw.plant_years(index)
            except Exception:  # pylint: disable=broad-exception-caught  # the window's timeline cannot be read: not known
                timeline = None
        if states is None:
            states = last.get("array_states")
        return report_builder.profile_years(
            timeline, last.get("sim"), last.get("opt"), report_builder.profile_size(states)
        )

    @staticmethod
    def _preview_html(html_text):
        """Wrap the report in an A4 page on a dark stage — the HTML preview (no QtPdf)."""
        html = html_text.replace("</style>", "\n" + report_builder.preview_css() + "\n</style>", 1)
        html = html.replace(
            '<body class="ogs-report">',
            '<body class="ogs-report"><div class="ogs-preview-page">',
            1,
        )
        html = html.replace("</body>", "</div></body>", 1)
        return html

    def retranslateUi(self):
        """The chapter tree, the details line, the system boxes, the language (when it
        follows the program) and the preview in the current language."""
        if getattr(self, "chapter_tree", None) is not None:
            self.chapter_tree.blockSignals(True)
            try:
                self._label_tree()
            finally:
                self.chapter_tree.blockSignals(False)
        if getattr(self, "lbl_details", None) is not None:
            self._show_details_state()
        if getattr(self, "cmb_version", None) is not None:
            self.cmb_version.retranslateUi()
        if getattr(self, "systems_list", None) is not None:
            self._label_systems()
        if getattr(self, "btn_lang_en", None) is not None:
            self._sync_language()
        if getattr(self, "lbl_pages", None) is not None:
            self._show_pages()
            self._show_state()
        if getattr(self, "preview", None) is not None:
            self.refresh_preview()

    def _source_text(self, last, systems) -> str:
        """The data basis: the systems reported, the run (last calculation or scenario;
        inputs changed since) and what it holds."""
        bits = [", ".join(self._system_name(system.index) for system in systems)]
        # the run reported (last calculation or scenario), inputs changed since
        # (a scenario's run from the drop-down has its own inputs)
        pw = self._parent_window
        changed = False
        if self._version_run is None and pw is not None and hasattr(pw, "inputs_changed"):
            try:
                changed = bool(pw.inputs_changed(last))
            except Exception:  # pylint: disable=broad-exception-caught  # unknown: shown as not changed
                changed = False
        source = run_source_ui.run_source_text(last, changed, sep=" · ")
        if source:
            bits.append(source)
        # pylint: disable-next=protected-access  # the report modules' shared helper
        if report_builder._final_pending(last.get("sim"), last.get("opt")):
            bits.append(self.tr("Simulating the final layout…"))
        else:
            bits.append(
                self.tr("Simulation available") if last.get("sim") else self.tr("No simulation")
            )
        if last.get("opt"):
            bits.append(self.tr("Optimization available"))
        return " · ".join(bits)

    def refresh_preview(self):
        """Rebuild the HTML and print it for the preview (in the background; the chip on the
        stage says so until the new pages are shown).

        The project window calls it again when the background simulation of an
        optimization's final layout arrives.
        """
        self._refresh_timer.stop()
        self._show_details_state()
        self._fill_systems()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            project, last, systems = self._context()
            html = self._build(project, last, systems)
            self._build_error = ""
            # the same document already shown (or being printed) is not printed again
            waiting = self._pdf_preview() and self._printer.busy()
            if html != self._html or not (self.preview_ready() or waiting):
                self._html = html
                self._token += 1
                self._show_document()
            self.lbl_source.setText(self._source_text(last, systems))
        except Exception as exc:  # pylint: disable=broad-exception-caught  # any error of the build is shown, never raised into Qt
            self._preview_failed(str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _show_document(self):
        """Show ``self._html``: print it for the PDF preview, or load the HTML sheet."""
        if self._pdf_preview():
            self._set_state("updating" if self._pdf is not None else "preparing")
            self._printer.request(self._html, self._token)
            return
        old, self._preview_file = self._preview_file, None
        self._preview_file = report_print.show_html(self.preview, self._preview_html(self._html))
        report_print.remove_file(old)

    def _preview_failed(self, message):
        """The HTML could not be built: no document is current (a later print result is
        dropped), the chip and the data basis say why."""
        self._build_error = message
        self._html = ""
        self._token += 1
        text = self.tr("The preview could not be made:\n%1").replace("%1", message)
        if self._pdf_preview():
            self._set_state("failed", message)
        else:
            self.preview.setHtml(
                "<p style='color:#C62828;font-family:sans-serif'>"
                + text.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>")
                + "</p>"
            )
        self.lbl_source.setText(text)

    # ------------------------------------------------------------- preview: results
    def _on_printed(self, data, token):
        """A printed preview: shown when it is the newest document (on the page shown
        before), the earlier document released."""
        if token != self._token or not shiboken6.isValid(self):
            return
        view = self.preview
        old_document, old_buffer = self._pdf_document, self._pdf_buffer
        page = view.pageNavigator().currentPage() if old_document is not None else 0
        buffer = QBuffer(self)
        buffer.setData(QByteArray(data))
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        document = QPdfDocument(self)
        document.load(buffer)
        self._pdf_document, self._pdf_buffer = document, buffer
        view.setDocument(document)
        # the pages are usually known at once; when QtPdf reads them later, the page shown
        # before, the hint and the zoom follow once the view has laid them out
        self._goto_page = page
        document.statusChanged.connect(self._on_pdf_status)
        if old_document is not None:
            old_document.close()
            old_document.deleteLater()
        if old_buffer is not None:
            old_buffer.close()
            old_buffer.deleteLater()
        self._pdf = (self._html, bytes(data))
        self._set_state(None)
        self._on_pdf_pages()

    def _on_pdf_status(self, status):
        """QtPdf has read the PDF later than :meth:`_on_printed`: its pages follow one
        event-loop turn later (after the view's own update)."""
        if status == QPdfDocument.Status.Ready:
            QTimer.singleShot(0, self, self._on_pdf_pages)

    def _on_pdf_pages(self):
        """The pages of the PDF shown are known: back on the page shown before the refresh
        (once), the hint "A4 preview · n pages" and the zoom follow."""
        document = self._pdf_document
        if document is None or not shiboken6.isValid(self):
            return
        count = document.pageCount()
        if count and self._goto_page is not None:
            page, self._goto_page = self._goto_page, None
            self.preview.pageNavigator().jump(max(0, min(page, count - 1)), QPointF(), 0)
        self._show_pages()
        self._show_zoom()

    def _on_print_failed(self, message, token):
        """The newest document could not be printed: the chip says why (the pages shown
        before stay)."""
        if token != self._token or not shiboken6.isValid(self):
            return
        self._set_state("failed", message)

    def _on_html_loaded(self, ok):
        """The HTML preview (no QtPdf) has loaded the newest document."""
        if ok:
            self._loaded_token = self._token

    def preview_ready(self) -> bool:
        """The preview shows the document built last (its PDF is printed and shown)."""
        if not self._html:
            return False
        if not self._pdf_preview():
            return self._loaded_token == self._token
        return self._pdf is not None and self._pdf[0] is self._html

    def preview_pdf(self):
        """The bytes of the PDF the preview shows (None: none yet, or no PDF preview)."""
        return self._pdf[1] if self._pdf is not None else None

    def preview_pages(self) -> int:
        """The number of pages of the PDF the preview shows (0: none)."""
        document = self._pdf_document
        return int(document.pageCount()) if document is not None else 0

    # ---------------------------------------------------------------- export
    def _selected_format(self):
        idx = self.grp_format.checkedId()
        return self._formats[idx if idx >= 0 else 0]

    def default_file_name(self) -> str:
        """``<project>_<document>_<date>`` (no extension); the document in the report
        language: "Bericht" / "Kurzbericht", "Report" / "Short_report"."""
        language = self.current_language()
        fallback = "Project" if language == "en" else "Projekt"
        project = self._project() or {}
        name = (project.get("meta") or {}).get("name") or fallback
        name = " ".join("".join(c for c in name if c.isalnum() or c in " _-").split()) or fallback
        document = report_outline.file_label(self._document, language)
        return f"{name}_{document}_{_dt.date.today().isoformat()}"

    def generate_report(self):
        """Write the report in the format the user picked (the PDF: the preview's pages
        when they belong to the document shown, else printed now)."""
        label, ext, ok = self._selected_format()
        if not ok:
            QMessageBox.information(
                self,
                self.tr("Format not available"),
                self.tr("DOCX needs python-docx:\n\n    pip install python-docx"),
            )
            return
        if self._refresh_timer.isActive() or not self._html:
            self.refresh_preview()  # a change still waits: the document as chosen now
        if not self._html:
            QMessageBox.critical(
                self,
                self.tr("Report"),
                self.tr("The report could not be written:\n\n%1").replace("%1", self._build_error),
            )
            return

        start = os.path.join(paths.data_dir(), f"{self.default_file_name()}.{ext}")
        file_filter = (
            self.tr("%1 file (*.%2)").replace("%2", ext).replace("%1", label)
            + ";;"
            + self.tr("All files (*)")
        )
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Save report"), start, file_filter)
        if not path:
            return
        if not path.lower().endswith(f".{ext}"):
            path += f".{ext}"

        html_text, printed = self._html, self._pdf
        project, last, systems = self._context()
        primary = systems[0]
        # The page stays open while it writes: the PDF waits in an event loop of its
        # own, and Back / Esc / closing the window there would delete the page under
        # this method (done() closes it once the export is over).
        self._exporting, self._pending_done = True, None
        self.btn_generate.setEnabled(False)
        self.btn_back.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            try:
                if ext == "html":
                    report_builder.write_html(path, html_text)
                elif ext == "pdf":
                    if printed is not None and printed[0] is html_text:
                        with open(path, "wb") as f:
                            f.write(printed[1])
                    else:
                        self._write_pdf(path, html_text)
                elif ext == "docx":
                    report_builder.write_docx(
                        path,
                        project,
                        primary.states,
                        last,
                        array_index=primary.index,
                        years=primary.years,
                        html_text=html_text,
                    )
                size_kb = os.path.getsize(path) / 1024
            except Exception as exc:  # pylint: disable=broad-exception-caught  # any write error is shown in a box
                QApplication.restoreOverrideCursor()
                if not shiboken6.isValid(self):
                    return  # deleted with the window while the PDF was printed
                self.btn_generate.setEnabled(True)
                QMessageBox.critical(
                    self,
                    self.tr("Report"),
                    self.tr("The report could not be written:\n\n%1").replace("%1", str(exc)),
                )
                return
            QApplication.restoreOverrideCursor()
            if not shiboken6.isValid(self):
                return  # deleted with the window while the PDF was printed
            self.btn_generate.setEnabled(True)
            QMessageBox.information(
                self,
                self.tr("Report saved"),
                self.tr("The report was saved:\n\n%1\n(%2 KB)").replace("%2", f"{size_kb:.0f}").replace("%1", path),
            )
        finally:
            self._end_export()

    def _end_export(self):
        """The export is over: Back works again, and a Back / Esc / window close
        asked for meanwhile closes the page now."""
        if not shiboken6.isValid(self):
            return
        self._exporting = False
        self.btn_back.setEnabled(True)
        pending, self._pending_done = self._pending_done, None
        if pending is not None:
            self.done(pending)

    def done(self, r):
        """Close the page; during an export only once it is over (:meth:`_end_export`).
        The background printer stops (a late print result reaches nobody)."""
        if self._exporting:
            self._pending_done = r
            return
        self._refresh_timer.stop()
        if self._printer is not None:
            self._printer.close()
        report_print.remove_file(self._preview_file)
        self._preview_file = None
        super().done(r)

    @staticmethod
    def _write_pdf(path, html_text, timeout_ms=report_print.TIMEOUT_MS):
        """Print the report HTML to a paginated A4 PDF (:func:`gui.core.report_print.write_pdf`;
        kept for callers of the earlier name)."""
        return report_print.write_pdf(path, html_text, timeout_ms)
