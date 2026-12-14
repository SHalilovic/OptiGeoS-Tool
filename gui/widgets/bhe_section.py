# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
import math

from PySide6.QtWidgets import QWidget, QSizePolicy
from PySide6.QtGui import QPainter, QPen, QBrush, QColor, QPolygonF
from PySide6.QtCore import QPointF, QRectF, Qt

from gui.core import pipe_spacing

#: the pipe layouts the drawing knows ("2U-adjacent" for anything else)
LAYOUTS = ("1U", "2U-adjacent", "2U-diagonal")

_SQRT2 = math.sqrt(2.0)
# the dimensions, in the style of a technical drawing [px; they do not scale with the borehole]
_GAP_PX = 10.0  # from the borehole to a dimension line outside it
_OVERSHOOT_PX = 2.0  # an extension line ends this far beyond its dimension line
_ARROW_PX = 7.0  # the length of an arrowhead
_ARROW_HALF_PX = 2.2  # half the width of an arrowhead
_TEXT_GAP_PX = 4.0  # between a dimension line (or the end of a leader) and its value
_SHOULDER_PX = 8.0  # the horizontal end of a leader
_EDGE_PX = 1.0  # the drawing keeps this margin to the edges of the canvas


def _layout(layout):
    return layout if layout in LAYOUTS else "2U-adjacent"


def _bhe_type(layout):
    return "1U" if layout == "1U" else "2U"


def pipe_centres(d_p, dist, layout="2U-adjacent", definition=None):
    """``[(x, y, inlet)]``: the pipe centres [mm] from the borehole axis (y downwards, as
    on the screen) and whether the pipe carries the flow down.

    ``dist`` is the pipe distance as entered, measured as ``definition``
    (:mod:`gui.core.pipe_spacing`; None: the legacy meaning of the layout's type).
    Single-U: (±r_c, 0).  Double-U: the corners of a square turned 45° to the axes of
    the drawing, (±h, ±h) with h = r_c/√2; the inlets next to each other in the left
    column ("2U-adjacent") or opposite each other on a diagonal ("2U-diagonal").
    """
    layout = _layout(layout)
    r_c = max(0.0, pipe_spacing.centre_radius(dist, definition, d_p, _bhe_type(layout)))
    if layout == "1U":
        return [(-r_c, 0.0, True), (r_c, 0.0, False)]
    h = r_c / _SQRT2
    if layout == "2U-adjacent":
        return [(-h, -h, True), (h, -h, False), (-h, h, True), (h, h, False)]
    return [(-h, -h, True), (h, -h, False), (-h, h, False), (h, h, True)]


def _arrow_points(tip, ux, uy):
    """The corners of an arrowhead with its tip at ``tip``, pointing along (ux, uy)."""
    bx, by = tip.x() - ux * _ARROW_PX, tip.y() - uy * _ARROW_PX
    nx, ny = -uy * _ARROW_HALF_PX, ux * _ARROW_HALF_PX
    return [tip, QPointF(bx + nx, by + ny), QPointF(bx - nx, by - ny)]


def _distance_to_rect(x, y, rect):
    """The distance from the point (x, y) to ``rect`` (0 inside it)."""
    dx = max(rect.left() - x, 0.0, x - rect.right())
    dy = max(rect.top() - y, 0.0, y - rect.bottom())
    return math.hypot(dx, dy)


class _Dimensions:
    """The dimensions of the cross section (extension lines, dimension lines and leaders,
    arrowheads, values), collected before painting so that their extent can be checked."""

    def __init__(self, metrics):
        self.metrics = metrics
        self.extensions = []  # (start, end): thin grey lines from the measured points
        self.lines = []  # (start, end): dimension lines and leaders
        self.arrows = []  # (tip, ux, uy)
        self.texts = []  # (rect, text)

    def text_size(self, text):
        """``(width, height)`` of the value ``text`` [px]."""
        return self.metrics.horizontalAdvance(text) + 2.0, float(self.metrics.height())

    def dimension(self, a, b, ux, uy):
        """A dimension line from ``a`` to ``b`` ((ux, uy): the unit vector from a to b) with an
        arrowhead at each end: inside when both fit, else outside, pointing in."""
        length = (b.x() - a.x()) * ux + (b.y() - a.y()) * uy
        if length >= 2.0 * _ARROW_PX + 4.0:
            self.lines.append((a, b))
            self.arrows += [(a, -ux, -uy), (b, ux, uy)]
        else:
            tail = _ARROW_PX + 6.0
            self.lines.append(
                (
                    QPointF(a.x() - ux * tail, a.y() - uy * tail),
                    QPointF(b.x() + ux * tail, b.y() + uy * tail),
                )
            )
            self.arrows += [(a, ux, uy), (b, -ux, -uy)]

    def bounds(self):
        """``(left, top, right, bottom)`` of everything collected."""
        points = [p for line in self.extensions + self.lines for p in line]
        for tip, ux, uy in self.arrows:
            points += _arrow_points(tip, ux, uy)
        for rect, _text in self.texts:
            points += [rect.topLeft(), rect.bottomRight()]
        xs = [p.x() for p in points]
        ys = [p.y() for p in points]
        return min(xs), min(ys), max(xs), max(ys)

    def paint(self, painter):
        """Paint the dimensions."""
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#555555"), 1))
        for start, end in self.extensions:
            painter.drawLine(start, end)
        painter.setPen(QPen(Qt.GlobalColor.black, 1))
        for start, end in self.lines:
            painter.drawLine(start, end)
        painter.setBrush(QBrush(Qt.GlobalColor.black))
        for tip, ux, uy in self.arrows:
            painter.drawPolygon(QPolygonF(_arrow_points(tip, ux, uy)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for rect, text in self.texts:
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


def _dimensions(metrics, cx, cy, r_b, r_p, r_c, layout, code, d_b, dist):
    """The dimensions of a borehole of radius ``r_b`` around (cx, cy) with the pipe centres
    ``r_c`` from its axis (all in px)."""
    dims = _Dimensions(metrics)

    # the borehole diameter above the borehole: extension lines up from its left and right
    # edge, the dimension line between them, the value above the line
    y_dim = cy - r_b - _GAP_PX
    for x in (cx - r_b, cx + r_b):
        dims.extensions.append((QPointF(x, cy), QPointF(x, y_dim - _OVERSHOOT_PX)))
    dims.dimension(QPointF(cx - r_b, y_dim), QPointF(cx + r_b, y_dim), 1.0, 0.0)
    text = f"{d_b:g} mm"
    w, h = dims.text_size(text)
    dims.texts.append((QRectF(cx - w / 2.0, y_dim - _TEXT_GAP_PX - h, w, h), text))

    # the pipe distance as it is measured: between the pipe centres, or between the facing
    # pipe walls for a clear distance
    text = f"{dist:g} mm"
    w, h = dims.text_size(text)
    wall = r_p if code.startswith("clear") else 0.0
    if layout != "1U" and code.endswith("opposite"):
        # opposite pipes of a Double-U: along the diagonal from the lower-left to the
        # upper-right pipe (across the borehole axis); the value at the end of a leader that
        # continues the line beyond the lower-left pipe out of the borehole
        ux, uy = 1.0 / _SQRT2, -1.0 / _SQRT2
        reach = max(0.0, r_c - wall)
        a = QPointF(cx - ux * reach, cy - uy * reach)
        b = QPointF(cx + ux * reach, cy + uy * reach)
        dims.dimension(a, b, ux, uy)
        out = r_b + _GAP_PX
        while True:  # the value clear of the borehole
            end = QPointF(cx - ux * out, cy - uy * out)
            rect = QRectF(end.x() - _SHOULDER_PX - _TEXT_GAP_PX - w, end.y() - h / 2.0, w, h)
            if _distance_to_rect(cx, cy, rect) >= r_b + _TEXT_GAP_PX or out > 3.0 * r_b + 100.0:
                break
            out += 2.0
        dims.lines.append((a, end))
        dims.lines.append((end, QPointF(end.x() - _SHOULDER_PX, end.y())))
        dims.texts.append((rect, text))
    else:
        # along the lower row (the two pipes of a Single-U, two adjacent Double-U pipes):
        # extension lines down from the measured points, the dimension line below the
        # borehole, the value under the line
        half = r_c if layout == "1U" else r_c / _SQRT2
        y_row = cy if layout == "1U" else cy + r_c / _SQRT2
        x_m = max(0.0, half - wall)
        y_dim = cy + r_b + _GAP_PX
        a, b = QPointF(cx - x_m, y_dim), QPointF(cx + x_m, y_dim)
        for point in (a, b):
            dims.extensions.append(
                (QPointF(point.x(), y_row), QPointF(point.x(), y_dim + _OVERSHOOT_PX))
            )
        dims.dimension(a, b, 1.0, 0.0)
        dims.texts.append((QRectF(cx - w / 2.0, y_dim + _TEXT_GAP_PX, w, h), text))
    return dims


def draw_cross_section(painter, width, height, d_p, dist, d_b, layout, definition=None):
    """Paint the borehole cross section into ``painter`` (a widget or an image of
    ``width`` × ``height`` px): the grout, the pipes (blue inlets, red outlets), the
    borehole diameter and one dimension of the pipe distance as it is measured.

    Lengths in mm; 1 px = 1 mm, scaled down until the borehole with its dimensions fits
    the canvas (the borehole stays in its middle).  ``layout``: "1U", "2U-adjacent" or
    "2U-diagonal" (see :func:`pipe_centres`); ``definition``: how ``dist`` is measured
    (None: the legacy meaning of the type).
    The dimensions are drawn as in a technical drawing (extension lines, dimension lines
    with arrowheads, the values clear of the lines and of the borehole): the diameter above
    the borehole; the pipe distance labelled with the entered value, between the pipe
    centres or, for a clear distance, between the facing pipe walls: adjacent pipes along
    the lower row (below the borehole), opposite pipes of a Double-U along the diagonal from
    the lower-left to the upper-right pipe (the value at the end of a leader at the lower
    left).
    """
    d_p = max(1.0, float(d_p))
    d_b = max(1.0, float(d_b))
    dist = max(0.0, float(dist))
    layout = _layout(layout)
    code = pipe_spacing.normalize(definition, _bhe_type(layout))

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    cx = width / 2.0
    cy = height / 2.0
    metrics = painter.fontMetrics()
    geometry = pipe_centres(d_p, dist, layout, code)
    r_c_mm = math.hypot(geometry[0][0], geometry[0][1])

    # 1 px = 1 mm; smaller while the borehole, the pipes or a dimension leave the canvas
    scale = min(1.0, max(1.0, min(width, height) - 40) / d_b)
    for _ in range(60):
        r_b_px = (d_b / 2.0) * scale
        r_p_px = (d_p / 2.0) * scale
        dims = _dimensions(
            metrics, cx, cy, r_b_px, r_p_px, r_c_mm * scale, layout, code, d_b, dist
        )
        left, top, right, bottom = dims.bounds()
        reach = max([r_b_px] + [math.hypot(x, y) * scale + r_p_px for x, y, _i in geometry])
        left, top = min(left, cx - reach), min(top, cy - reach)
        right, bottom = max(right, cx + reach), max(bottom, cy + reach)
        if (
            left >= _EDGE_PX
            and top >= _EDGE_PX
            and right <= width - _EDGE_PX
            and bottom <= height - _EDGE_PX
        ):
            break
        scale *= 0.96

    # 1. The borehole (grout)
    painter.setPen(QPen(Qt.GlobalColor.black, 2))
    painter.setBrush(QBrush(QColor("#C89E19")))
    painter.drawEllipse(QPointF(cx, cy), r_b_px, r_b_px)

    # 2. The pipes
    inlet = QBrush(QColor("#4285F4"))
    outlet = QBrush(QColor("#FF5252"))
    for x, y, is_inlet in geometry:
        painter.setBrush(inlet if is_inlet else outlet)
        painter.drawEllipse(QPointF(cx + x * scale, cy + y * scale), r_p_px, r_p_px)

    # 3. The dimensions
    dims.paint(painter)
    painter.restore()


class BHECrossSectionWidget(QWidget):
    """Custom widget to draw an adaptive borehole and U-tube cross section."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(250, 250)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

        # Default dimensions in mm
        self.d_b = 152.0  # Bohrlochdurchmesser
        self.d_p = 32.0  # Außendurchmesser (Pipes)
        self.dist = 70.0  # the pipe distance as entered ("Mittenabstand U-Rohr")
        self.pipe_layout = "2U-adjacent"
        self.definition = None  # how dist is measured; None: the legacy meaning

    def update_dimensions(self, d_p, dist, d_b, layout="2U-adjacent", definition=None):
        """Updates the internal dimensions and triggers a repaint.

        ``layout``: "1U" (two pipes), "2U-adjacent" (four pipes, the two inlets
        next to each other) or "2U-diagonal" (the two inlets opposite each
        other); anything else draws "2U-adjacent".  ``definition``: how ``dist``
        is measured (a code of :mod:`gui.core.pipe_spacing`); None draws it with
        the legacy meaning of the type, as before batch T2.
        """
        self.d_p = max(1.0, float(d_p))
        self.dist = max(0.0, float(dist))
        self.d_b = max(1.0, float(d_b))
        self.pipe_layout = _layout(layout)
        self.definition = definition
        self.update()

    def pipe_centre_radius(self) -> float:
        """The distance of the drawn pipe centres from the borehole axis [mm]."""
        return max(
            0.0,
            pipe_spacing.centre_radius(
                self.dist, self.definition, self.d_p, _bhe_type(self.pipe_layout)
            ),
        )

    def paintEvent(self, event):
        """Paint this widget."""
        painter = QPainter(self)
        draw_cross_section(
            painter,
            self.width(),
            self.height(),
            self.d_p,
            self.dist,
            self.d_b,
            self.pipe_layout,
            self.definition,
        )
        painter.end()
