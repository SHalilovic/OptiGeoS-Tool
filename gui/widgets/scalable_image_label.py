# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Label that keeps one image fitted inside a viewer window (PR #7, adapted).

The image is scaled down to the label's size in device pixels (sharp on a scaled
screen) and never scaled up beyond its own size: a small image stays at 100 %.
The stored image is not changed.
"""

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy

_DPR_CHANGE = getattr(QEvent.Type, "DevicePixelRatioChange", None)


class ScalableImageLabel(QLabel):
    """Draw ``pixmap`` fitted to the label (aspect ratio kept, at most 100 %)."""

    def __init__(self, pixmap, parent=None):
        super().__init__(parent)
        self._original_pixmap = QPixmap(pixmap)
        self._shown_key = None

        self.setObjectName("photoView")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(1, 1)
        # the label takes the size the window gives it; the pixmap never pushes it larger
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

        self._update_pixmap()

    def original_size(self) -> QSize:
        """The size of the image [px] as given."""
        return self._original_pixmap.size()

    def shown_scale(self) -> float:
        """Image pixels shown per original pixel (1.0 at most; 0 without an image)."""
        shown = self.pixmap()
        if shown is None or shown.isNull() or self._original_pixmap.isNull():
            return 0.0
        return shown.width() / self._original_pixmap.width()

    def resizeEvent(self, event):
        """Fit the image again when the window size changes."""
        super().resizeEvent(event)
        self._update_pixmap()

    def event(self, event):
        """Fit the image again when the window moves to a screen with another scaling."""
        if _DPR_CHANGE is not None and event.type() == _DPR_CHANGE:
            self._update_pixmap()
        return super().event(event)

    def _update_pixmap(self):
        if self._original_pixmap.isNull():
            return
        dpr = self.devicePixelRatioF() or 1.0
        target = QSize(max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr)))
        original = self._original_pixmap
        if original.width() <= target.width() and original.height() <= target.height():
            size = original.size()  # fits: shown at 100 %, never enlarged
        else:
            size = original.size().scaled(target, Qt.AspectRatioMode.KeepAspectRatio)
            size = QSize(max(1, size.width()), max(1, size.height()))
        key = (size.width(), size.height(), dpr)
        if key == self._shown_key:
            return
        self._shown_key = key
        if size == original.size():
            shown = QPixmap(original)
        else:
            shown = original.scaled(
                size,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        shown.setDevicePixelRatio(dpr)
        self.setPixmap(shown)
