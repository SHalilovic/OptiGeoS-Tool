# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The import buttons of the demand window: a document icon and a text, styled as a link."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QPushButton

from gui.core.i18n import bind
from gui.widgets.icons import icon


def create_import_button(owner, text: str, callback=None) -> QPushButton:
    """A button that shows ``text`` in the current language and calls ``callback``.

    ``text`` is an English source string, translated in the context of ``owner``
    (``bind``), so ``scripts/translations.py`` reads argument 1 like the text of
    ``make_field_label``.
    """
    button = QPushButton()
    bind(owner, button, text)

    button.setObjectName("linkButton")
    button.setIcon(icon("document", "#3E6313", 16))
    button.setIconSize(QSize(16, 16))
    button.setCursor(Qt.CursorShape.PointingHandCursor)

    if callback:
        button.clicked.connect(callback)

    return button
