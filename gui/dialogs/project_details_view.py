# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only view of the project details (name, number, customer, address, location,
description).

Every window except the project window opens this view from its "Project details"
button (``gui.widgets.page_chrome.open_project_details``); only the project window
changes the details, in the form the project was created with
(``gui.dialogs.new_project_dialog.NewProjectDialog``).  The view reads ``meta`` and
never changes it.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QT_TRANSLATE_NOOP, Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from gui.core.i18n import bind, retranslate_tree
from gui.widgets.controls import make_vscroll
from gui.widgets.dialog_card import CardDialog

# shown for a detail that is not filled in
EMPTY = "—"


def _text(value) -> str:
    """A detail as shown: its text, or :data:`EMPTY` when it is blank."""
    text = "" if value is None else str(value).strip()
    return text or EMPTY


def _coordinate(value) -> str:
    """A latitude / longitude with at most six decimals (no trailing zeros), or
    :data:`EMPTY` when it is missing or not a number."""
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return EMPTY
    if not math.isfinite(number):
        return EMPTY
    return f"{number:.6f}".rstrip("0").rstrip(".")


def details_rows(meta: dict | None) -> list[tuple[str, list[tuple[str, str]]]]:
    """The details the view shows: ``[(section, [(label, value), ...]), ...]``.

    Section titles and labels are the English sources (context "ProjectDetailsView");
    values are formatted for display.  A row with the label "" spans both columns (the
    description).  This is the one place that lists the shown fields.
    """
    meta = meta or {}
    return [
        (
            QT_TRANSLATE_NOOP("ProjectDetailsView", "Project information"),
            [
                (QT_TRANSLATE_NOOP("ProjectDetailsView", "Project name"), _text(meta.get("name"))),
                (QT_TRANSLATE_NOOP("ProjectDetailsView", "Project number"), _text(meta.get("project_number"))),
                (QT_TRANSLATE_NOOP("ProjectDetailsView", "Customer"), _text(meta.get("customer"))),
                (QT_TRANSLATE_NOOP("ProjectDetailsView", "Address"), _text(meta.get("address"))),
            ],
        ),
        (
            QT_TRANSLATE_NOOP("ProjectDetailsView", "Project location"),
            [
                (QT_TRANSLATE_NOOP("ProjectDetailsView", "Latitude"), _coordinate(meta.get("lat"))),
                (QT_TRANSLATE_NOOP("ProjectDetailsView", "Longitude"), _coordinate(meta.get("lon"))),
            ],
        ),
        (
            QT_TRANSLATE_NOOP("ProjectDetailsView", "Project description"),
            [("", _text(meta.get("description")))],
        ),
    ]


class ProjectDetailsView(CardDialog):
    """The project details as text (selectable, not editable), with one Close button
    and a hint where they are changed."""

    def __init__(self, parent=None, meta: dict | None = None):
        super().__init__(
            parent,
            title="",
            glyph="info",
            window_title="",
            size=(560, 480),
            min_size=(440, 360),
        )
        self.value_labels = {}  # English label -> its value QLabel (checks, tests)
        self.set_body(self._build_body(meta))
        self.set_footer(self.build_footer("", "", self.accept))
        self.btn_cancel.hide()
        self.retranslateUi()
        self.fit()
        self.btn_primary.setFocus()

    def retranslateUi(self):
        """Heading, window title, Close and the bound labels in the current language."""
        self._heading.setText(self.tr("Project details"))
        self.setWindowTitle(self.tr("OptiGeoS - Project details"))
        if getattr(self, "btn_primary", None) is not None:  # the footer is built
            self.btn_primary.setText(self.tr("Close"))
        retranslate_tree(self)

    def _build_body(self, meta):
        body = QWidget()
        body.setObjectName("dialogBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 18, 24, 14)
        layout.setSpacing(14)

        # one grid for all sections, so the captions and values line up across them
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        row = 0
        for section, rows in details_rows(meta):
            title = QLabel()
            title.setObjectName("sectionTitle")
            bind(self, title, section)
            if row:
                title.setContentsMargins(0, 10, 0, 0)  # space between the sections
            grid.addWidget(title, row, 0, 1, 2)
            row += 1
            for label, value in rows:
                shown = QLabel(value)
                shown.setObjectName("fieldValue")
                shown.setTextFormat(Qt.TextFormat.PlainText)  # user text, never markup
                shown.setWordWrap(True)
                shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                if label:
                    caption = QLabel()
                    caption.setObjectName("fieldLabel")
                    bind(self, caption, label)
                    grid.addWidget(caption, row, 0, Qt.AlignmentFlag.AlignTop)
                    grid.addWidget(shown, row, 1)
                else:
                    grid.addWidget(shown, row, 0, 1, 2)
                self.value_labels[label or section] = shown
                row += 1
        layout.addLayout(grid)

        hint = QLabel()
        hint.setObjectName("sectionHint")
        hint.setWordWrap(True)
        self._hint = hint
        bind(self, hint, "To change these details, use Project details in the project window.")
        layout.addWidget(hint)
        layout.addStretch()

        scroll = make_vscroll()
        scroll.setObjectName("dialogScroll")
        scroll.setWidget(body)
        return scroll
