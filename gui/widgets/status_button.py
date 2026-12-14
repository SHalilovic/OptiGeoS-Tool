# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared button helpers and the dashboard status tile.

Colors for named chrome buttons live in ``gui/style/buttons.qss``.
Status tiles keep a fill color because that color comes from saved data.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from gui.style import set_scaled_style


def style_button(button, name: str, *, width=None, height=None) -> None:
    """Assign a QSS object name. Sizes stay in Python; colors stay in QSS."""
    button.setObjectName(name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if width is not None and height is not None:
        button.setFixedSize(width, height)
    elif height is not None:
        button.setFixedHeight(height)
    elif width is not None:
        button.setFixedWidth(width)


def set_style_state(widget: QWidget, key: str, value) -> None:
    """Update a QSS dynamic property, e.g. ``[state="fail"]`` or ``[done="true"]``."""
    widget.setProperty(key, value)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


class StatusButton(QWidget):
    """A coloured status tile with a warning line below it (its font sizes follow the text
    size)."""

    def __init__(self, title, bg_color, warning_text="", warning_color="#D32F2F"):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(2)

        self.btn = QPushButton(title)
        self.btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.btn.setMinimumHeight(80)
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.btn)

        self.warning_lbl = QLabel(warning_text)
        self.warning_lbl.setWordWrap(True)
        self.warning_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.warning_lbl.setMinimumHeight(20)
        self.warning_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        layout.addWidget(self.warning_lbl)
        self.set_status(bg_color, warning_text, warning_color)

    def set_status(self, bg_color, warning_text="", warning_color="#D32F2F"):
        """Set the card colour and the warning line under the title."""
        set_scaled_style(
            self.btn,
            f"QPushButton {{"
            f"  background-color: {bg_color};"
            f"  border: 1px solid #000000;"
            f"  font-size: 20px;"
            f"  color: #000000;"
            f"}}"
            f"QPushButton:hover {{ border: 2px solid #000000; }}",
        )
        self.warning_lbl.setText(warning_text)
        set_scaled_style(self.warning_lbl, f"color: {warning_color}; font-size: 12px;")
