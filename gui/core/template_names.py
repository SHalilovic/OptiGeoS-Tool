# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shown names of the load templates (demand window and Library window).

The curves supplied with the program (``database.load_templates.SHIPPED``) are
translated in one context, "LoadTemplates", so both windows use the same German
name. A company's own curve keeps the name it was saved with.
"""

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

from database.load_templates import is_shipped

# Literal texts, so that lupdate finds them (database/ is not scanned).
TEMPLATE_TITLES = (
    QT_TRANSLATE_NOOP("LoadTemplates", "Residential building"),
    QT_TRANSLATE_NOOP("LoadTemplates", "Office building"),
    QT_TRANSLATE_NOOP("LoadTemplates", "School"),
)


def template_title(name) -> str:
    """The curve name as shown: a supplied name translated, an own name as stored."""
    text = str(name or "")
    if is_shipped(text):
        return QCoreApplication.translate("LoadTemplates", text)
    return text
