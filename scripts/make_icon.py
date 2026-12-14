# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render the OptiGeoS logo mark to a Windows .ico file for the desktop shortcut.

Used by install_windows.bat:  python -B scripts/make_icon.py <target.ico>
"""

import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

SIZE = 256


def main(target: str) -> int:
    """Write the logo mark as a 256 px icon to ``target``; 0 on success."""
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    svg = Path(__file__).resolve().parents[1] / "gui" / "resources" / "images" / "logo_mark.svg"
    renderer = QSvgRenderer(str(svg))
    if not renderer.isValid():
        return 1
    image = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    view = renderer.defaultSize()
    scale = min(SIZE / max(view.width(), 1), SIZE / max(view.height(), 1))
    width, height = view.width() * scale, view.height() * scale
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF((SIZE - width) / 2, (SIZE - height) / 2, width, height))
    painter.end()
    ok = image.save(target, "ICO")
    del app
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "optigeos.ico"))
