# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Thin factories for repeated Qt setup. They return normal PySide6 widgets."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from gui.core.numbers import parse_number
from gui.style import set_scaled_style


def make_vscroll() -> QScrollArea:
    """Vertical-only content scroller used by the large dialogs."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    return scroll


def title_label(text: str, *, size: int = 20, extra: str = "") -> QLabel:
    """Dialog page title (``size`` px of the default text, scaled with the text size).
    ``extra`` keeps the original margin CSS unchanged."""
    label = QLabel(text)
    css = f"font-size: {size}px;"
    if extra:
        css = f"{css} {extra}"
    set_scaled_style(label, css)
    return label


def form_section(title: str, hint: str | None = None) -> QWidget:
    """Titled block used by the card dialogs; callers add rows to its layout."""
    section = QWidget()
    section.setObjectName("formSection")
    column = QVBoxLayout(section)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(8)
    heading = QLabel(title)
    heading.setObjectName("sectionTitle")
    column.addWidget(heading)
    subtitle = None
    if hint:
        subtitle = QLabel(hint)
        subtitle.setObjectName("sectionHint")
        column.addWidget(subtitle)
    section.title_label = heading
    section.hint_label = subtitle
    return section


def field_label(text: str, *, required: bool = False) -> QLabel:
    """Caption shown above a form input; ``required`` appends a red asterisk."""
    label = QLabel(f'{text} <span style="color:#DC2626;">*</span>' if required else text)
    label.setObjectName("fieldLabel")
    label.setTextFormat(Qt.TextFormat.RichText)
    return label


def form_input(placeholder: str = "") -> QLineEdit:
    """Rounded text input used inside the card dialogs."""
    edit = QLineEdit()
    edit.setObjectName("formInput")
    edit.setPlaceholderText(placeholder)
    return edit


def number_edit(text: str = "", *, width: int = 80) -> QLineEdit:
    """Narrow numeric field. Width stays 80 unless a caller passes another."""
    edit = QLineEdit("" if text is None else str(text))
    edit.setFixedWidth(width)
    return edit


def field_note(edit) -> QLabel:
    """Hidden warning line kept on the input as ``edit._field_note``."""
    note = QLabel()
    note.setObjectName("fieldNote")
    note.setWordWrap(True)
    note.hide()
    edit._field_note = note
    return note


def classify_number(text, *, positive=True) -> str:
    """``empty``, ``invalid``, or ``""`` for a numeric form field (the one parser of the GUI,
    :func:`gui.core.numbers.parse_number`: a decimal comma, an exponent and the Unicode minus
    are read; NaN, infinite, "1_000" and units are invalid); ``positive``: 0 or less is
    invalid too."""
    number, status = parse_number(text)
    if status:
        return status
    if positive and number <= 0:
        return "invalid"
    return ""


def mark_input(edit, level, message=""):
    """Color a field yellow for empty or red for invalid, and show ``message``."""
    state = {"empty": "warn", "invalid": "error"}.get(level, "")
    edit.setProperty("state", state)
    edit.style().unpolish(edit)
    edit.style().polish(edit)
    note = getattr(edit, "_field_note", None)
    if note is None:
        return
    note.setText(message)
    note.setVisible(bool(message))
    note.setProperty("state", state)
    note.style().unpolish(note)
    note.style().polish(note)
