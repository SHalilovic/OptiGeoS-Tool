# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Brand logo drawn from its SVG, so it stays sharp at every display scale.

The image is rendered once per device pixel ratio into a cached pixmap; moving
the window to a screen with another scale renders it again. If the SVG cannot
be read, the PNG next to it is used instead.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from gui.core.paths import resource_image


class SvgLogo(QWidget):
    """Fixed-height logo whose width follows the image's aspect ratio."""

    def __init__(self, height: int, svg: str = "logo.svg", png: str = "logo.png", parent=None):
        super().__init__(parent)
        self._renderer = QSvgRenderer(resource_image(svg), self)
        if self._renderer.isValid():
            self._fallback = QPixmap()
            size = self._renderer.defaultSize()
        else:
            self._renderer = None
            self._fallback = QPixmap(resource_image(png))
            size = self._fallback.size()
        width = round(height * size.width() / size.height()) if size.height() > 0 else height
        self.setFixedSize(width, height)
        self.setAccessibleName("OptiGeoS")
        self._cache = QPixmap()

    def _pixmap(self) -> QPixmap:
        dpr = self.devicePixelRatioF()
        if self._cache.isNull() or self._cache.devicePixelRatio() != dpr:
            pixmap = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self._renderer is not None:
                self._renderer.render(painter, QRectF(pixmap.rect()))
            elif not self._fallback.isNull():
                painter.drawPixmap(
                    0,
                    0,
                    self._fallback.scaled(
                        pixmap.size(),
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    ),
                )
            painter.end()
            pixmap.setDevicePixelRatio(dpr)
            self._cache = pixmap
        return self._cache

    def paintEvent(self, event):
        """Draw the cached logo at the widget's size."""
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._pixmap())
        painter.end()
