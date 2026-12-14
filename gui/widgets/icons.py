# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Vector icons drawn with QPainter.

No image assets: each glyph is stroked in a 24×24 logical box and rendered at
``scale`` × so it stays crisp on 125/150/200 % displays.  Callers pass the ink
color, which keeps the icon set usable in both the green and the muted state.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
import math
from PySide6.QtGui import QPainterPath

_BOX = 24.0


def _stroke(painter, color, width=1.8):
    pen = QPen(
        QColor(color),
        width,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    return pen


def _layers(painter, color):
    _stroke(painter, color)
    for offset in (0.0, 4.4, 8.8):
        painter.drawPolygon(
            [
                QPointF(12, 4 + offset),
                QPointF(19.5, 7.6 + offset),
                QPointF(12, 11.2 + offset),
                QPointF(4.5, 7.6 + offset),
            ]
        )


def _borehole(painter, color):
    """EWS: a U-tube whose two legs carry the flow back up."""
    _stroke(painter, color, 2.0)
    left, right, top, bend = 8.2, 15.8, 6.4, 14.5
    painter.drawLine(QPointF(left, top), QPointF(left, bend))
    painter.drawLine(QPointF(right, top), QPointF(right, bend))
    painter.drawArc(QRectF(left, bend - 3.8, right - left, 7.6), 180 * 16, 180 * 16)
    for x in (left, right):
        painter.drawLine(QPointF(x, top), QPointF(x - 2.6, top + 3.0))
        painter.drawLine(QPointF(x, top), QPointF(x + 2.6, top + 3.0))


def _gear(painter, color):
    """Filled gear: eight teeth around a ring, with the hub punched out."""

    teeth, outer, valley, hub = 8, 10.5, 7.2, 3.4
    path = QPainterPath()
    for index in range(teeth):
        base = index * (2 * math.pi / teeth)
        half = math.pi / teeth
        tip = half * 0.38
        for order, (radius, angle) in enumerate(
            (
                (valley, base - half + tip),
                (outer, base - tip),
                (outer, base + tip),
                (valley, base + half - tip),
            )
        ):
            point = QPointF(12 + radius * math.cos(angle), 12 + radius * math.sin(angle))
            if index == 0 and order == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
    path.closeSubpath()
    hole = QPainterPath()
    hole.addEllipse(QPointF(12, 12), hub, hub)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.fillPath(path.subtracted(hole), QColor(color))


def _thermometer(painter, color):
    _stroke(painter, color)
    painter.drawLine(QPointF(12, 4.5), QPointF(12, 14))
    painter.drawEllipse(QPointF(12, 17), 3.2, 3.2)
    for y in (7.0, 9.6, 12.2):
        painter.drawLine(QPointF(14.4, y), QPointF(16.6, y))


def _heatpump(painter, color):
    _stroke(painter, color)
    painter.drawRoundedRect(QRectF(4, 6.5, 16, 11), 2.4, 2.4)
    painter.drawEllipse(QPointF(10, 12), 3.0, 3.0)
    painter.drawLine(QPointF(15.2, 9.6), QPointF(17.4, 9.6))
    painter.drawLine(QPointF(15.2, 12), QPointF(17.4, 12))
    painter.drawLine(QPointF(15.2, 14.4), QPointF(17.4, 14.4))


def _sliders(painter, color):
    _stroke(painter, color)
    for y, knob in ((7.5, 9.0), (12.0, 15.0), (16.5, 11.0)):
        painter.drawLine(QPointF(4.5, y), QPointF(19.5, y))
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(knob, y), 2.0, 2.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)


def _image(painter, color):
    _stroke(painter, color)
    painter.drawRoundedRect(QRectF(4, 5.5, 16, 13), 2.4, 2.4)
    painter.drawEllipse(QPointF(9, 10), 1.5, 1.5)
    painter.drawPolyline(
        [
            QPointF(5.4, 16.6),
            QPointF(10.2, 12.2),
            QPointF(13.4, 15.0),
            QPointF(16.2, 12.4),
            QPointF(18.6, 14.8),
        ]
    )


def _bars(painter, color):
    _stroke(painter, color)
    painter.drawLine(QPointF(4.5, 19), QPointF(19.5, 19))
    for x, top in ((8.0, 12.0), (12.0, 8.0), (16.0, 14.5)):
        painter.drawLine(QPointF(x, 19), QPointF(x, top))


def _trend(painter, color):
    _stroke(painter, color)
    painter.drawLine(QPointF(4.5, 19), QPointF(19.5, 19))
    painter.drawPolyline(
        [QPointF(5.5, 15.5), QPointF(10, 11.5), QPointF(13.5, 14), QPointF(18.5, 6.5)]
    )
    painter.drawLine(QPointF(18.5, 6.5), QPointF(14.6, 7.0))
    painter.drawLine(QPointF(18.5, 6.5), QPointF(18.0, 10.4))


def _save(painter, color):
    _stroke(painter, color)
    painter.drawRoundedRect(QRectF(4.5, 4.5, 15, 15), 2.4, 2.4)
    painter.drawRect(QRectF(8.5, 4.5, 7, 5))
    painter.drawRect(QRectF(8, 13, 8, 6.5))


def _copy(painter, color):
    _stroke(painter, color)
    painter.drawRoundedRect(QRectF(8.5, 8.5, 11, 11), 2.2, 2.2)
    painter.drawPolyline(
        [
            QPointF(5.6, 15.5),
            QPointF(4.5, 15.5),
            QPointF(4.5, 4.5),
            QPointF(15.5, 4.5),
            QPointF(15.5, 5.6),
        ]
    )


def _play(painter, color):
    _stroke(painter, color)
    painter.drawEllipse(QPointF(12, 12), 8.0, 8.0)
    painter.setBrush(QColor(color))
    painter.drawPolygon([QPointF(10, 8.2), QPointF(16.6, 12), QPointF(10, 15.8)])
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _pencil(painter, color):
    _stroke(painter, color)
    painter.drawPolyline(
        [
            QPointF(4.8, 19.2),
            QPointF(5.6, 15.4),
            QPointF(16.2, 4.8),
            QPointF(19.2, 7.8),
            QPointF(8.6, 18.4),
            QPointF(4.8, 19.2),
        ]
    )
    painter.drawLine(QPointF(14.1, 6.9), QPointF(17.1, 9.9))


def _document(painter, color):
    _stroke(painter, color)
    painter.drawPolyline(
        [
            QPointF(13.4, 3.8),
            QPointF(6, 3.8),
            QPointF(6, 20.2),
            QPointF(18, 20.2),
            QPointF(18, 8.4),
            QPointF(13.4, 3.8),
            QPointF(13.4, 8.4),
            QPointF(18, 8.4),
        ]
    )
    painter.drawLine(QPointF(9, 13), QPointF(15, 13))
    painter.drawLine(QPointF(9, 16.4), QPointF(15, 16.4))


def _pin(painter, color):
    _stroke(painter, color)
    painter.drawPolyline([QPointF(12, 20.4), QPointF(6.6, 13.2), QPointF(6.6, 9.4)])
    painter.drawArc(QRectF(6.6, 3.6, 10.8, 10.8), 0, 180 * 16)
    painter.drawLine(QPointF(17.4, 9.0), QPointF(17.4, 13.2))
    painter.drawLine(QPointF(17.4, 13.2), QPointF(12, 20.4))
    painter.drawEllipse(QPointF(12, 9.4), 2.3, 2.3)


def _close(painter, color):
    _stroke(painter, color, 2.0)
    painter.drawLine(QPointF(6.8, 6.8), QPointF(17.2, 17.2))
    painter.drawLine(QPointF(17.2, 6.8), QPointF(6.8, 17.2))


def _folder_plus(painter, color):
    _stroke(painter, color, 2.0)
    painter.drawPolygon(
        [
            QPointF(3.2, 19.6),
            QPointF(3.2, 5.4),
            QPointF(9.4, 5.4),
            QPointF(11.2, 8.0),
            QPointF(20.8, 8.0),
            QPointF(20.8, 19.6),
        ]
    )
    painter.drawLine(QPointF(9.3, 14.0), QPointF(14.7, 14.0))
    painter.drawLine(QPointF(12.0, 11.3), QPointF(12.0, 16.7))


def _info(painter, color):
    _stroke(painter, color)
    painter.drawEllipse(QPointF(12, 12), 8.0, 8.0)
    painter.drawLine(QPointF(12, 11), QPointF(12, 16.4))
    painter.drawPoint(QPointF(12, 7.9))


def _drop(painter, color):

    _stroke(painter, color, 2.0)
    path = QPainterPath()
    path.moveTo(QPointF(12.0, 3.8))
    path.cubicTo(QPointF(18.6, 10.4), QPointF(18.8, 16.4), QPointF(12.0, 20.4))
    path.cubicTo(QPointF(5.2, 16.4), QPointF(5.4, 10.4), QPointF(12.0, 3.8))
    painter.drawPath(path)


def _table(painter, color):
    _stroke(painter, color, 1.8)
    painter.drawRoundedRect(QRectF(4.2, 5.2, 15.6, 13.6), 2.0, 2.0)
    painter.drawLine(QPointF(4.2, 9.4), QPointF(19.8, 9.4))
    painter.drawLine(QPointF(4.2, 13.6), QPointF(19.8, 13.6))
    painter.drawLine(QPointF(10.0, 5.2), QPointF(10.0, 18.8))


def _search(painter, color):
    _stroke(painter, color, 2.0)
    painter.drawEllipse(QPointF(10.4, 10.4), 5.4, 5.4)
    painter.drawLine(QPointF(14.4, 14.4), QPointF(19.2, 19.2))


def _refresh(painter, color):
    _stroke(painter, color, 2.0)
    painter.drawArc(QRectF(5.0, 5.0, 14.0, 14.0), 50 * 16, 260 * 16)
    painter.setBrush(QColor(color))
    painter.drawPolygon([QPointF(17.8, 4.6), QPointF(20.0, 9.8), QPointF(14.6, 9.2)])
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _waves(painter, color):
    _stroke(painter, color, 2.0)
    for y in (7.6, 12.0, 16.4):
        painter.drawArc(QRectF(3.6, y - 2.8, 8.4, 5.6), 0, 180 * 16)
        painter.drawArc(QRectF(12.0, y - 2.8, 8.4, 5.6), 180 * 16, 180 * 16)


def _list(painter, color):
    _stroke(painter, color, 2.0)
    for y in (7.0, 12.0, 17.0):
        painter.drawEllipse(QPointF(6.2, y), 1.4, 1.4)
        painter.drawLine(QPointF(10.0, y), QPointF(19.0, y))


def _alert(painter, color):
    _stroke(painter, color, 2.0)
    painter.drawPolygon([QPointF(12.0, 4.2), QPointF(20.6, 19.4), QPointF(3.4, 19.4)])
    painter.drawLine(QPointF(12.0, 9.4), QPointF(12.0, 14.6))
    painter.drawPoint(QPointF(12.0, 17.2))


def _arrow_left(painter, color):
    _stroke(painter, color)
    painter.drawLine(QPointF(5.5, 12), QPointF(18.5, 12))
    painter.drawLine(QPointF(5.5, 12), QPointF(10.6, 7.0))
    painter.drawLine(QPointF(5.5, 12), QPointF(10.6, 17.0))


def _chevron_right(painter, color):
    _stroke(painter, color, 2.0)
    painter.drawPolyline([QPointF(10, 6.5), QPointF(15.5, 12), QPointF(10, 17.5)])


def _plus(painter, color):
    _stroke(painter, color, 2.4)
    painter.drawLine(QPointF(12, 6.2), QPointF(12, 17.8))
    painter.drawLine(QPointF(6.2, 12), QPointF(17.8, 12))


def _folder(painter, color):
    _stroke(painter, color, 2.0)
    painter.drawPolygon(
        [
            QPointF(3.2, 19.6),
            QPointF(3.2, 5.4),
            QPointF(9.4, 5.4),
            QPointF(11.2, 8.0),
            QPointF(20.8, 8.0),
            QPointF(20.8, 19.6),
        ]
    )


_GLYPHS = {
    "layers": _layers,
    "borehole": _borehole,
    "gear": _gear,
    "thermometer": _thermometer,
    "heatpump": _heatpump,
    "sliders": _sliders,
    "image": _image,
    "bars": _bars,
    "trend": _trend,
    "save": _save,
    "copy": _copy,
    "play": _play,
    "pencil": _pencil,
    "document": _document,
    "close": _close,
    "folder_plus": _folder_plus,
    "pin": _pin,
    "info": _info,
    "search": _search,
    "refresh": _refresh,
    "waves": _waves,
    "list": _list,
    "alert": _alert,
    "drop": _drop,
    "table": _table,
    "arrow-left": _arrow_left,
    "chevron-right": _chevron_right,
    "plus": _plus,
    "folder": _folder,
}


def icon_pixmap(name: str, color: str = "#3E6313", size: int = 24, scale: int = 4) -> QPixmap:
    """Render ``name`` at ``size`` logical pixels in ``color``."""
    glyph = _GLYPHS.get(name)
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    if glyph is None:
        return pixmap
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size * scale / _BOX, size * scale / _BOX)
    glyph(painter, color)
    painter.end()
    # Drawn oversampled, shown at ``size`` logical pixels.
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def icon(name: str, color: str = "#3E6313", size: int = 24, scale: int = 4) -> QIcon:
    """Return a tinted icon for one of the drawn symbols."""
    return QIcon(icon_pixmap(name, color, size, scale))
