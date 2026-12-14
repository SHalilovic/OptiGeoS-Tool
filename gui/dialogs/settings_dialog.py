# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Einstellungen (global settings) — mockup 16 of GUI_Anforderungen_V0.1.

The language of the interface (a report starts in it; each project's report can choose its
own in the report window) and the text size (100 / 115 / 130 % of the default text,
``gui.style.loader.TEXT_SIZES``).  A new text size applies at once to the open windows
(:func:`gui.style.live.change_text_size`, batch T3) once the dialog has closed.  The app
has one unit system (SI) and one theme (light), so there is nothing to choose for them
(``gui.core.settings.UNITS`` / ``THEME``).  The project location is owned by the project
(Neues Projekt / Projekt Details), not by this dialog; saving leaves ``project_lat`` /
``project_lon`` untouched.  Same card layout as the New-project dialog.
"""

from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QComboBox, QSizePolicy, QVBoxLayout, QWidget
from PySide6.QtCore import Signal, QCoreApplication, QTimer
from gui.core import settings
from gui.widgets.controls import form_section, make_vscroll
from gui.widgets.dialog_card import CardDialog
from gui.core.i18n import apply_language, normalize
from gui.style import TEXT_SIZES
from gui.style.live import change_text_size


class SettingsDialog(CardDialog):
    """The global settings: language of the interface and text size."""

    settings_saved = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(
            parent, title="Settings", glyph="gear", size=(560, 480), min_size=(420, 300)
        )

        s = settings.load()
        self.set_body(self._build_body(s))
        self.set_footer(
            self.build_footer(
                self.tr("Cancel"), self.tr("Save"), self.save_and_close, primary_glyph="save"
            )
        )

        self.fit()
        self.retranslateUi()
        QCoreApplication.processEvents()

    def _build_body(self, s):
        body = QWidget()
        body.setObjectName("dialogBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 18, 24, 14)
        layout.setSpacing(16)

        # layout.addWidget(self._weather_section(s))
        layout.addWidget(self._language_section(s))
        layout.addWidget(self._text_size_section())
        layout.addStretch()

        scroll = make_vscroll()
        scroll.setObjectName("dialogScroll")
        scroll.setWidget(body)
        return scroll

    def _weather_section(self, s):
        section = form_section(
            "Wetterdaten", "Klimadaten für den Projektstandort beim Rechnen abrufen."
        )
        self.chk_weather = QCheckBox("Wetterdaten abrufen")
        self.chk_weather.setObjectName("formCheck")
        self.chk_weather.setChecked(bool(s.get("weather_enabled", False)))
        section.layout().addWidget(self.chk_weather)
        return section

    def _language_section(self, s):
        section = form_section(self.tr("Language"), self._language_hint())
        self.language_section = section
        section.hint_label.setWordWrap(True)

        # the languages with a translation (i18n.SUPPORTED); another stored code shows
        # as English, the language the app runs in for it, and is saved as such
        self._lang_codes = ["de", "en"]
        self.cb_lang = self._combo(["Deutsch", "English"])
        self.cb_lang.setCurrentIndex(self._lang_codes.index(normalize(s.get("language"))))

        self.cb_lang.setAccessibleName(self.tr("Language"))
        section.layout().addWidget(self.cb_lang)
        return section

    def _text_size_section(self):
        section = form_section(self.tr("Text size"), self._text_size_hint())
        self.text_size_section = section
        section.hint_label.setWordWrap(True)
        self.cb_text_size = self._combo(self._text_size_items())
        # the stored size: the one in use (a change applies at once, save_and_close)
        self.cb_text_size.setCurrentIndex(TEXT_SIZES.index(settings.text_size()))
        self.cb_text_size.setAccessibleName(self.tr("Text size"))
        section.layout().addWidget(self.cb_text_size)
        return section

    def _text_size_items(self):
        return [
            self.tr("%1 % (default)").replace("%1", str(size))
            if size == TEXT_SIZES[0]
            else self.tr("%1 %").replace("%1", str(size))
            for size in TEXT_SIZES
        ]

    def _language_hint(self):
        return self.tr("Language of the interface. A report starts in this language; each project's report can choose its own in the report window.")

    def _text_size_hint(self):
        return self.tr("Size of the text in all windows.")

    @staticmethod
    def _combo(items):
        combo = QComboBox()
        combo.setObjectName("formSelect")
        combo.addItems(items)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return combo

    def retranslateUi(self):
        """Update the settings title."""
        self._heading.setText(self.tr("Settings"))
        self.setWindowTitle(self.tr("OptiGeoS - Settings"))
        self.btn_cancel.setText(self.tr("Cancel"))
        self.btn_primary.setText(self.tr("Save"))
        self.language_section.title_label.setText(self.tr("Language"))
        self.language_section.hint_label.setText(self._language_hint())
        self.cb_lang.setAccessibleName(self.tr("Language"))
        self.text_size_section.title_label.setText(self.tr("Text size"))
        self.text_size_section.hint_label.setText(self._text_size_hint())
        current = self.cb_text_size.currentIndex()
        for row, text in enumerate(self._text_size_items()):
            self.cb_text_size.setItemText(row, text)
        self.cb_text_size.setCurrentIndex(current)
        self.cb_text_size.setAccessibleName(self.tr("Text size"))

    def save_and_close(self):
        # project_lat / project_lon belong to the project file and stay as-is.
        # The weather section is not on screen; keep the stored flag.
        """Write the settings and close the dialog."""
        if hasattr(self, "chk_weather"):
            weather = self.chk_weather.isChecked()
        else:
            weather = bool(settings.get("weather_enabled"))
        size = TEXT_SIZES[self.cb_text_size.currentIndex()]
        values = {
            "weather_enabled": weather,
            "language": self._lang_codes[self.cb_lang.currentIndex()],
            # the text size of every start (main.py) and, from now on, of the open windows
            "text_size": size,
        }
        saved = settings.save(values)

        apply_language(values["language"])
        self.settings_saved.emit(saved)
        self.accept()
        # once this dialog has closed: the open windows are styled again at the new size
        # (nothing happens when the size is the one in use)
        QTimer.singleShot(0, lambda: change_text_size(size))
