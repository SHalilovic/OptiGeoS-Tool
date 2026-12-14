# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from gui.style import apply_style, fit_height
from gui.widgets.icons import icon, icon_pixmap
from gui.core import ui_utils


class CardDialog(QDialog):
    """Base for the rounded, frameless dialogs."""

    def __init__(
        self,
        parent=None,
        *,
        title,
        glyph="folder_plus",
        window_title=None,
        size=(700, 700),
        min_size=(560, 520),
        styles=("new_project.qss",),
    ):
        super().__init__(parent)
        self.setWindowTitle(f"OptiGeoS - {window_title or title}")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(*size)
        self.setMinimumSize(*min_size)
        apply_style(self, *styles)
        self._drag_from = None
        self._min_size = min_size

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 20)

        card = QFrame()
        card.setObjectName("dialogCard")
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(38)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(15, 23, 42, 70))
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)

        self._card_layout = QVBoxLayout(card)
        self._card_layout.setContentsMargins(0, 0, 0, 0)
        self._card_layout.setSpacing(0)
        self._card_layout.addWidget(self._build_title_bar(title, glyph))

    # -- chrome ---------------------------------------------------------
    def _build_title_bar(self, title, glyph):
        bar = QWidget()
        bar.setObjectName("dialogTitleBar")
        fit_height(bar, 52)
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 0, 12, 0)
        row.setSpacing(10)

        mark = QLabel()
        mark.setObjectName("dialogTitleIcon")
        mark.setPixmap(icon_pixmap(glyph, "#3E6313", 20))
        heading = QLabel(title)
        heading.setObjectName("dialogTitle")
        self._heading = heading

        close = QToolButton()
        close.setObjectName("dialogClose")
        close.setIcon(icon("close", "#475569", 16))
        close.setIconSize(QSize(16, 16))
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setToolTip(self.tr("Close"))
        close.clicked.connect(self.reject)
        self._close = close

        row.addWidget(mark)
        row.addWidget(heading)
        row.addStretch()
        row.addWidget(close)
        self._title_bar = bar
        return bar

    def set_body(self, widget):
        """Put the form widget in the card body."""
        self._card_layout.addWidget(widget, 1)

    def set_footer(self, widget):
        """Put a widget in the card footer."""
        self._card_layout.addWidget(widget)

    def build_footer(self, cancel_text, primary_text, on_primary, *, primary_glyph=None):
        """Build the cancel and primary buttons for this card."""
        footer = QWidget()
        footer.setObjectName("dialogFooter")
        fit_height(footer, 64)
        row = QHBoxLayout(footer)
        row.setContentsMargins(24, 0, 24, 0)
        row.setSpacing(10)

        cancel = QPushButton(cancel_text)
        cancel.setObjectName("dialogCancel")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)

        primary = QPushButton(primary_text)
        primary.setObjectName("dialogPrimary")
        primary.setCursor(Qt.CursorShape.PointingHandCursor)
        if primary_glyph:
            primary.setIcon(icon(primary_glyph, "#FFFFFF", 16))
            primary.setIconSize(QSize(16, 16))
        primary.setDefault(True)
        primary.clicked.connect(on_primary)

        row.addWidget(cancel)
        row.addStretch()
        row.addWidget(primary)
        self.btn_cancel, self.btn_primary = cancel, primary
        return footer

    def changeEvent(self, event):
        """Update the close button tooltip when the language changes."""
        if event.type() == QEvent.Type.LanguageChange:
            if getattr(self, "_close", None) is not None:
                self._close.setToolTip(self.tr("Close"))
            retranslate = getattr(self, "retranslateUi", None)
            if callable(retranslate):
                retranslate()
        super().changeEvent(event)

    def fit(self):
        """Clamp to the screen once the body is in place, centred over the app window; once
        shown, clamped and centred again (the shown size can differ from the built one)."""
        min_w, min_h = self._min_size
        ui_utils.fit_to_screen(self, min_w=min_w, min_h=min_h, over=self.parentWidget())
        ui_utils.place_on_show(self, over=self.parentWidget(), min_w=min_w, min_h=min_h)

    # -- frameless window dragging --------------------------------------
    def mousePressEvent(self, event):
        """Start dragging the dialog from its title bar."""
        in_title = self._title_bar.geometry().contains(
            self._title_bar.parentWidget().mapFrom(self, event.position().toPoint())
        )
        if event.button() == Qt.MouseButton.LeftButton and in_title:
            self._drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        """Move the dialog while the title bar is dragged."""
        if self._drag_from is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_from)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        """Stop dragging the dialog."""
        self._drag_from = None
        super().mouseReleaseEvent(event)
