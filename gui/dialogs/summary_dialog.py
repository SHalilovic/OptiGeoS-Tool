# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Zusammenfassung / Summary (batch P1, V-19; before: "Projektübersicht") — saved inputs for
every active Anlage, before Berechnung."""

from __future__ import annotations
from PySide6.QtCore import QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from gui.core import summary_export, system_names
from gui.core.project_summary import (  # blocks_calculation: imported from here too
    PlantSummary,
    SummarySection,
    blocks_calculation,
    build_plant_summary,
)
from gui.style import fit_px
from gui.style.colors import C
from gui.widgets.accordion import Accordion
from gui.widgets.controls import make_vscroll
from gui.widgets.dialog_card import CardDialog

# the window opens as wide as the text size needs (this many px at text size 100 %), at most
# _MAX_WIDTH and _SCREEN_SHARE of the screen; as high as _HEIGHT_SHARE of the screen
_BASE_WIDTH = 960
_MAX_WIDTH = 1100
_SCREEN_SHARE = 0.9
_HEIGHT_SHARE = 0.85
# a row of a section: the gap between label and value, the label's share of a wrapped row
_ROW_GAP = 12
_LABEL_SHARE = 0.45
_ALIGN_H = Qt.AlignmentFlag.AlignHorizontal_Mask

# a summary section -> the method of the system's dashboard (ArrayDashboardDialog) that opens
# its window; ProjectWindow.open_plant_section calls it for a section button of this window
SECTION_FORMS = {
    1: "open_subsurface_dialog",
    2: "open_ews_dialog",
    3: "open_config_dialog",
    4: "open_demand_dialog",
    5: "open_simparams_dialog",
    6: "open_optimization_dialog",
}


def section_opens(plant: dict, number: int) -> bool:
    """The window of section ``number`` can be opened for ``plant`` (as its dashboard
    allows: the simulation parameters not for an optimized plant that is not simulated,
    the optimization settings only for an optimized one)."""
    if plant.get("index") is None or number not in SECTION_FORMS:
        return False
    if number == 5:
        return bool(plant.get("simulation")) or not plant.get("optimization")
    if number == 6:
        return bool(plant.get("optimization"))
    return True


def summary_status(plants: list[dict]) -> tuple[bool, bool, bool]:
    """``(run blocked, results blocked, notes)`` for the active ``plants`` (as for
    :class:`ProjectSummaryDialog`): an issue blocks a new calculation, or also the
    results of a stored run (:func:`blocks_calculation`); ``notes``: any issue or
    warning, blocking or not."""
    run = results = notes = False
    for plant in plants:
        for section in build_plant_summary(plant).sections:
            for row in section.rows:
                notes = notes or bool(row.issue or row.warning)
                run = run or blocks_calculation(section, row)
                results = results or blocks_calculation(section, row, run_only=False)
    return run, results, notes


def initial_size(avail: QRect) -> tuple[int, int]:
    """``(width, height)`` the summary opens at on a screen whose available area is
    ``avail``: as wide as the text size needs (``_BASE_WIDTH`` at 100 %), at most
    ``_MAX_WIDTH`` px and ``_SCREEN_SHARE`` of the screen width; ``_HEIGHT_SHARE`` of the
    screen height.  The rows wrap to whatever width the window has."""
    width = min(fit_px(_BASE_WIDTH), _MAX_WIDTH, int(avail.width() * _SCREEN_SHARE))
    height = int(avail.height() * _HEIGHT_SHARE)
    return max(1, width), max(1, height)


def _text_width(label: QLabel) -> int:
    """The width ``label`` needs to show its text on one line (its styled font)."""
    if not label.text():
        return 0
    label.ensurePolished()
    margins = label.contentsMargins()
    extra = margins.left() + margins.right() + 2 * label.margin()
    # +2: rounding of the font's fractional widths, so a fitting text never wraps
    return label.fontMetrics().horizontalAdvance(label.text()) + extra + 2


def _word_width(label: QLabel) -> int:
    """The width of the longest word of the wrapping ``label`` (the narrowest it wraps
    to without cutting a word)."""
    if not label.text():
        return 0
    label.ensurePolished()
    return label.minimumSizeHint().width() + 2


def _set_alignment(label: QLabel, horizontal: Qt.AlignmentFlag) -> None:
    """Align ``label`` to ``horizontal`` and the top (only when that changes)."""
    if label.alignment() & _ALIGN_H != horizontal:
        label.setAlignment(horizontal | Qt.AlignmentFlag.AlignTop)


class _SummaryRow(QWidget):
    """A row of a section card: the label left, the value right, on one line while both
    fit.  Otherwise both wrap: the label takes its own width, at most ``_LABEL_SHARE`` of
    the row (more when the value is short, never less than its longest word), the value
    the rest, left-aligned once it needs more than one line.  So no row is wider than
    the window."""

    def __init__(self, label: str, value: str, parent=None):
        super().__init__(parent)
        self._label = QLabel(label, self)
        self._label.setObjectName("summaryLabel")
        self._value = QLabel(value, self)
        self._value.setObjectName("summaryValue")
        for part in (self._label, self._value):
            part.setWordWrap(True)
            part.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _split(self, width: int) -> tuple[int, int]:
        """``(label width, value width)`` in a row ``width`` wide."""
        label, value = _text_width(self._label), _text_width(self._value)
        if label + _ROW_GAP + value <= width:
            return label, width - label - _ROW_GAP
        room = max(2, width - _ROW_GAP)
        word = min(label, _word_width(self._label))
        share = max(int(room * _LABEL_SHARE), room - value, word)
        # the value keeps room for its longest word, unless the label's would be cut
        share = min(share, max(word, room - _word_width(self._value)))
        label = min(label, share)
        return max(1, label), max(1, room - label)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 (Qt)
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 (Qt)
        label, value = self._split(width)
        return max(self._label.heightForWidth(label), self._value.heightForWidth(value))

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt)
        width = _text_width(self._label) + _ROW_GAP + _text_width(self._value)
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt)
        # narrow, one line high (like a wrapping QLabel): the layouts take the height
        # for the actual width from heightForWidth; a taller minimum would add empty space
        hint = self.sizeHint()
        return QSize(min(hint.width(), fit_px(160)), hint.height())

    def resizeEvent(self, event):  # noqa: N802 (Qt)
        """Place label and value for the new width."""
        super().resizeEvent(event)
        width, height = self.width(), self.height()
        label, value = self._split(width)
        self._label.setGeometry(0, 0, label, height)
        self._value.setGeometry(width - value, 0, value, height)
        fits = _text_width(self._value) <= value
        _set_alignment(
            self._value, Qt.AlignmentFlag.AlignRight if fits else Qt.AlignmentFlag.AlignLeft
        )


class _NoteLabel(QLabel):
    """A note under its row: right-aligned like the values while it fits on one line,
    wrapped and left-aligned when it is longer."""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

    def resizeEvent(self, event):  # noqa: N802 (Qt)
        """Right-align a note that fits on one line, left-align a wrapped one."""
        super().resizeEvent(event)
        fits = _text_width(self) <= self.width()
        _set_alignment(self, Qt.AlignmentFlag.AlignRight if fits else Qt.AlignmentFlag.AlignLeft)


class _Grip(QSizeGrip):
    """The grip that resizes the window: three short diagonal lines (the style's own
    grip is a grey square on the card)."""

    def paintEvent(self, event):  # noqa: N802 (Qt)
        """Draw the lines in the lower right corner."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(C["muted-2"]), 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        right, bottom = self.width() - 2.0, self.height() - 2.0
        for step in (4.0, 8.0, 12.0):
            painter.drawLine(QPointF(right, bottom - step), QPointF(right - step, bottom))
        painter.end()


class _Footer(QWidget):
    """The footer of the summary; a grip in its lower right corner resizes the
    (frameless) window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dialogFooter")
        self.grip = _Grip(self)

    def resizeEvent(self, event):  # noqa: N802 (Qt)
        """Keep the grip in the lower right corner (inside the card's rounded corner)."""
        super().resizeEvent(event)
        size = self.grip.sizeHint()
        self.grip.setGeometry(
            self.width() - size.width() - 5,
            self.height() - size.height() - 5,
            size.width(),
            size.height(),
        )
        self.grip.raise_()


class ProjectSummaryDialog(CardDialog):
    """The project summary: the saved inputs of the active systems, their notes, a button
    per section that opens its window (:meth:`requested_section`, opened by the project
    window once this closes) and an export as PDF or HTML (:mod:`gui.core.summary_export`).

    ``plants``: as ``ProjectWindow._summary_plants`` (with ``index``, the system's number,
    for the section buttons); ``project``: for the export's project data.

    The rows wrap to the window's width (no text beyond its edge, no horizontal
    scrolling); the window opens at :func:`initial_size` of its screen and can be resized
    (grip in the lower right corner)."""

    def __init__(self, plants: list[dict], parent=None, project=None):
        super().__init__(
            parent,
            title="",
            glyph="list",
            window_title="",
            size=(760, 820),
            # wider at a larger text size: the longest words of label and value fit
            min_size=(fit_px(560), 480),
            styles=("new_project.qss", "accordion.qss", "summary.qss"),
        )
        self._raw_plants = plants
        self._project = project
        self._requested = None
        self._plants = [build_plant_summary(plant) for plant in self._named_plants()]
        self._body = self._build_body()
        self.set_body(self._body)
        self.set_footer(self._build_footer())
        self._apply_titles()
        self.resize(*initial_size(self._screen_area()))
        self.fit()

    def _screen_area(self) -> QRect:
        """The available area of the screen the window opens on (as ``fit`` picks it:
        that of the shown app window, else the one under the cursor)."""
        host = self.parentWidget().window() if self.parentWidget() is not None else None
        screen = host.screen() if host is not None and host.isVisible() else None
        screen = screen or QGuiApplication.screenAt(QCursor.pos())
        screen = screen or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)

    def _build_footer(self):
        footer = _Footer()
        footer.setFixedHeight(fit_px(64))  # the buttons' text grows with the text size
        row = QHBoxLayout(footer)
        row.setContentsMargins(24, 0, 24, 0)
        close = QPushButton()
        close.setObjectName("dialogCancel")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.reject)
        row.addWidget(close)
        row.addStretch()
        export = QPushButton()
        export.setObjectName("dialogPrimary")
        export.setCursor(Qt.CursorShape.PointingHandCursor)
        export.clicked.connect(self._export)
        row.addWidget(export)
        self.btn_cancel = close
        self.btn_export = export
        self._grip = footer.grip
        return footer

    def _named_plants(self) -> list:
        """The plants with the names the project gives them now (batch P1, V-18:
        :func:`gui.core.system_names.display_name`; a plant without ``index`` or without a
        project keeps the name it came with)."""
        if self._project is None:
            return list(self._raw_plants)
        named = []
        for plant in self._raw_plants:
            if plant.get("index") is not None:
                plant = {**plant, "name": system_names.display_name(self._project, plant["index"])}
            named.append(plant)
        return named

    def _apply_titles(self):
        # batch P1 (V-19): the inputs check is the "Summary" everywhere (its button, this
        # page, its export and the manual); "Project overview" is the main page
        self._heading.setText(self.tr("Summary"))
        self.setWindowTitle(self.tr("OptiGeoS - Summary"))
        self.btn_cancel.setText(self.tr("Close"))
        self.btn_export.setText(self.tr("Export"))
        self.btn_export.setToolTip(
            self.tr("Save this summary as a PDF or HTML document (not loadable as a project)")
        )
        self.btn_export.setEnabled(bool(self._plants))
        self._grip.setToolTip(self.tr("Drag to resize the window"))

    def _export(self):
        """Save the summary as PDF or HTML (:func:`gui.core.summary_export.export_summary`)."""
        summary_export.export_summary(self, self._plants, self._project)

    def requested_section(self):
        """``(system number, section number)`` of the section button that closed this
        window, else None."""
        return self._requested

    def _open_section(self, index: int, number: int):
        self._requested = (index, number)
        self.accept()

    def retranslateUi(self):
        """Rebuild the summary text in the current language."""
        self._apply_titles()
        self._plants = [build_plant_summary(plant) for plant in self._named_plants()]
        fresh = self._build_body()
        self._card_layout.replaceWidget(self._body, fresh)
        self._body.deleteLater()
        self._body = fresh

    def _build_body(self):
        scroll = make_vscroll()
        scroll.setObjectName("dialogScroll")
        host = QWidget()
        host.setObjectName("dialogBody")
        layout = QVBoxLayout(host)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(12)

        intro = QLabel(
            self.tr(
                "This summary shows the saved inputs of the active BHE systems. "
                "Please review the values before you start the calculation."
            )
        )
        intro.setObjectName("summaryIntro")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        if not self._plants:
            empty = QLabel(
                self.tr("No active BHE system. Mark at least one BHE system as active.")
            )
            empty.setObjectName("summaryEmpty")
            empty.setWordWrap(True)
            layout.addWidget(empty)
        else:
            accordion = Accordion()
            for index, (plant, raw) in enumerate(zip(self._plants, self._raw_plants)):
                accordion.add_item(
                    plant.name,
                    self._plant_body(plant, raw),
                    expanded=index == 0,
                    trailing=self._plant_badge(plant),
                )
            layout.addWidget(accordion)

        layout.addStretch()
        scroll.setWidget(host)
        return scroll

    def _set_badge_state(self, badge: QLabel, count: int) -> None:
        badge.setProperty("state", "ok" if count == 0 else "warn")
        badge.style().unpolish(badge)
        badge.style().polish(badge)

    def _plant_badge(self, plant: PlantSummary) -> QLabel:
        badge = QLabel(self._badge_text(plant.note_count))
        badge.setObjectName("summaryBadge")
        self._set_badge_state(badge, plant.note_count)
        return badge

    def _plant_body(self, plant: PlantSummary, raw: dict) -> QWidget:
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(14, 0, 14, 14)
        column.setSpacing(10)
        mode = QLabel(plant.mode)
        mode.setObjectName("summaryMode")
        mode.setWordWrap(True)
        column.addWidget(mode)
        for section in plant.sections:
            column.addWidget(self._section_card(section, raw, plant.name))
        return body

    def _open_button(self, raw: dict, number: int, name: str):
        """The button that opens the window of section ``number`` of this system (None
        when that window cannot be opened for it, :func:`section_opens`)."""
        if not section_opens(raw, number):
            return None
        button = QPushButton(self.tr("Open"))
        button.setObjectName("summaryOpen")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(
            self.tr("Close the summary and open this window of %1").replace("%1", name)
        )
        index = int(raw["index"])
        button.clicked.connect(lambda _checked=False: self._open_section(index, number))
        return button

    def _section_card(self, section: SummarySection, raw=None, name="") -> QFrame:
        card = QFrame()
        card.setObjectName("summaryCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel(f"{section.number}.  {section.title}")
        title.setObjectName("summaryTitle")
        title.setWordWrap(True)
        badge = QLabel(self._badge_text(section.note_count))
        badge.setObjectName("summaryBadge")
        self._set_badge_state(badge, section.note_count)
        header.addWidget(title, 1)
        header.addWidget(badge, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        button = self._open_button(raw or {}, section.number, name)
        if button is not None:
            header.addWidget(
                button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
        layout.addLayout(header)

        for row in section.rows:
            # label and value wrap to the card's width (_SummaryRow)
            layout.addWidget(_SummaryRow(row.label, row.value))
            # a note that blocks the calculation (blocks_calculation) is marked:
            # state "block"; the other notes (warnings, later sections) do not block
            note = row.issue or row.warning
            if note:
                issue = _NoteLabel(note)
                issue.setObjectName("summaryIssue")
                issue.setProperty("state", "block" if blocks_calculation(section, row) else "note")
                layout.addWidget(issue)
        return card

    def _badge_text(self, count: int) -> str:
        if count == 0:
            return "OK"
        if count == 1:
            return self.tr("1 note")
        return self.tr("%1 notes").replace("%1", str(count))
