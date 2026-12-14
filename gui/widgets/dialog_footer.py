# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QSize, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QWidget

from gui.widgets.icons import icon

# the property that marks the Save button of a footer (is_footer_save)
_FOOTER_SAVE = "footerSave"


def _stamp(button, source: str) -> None:
    button.setProperty("i18n", source)
    button.setProperty("i18nCtx", "DialogFooter")
    button.setProperty("i18nHow", "text")
    if source == "Cancel":
        button.setText(QCoreApplication.translate("DialogFooter", "Cancel"))
    elif source == "Save":
        button.setText(QCoreApplication.translate("DialogFooter", "Save"))


def is_footer_save(button) -> bool:
    """``button`` is the Save button of a footer of :func:`add_dialog_footer`."""
    return bool(button is not None and button.property(_FOOTER_SAVE))


def form_page_save(button) -> None:
    """Make the footer's Save ``button`` the Save of a form page (batch P1, V-15, PE-14b):
    no default button (Enter in a field moves on, ``GuardedForm.keyPressEvent``) and a tool
    tip that names Ctrl+S.  A small pop-up keeps Save as its default (Enter = OK)."""
    button.setDefault(False)
    button.setAutoDefault(False)
    button.setToolTip(
        QCoreApplication.translate(
            "DialogFooter", "Store the inputs in the project. Ctrl+S also saves the project file."
        )
    )


def _host_dialog(layout):
    """The dialog ``layout`` is in (None while the layout is in no widget yet)."""
    item = layout
    while item is not None and not isinstance(item, QWidget):
        item = item.parent()
    while item is not None and not isinstance(item, QDialog):
        item = item.parentWidget()
    return item


def _is_form_page(layout) -> bool:
    """``layout`` is in a form page (:class:`gui.widgets.leave_guard.GuardedForm`)."""
    # pylint: disable-next=import-outside-toplevel,cyclic-import  # leave_guard imports us
    from gui.widgets.leave_guard import GuardedForm

    return isinstance(_host_dialog(layout), GuardedForm)


def add_dialog_footer(
    parent_layout,
    on_cancel,
    on_save=None,
    *,
    cancel_text="Cancel",
    save_text="Save",
    extra_leading=None,
    extra_trailing=None,
    margins=(0, 8, 0, 0),
    spacing=None,
):
    """Green primary / white cancel footer used by the restyled dialogs.

    In a small pop-up Save is the default button (Enter = Save).  In a form page (a
    ``GuardedForm`` embedded in the project window) it is not: Enter moves to the next
    field there, and Ctrl+S saves (:func:`form_page_save`; the form page applies it again
    when it is shown, for a footer built before its layout was in the page)."""
    footer = QHBoxLayout()
    footer.setContentsMargins(*margins)
    if spacing is not None:
        footer.setSpacing(spacing)
    for widget, align in extra_leading or ():
        footer.addWidget(widget, 0, align)
    footer.addStretch()

    btn_cancel = QPushButton(cancel_text)
    if cancel_text == "Cancel":
        _stamp(btn_cancel, "Cancel")
    btn_cancel.setObjectName("dialogCancel")
    btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
    btn_cancel.clicked.connect(on_cancel)
    footer.addWidget(btn_cancel)

    btn_save = None
    if on_save is not None:
        btn_save = QPushButton(save_text)
        if save_text == "Save":
            _stamp(btn_save, "Save")
        btn_save.setObjectName("dialogPrimary")
        btn_save.setProperty(_FOOTER_SAVE, True)
        btn_save.setIcon(icon("save", "#FFFFFF", 16))
        btn_save.setIconSize(QSize(16, 16))
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        if _is_form_page(parent_layout):
            form_page_save(btn_save)
        else:
            btn_save.setDefault(True)
        btn_save.clicked.connect(on_save)
        footer.addWidget(btn_save)

    for widget in extra_trailing or ():
        footer.addWidget(widget)

    parent_layout.addLayout(footer)
    return btn_cancel, btn_save
