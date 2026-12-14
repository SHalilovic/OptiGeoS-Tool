# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import QLabel, QSizePolicy

from gui.core.ui_utils import project_meta
from gui.style import set_scaled_style
from gui.style.colors import C
from gui.widgets.icons import icon_pixmap

#: the amber of the dot on Save project while the project is not saved (batch P1, PE-14c)
_UNSAVED_DOT = "#F59E0B"


def _tr(text: str) -> str:
    return QCoreApplication.translate("ProjectHeader", text)


def make_unsaved_badge() -> QLabel:
    """The amber "Not saved" badge next to the project's "Active" badge (batch P1,
    PE-14c); hidden until :func:`show_unsaved` shows it."""
    badge = QLabel(_tr("Not saved"))
    badge.setObjectName("unsavedBadge")
    badge.hide()
    return badge


def save_icon(dirty: bool, size: int = 18) -> QIcon:
    """The icon of Save project: the brand save glyph, with an amber dot in its top right
    corner while the project has changes its file does not hold (``dirty``)."""
    pixmap = icon_pixmap("save", C["brand"], size)
    if dirty:
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # a painter on the oversampled pixmap (icon_pixmap) paints in its logical units
        # (its device pixel ratio): the dot is placed in those, not in pixels
        width = pixmap.deviceIndependentSize().width()
        scale = width / size
        radius = 3.6 * scale
        centre_x, centre_y = width - radius - 0.6 * scale, radius + 0.6 * scale
        painter.setPen(QPen(QColor("#FFFFFF"), 1.2 * scale))
        painter.setBrush(QColor(_UNSAVED_DOT))
        painter.drawEllipse(QRectF(centre_x - radius, centre_y - radius, 2 * radius, 2 * radius))
        painter.end()
    return QIcon(pixmap)


def show_unsaved(badge, button, unsaved: bool, *, never_saved: bool = False) -> None:
    """Show (``unsaved``) or hide the "Not saved" ``badge`` and mark the Save project
    ``button`` (QSS property ``dirty``, the amber dot of :func:`save_icon`).
    ``never_saved``: the project has no file yet (another tool tip)."""
    if badge is not None:
        if not unsaved:
            tip = ""
        elif never_saved:
            tip = _tr("This project has not been saved to a file yet. Save project (Ctrl+S) writes it.")
        else:
            tip = _tr("The project has changes that are not saved in its file. Save project (Ctrl+S) writes them.")
        badge.setText(_tr("Not saved"))
        badge.setToolTip(tip)
        badge.setVisible(bool(unsaved))
    if button is not None:
        value = "true" if unsaved else "false"
        if button.property("dirty") != value:
            button.setProperty("dirty", value)
            button.setIcon(save_icon(bool(unsaved)))
            style = button.style()
            style.unpolish(button)
            style.polish(button)
            button.update()


def fill_project_header(grid_layout, widget) -> None:
    """Populate an existing QGridLayout with name / customer / address / number."""
    meta = project_meta(widget)
    title = QLabel(meta.get("name") or "Projekt")
    title.setObjectName("headerText")
    set_scaled_style(title, "font-size: 24px; font-weight: bold; border: none;")
    title.setWordWrap(True)
    title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    customer = QLabel(f"Auftraggeber: {meta.get('customer', '')}")
    address = QLabel(f"Adresse: {meta.get('address', '')}")
    number = QLabel(f"Projektnummer: {meta.get('project_number', '')}")
    for label in (customer, address, number):
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    host = grid_layout.parentWidget()
    if host is not None:
        host._header_grid = grid_layout
        host._header_title = title
        host._header_customer = customer
        host._header_address = address
        host._header_number = number
        host._header_compact = None
        arrange_project_header(host, compact=False)
    else:
        grid_layout.addWidget(title, 0, 0, 1, 3)
        grid_layout.addWidget(customer, 1, 0)
        grid_layout.addWidget(address, 1, 1)
        grid_layout.addWidget(number, 1, 2)


def arrange_project_header(header, compact: bool = False, mode: str | None = None) -> None:
    """Re-flow meta fields. ``compact`` is kept for existing callers.

    Modes:
    - wide: name, then three meta fields on one row
    - medium: name, then Auftraggeber | Adresse, then Projektnummer
    - small: all stacked
    """
    grid = getattr(header, "_header_grid", None)
    title = getattr(header, "_header_title", None)
    if grid is None or title is None:
        return
    if mode is None:
        mode = "small" if compact else "wide"
    if getattr(header, "_header_mode", None) == mode:
        return
    header._header_mode = mode
    header._header_compact = mode == "small"

    widgets = (
        title,
        header._header_customer,
        header._header_address,
        header._header_number,
    )
    for widget in widgets:
        grid.removeWidget(widget)

    for col in range(3):
        grid.setColumnStretch(col, 0)

    if mode == "small":
        grid.addWidget(title, 0, 0)
        grid.addWidget(header._header_customer, 1, 0)
        grid.addWidget(header._header_address, 2, 0)
        grid.addWidget(header._header_number, 3, 0)
        grid.setColumnStretch(0, 1)
    elif mode == "medium":
        grid.addWidget(title, 0, 0, 1, 2)
        grid.addWidget(header._header_customer, 1, 0)
        grid.addWidget(header._header_address, 1, 1)
        grid.addWidget(header._header_number, 2, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
    else:
        grid.addWidget(title, 0, 0, 1, 3)
        grid.addWidget(header._header_customer, 1, 0)
        grid.addWidget(header._header_address, 1, 1)
        grid.addWidget(header._header_number, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
