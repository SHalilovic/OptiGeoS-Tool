# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared Zurück / title / Projekt-Details chrome. Look and slots stay as they are."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gui.style import fit_height
from gui.widgets.icons import icon
from gui.dialogs.new_project_dialog import NewProjectDialog
from gui.dialogs.project_details_view import ProjectDetailsView


def tr_page(text: str) -> str:
    """Translate a page-chrome string."""
    return QCoreApplication.translate("PageChrome", text)


def make_back_pill(on_back) -> QPushButton:
    """Return the Back button used at the top of a page."""
    button = QPushButton(QCoreApplication.translate("PageChrome", "Back"))
    button.setObjectName("backPill")
    button.setIcon(icon("arrow-left", "#0F172A", 18))
    button.setIconSize(QSize(18, 18))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    fit_height(button, 36)  # grows with the chosen text size (also live)
    button.clicked.connect(on_back)
    return button


def make_details_button(on_details, *, editable: bool = False) -> QPushButton:
    """Return the Project details button.

    ``editable``: the button of the project window, which changes the details (pencil
    icon); every other window only shows them (info icon, :func:`open_project_details`).
    The dynamic property ``detailsEditable`` keeps the kind for
    :func:`retranslate_details_button`.
    """
    button = QPushButton()
    button.setObjectName("detailsButton")
    button.setProperty("detailsEditable", bool(editable))
    button.setIcon(icon("pencil" if editable else "info", "#3E6313", 18))
    button.setIconSize(QSize(18, 18))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    fit_height(button, 36)  # grows with the chosen text size (also live)
    button.clicked.connect(on_details)
    retranslate_details_button(button)
    return button


def retranslate_details_button(button) -> None:
    """Text and tooltip of a Project details button (its ``detailsEditable`` property)."""
    button.setText(QCoreApplication.translate("PageChrome", "Project details"))
    if button.property("detailsEditable"):
        button.setToolTip(QCoreApplication.translate("PageChrome", "Show and change the project details"))
    else:
        button.setToolTip(QCoreApplication.translate("PageChrome", "Show the project details (they are changed in the project window)"))


def add_back_row(parent_layout, on_back) -> QPushButton:
    """Add the Back button as the first row of a page."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 4)
    button = make_back_pill(on_back)
    row.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
    row.addStretch()
    parent_layout.addLayout(row)
    return button


def add_title_details_row(
    parent_layout,
    title,
    *,
    subtitle=None,
    on_details=None,
    margins=(0, 4, 0, 8),
    heading_name=None,
    translucent=False,
    wrap=False,
    title_name="pageTitle",
    subtitle_name="pageSubtitle",
):
    """Title + optional subtitle + optional Project details (a read-only view). Returns
    widgets."""
    row = QHBoxLayout()
    row.setContentsMargins(*margins)
    row.setSpacing(12)

    heading = QWidget()
    if heading_name:
        heading.setObjectName(heading_name)
    if translucent:
        heading.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        heading.setAutoFillBackground(False)
    column = QVBoxLayout(heading)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(2)
    title_lbl = QLabel(title)
    title_lbl.setObjectName(title_name)
    if wrap:
        title_lbl.setWordWrap(True)
    column.addWidget(title_lbl)
    subtitle_lbl = None
    if subtitle is not None:
        subtitle_lbl = QLabel(subtitle)
        subtitle_lbl.setObjectName(subtitle_name)
        if wrap:
            subtitle_lbl.setWordWrap(True)
        column.addWidget(subtitle_lbl)
    heading.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    row.addWidget(heading, 1)

    details = None
    if on_details is not None:
        details = make_details_button(on_details)
        row.addWidget(details, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
    parent_layout.addLayout(row)
    return heading, title_lbl, subtitle_lbl, details


def open_project_details(widget, *, editable: bool = False) -> None:
    """Open the project details of the window that holds ``widget``.

    Read-only (:class:`ProjectDetailsView`) unless ``editable``: only the project window
    changes them, in the form the project was created with.
    """
    host = widget
    while host is not None and not isinstance(getattr(host, "project", None), dict):
        host = host.parent()
    meta = (host.project.get("meta") if host is not None else {}) or {}
    if not editable:
        view = ProjectDetailsView(widget, meta=meta)
        try:
            view.exec()
        finally:
            # a child of ``widget``: delete the closed window now, not with its parent
            view.deleteLater()
        return
    # the BHE systems of the project: the location window shows them, and a line says when
    # the location is far from them
    context = host.map_context() if hasattr(host, "map_context") else None
    dlg = NewProjectDialog(widget, title="Project details", meta=meta, context=context)
    try:
        chosen = dict(dlg.meta) if dlg.exec() and dlg.meta else None
    finally:
        dlg.deleteLater()
    if chosen and host is not None:
        if hasattr(host, "_apply_project_meta"):
            host._apply_project_meta(chosen)
        else:
            host.project.setdefault("meta", {}).update(chosen)
