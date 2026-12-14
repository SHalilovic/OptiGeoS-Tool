# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The app language: translators, marked widget texts and language-neutral notes.

:func:`apply_language` installs the app's translation (``translations/app_<code>.qm``)
and, for German, Qt's own (``qtbase_de.qm``: the standard buttons of message boxes);
backend texts follow through :func:`backend.i18n.set_translator`.  Run notes are
:class:`backend.i18n.UiText` (batch T3): :func:`note_text` shows one in the language
of the program or in another one (:func:`translator_for`, the report language).
"""
from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import QCoreApplication, QEvent, QLibraryInfo, QObject, QTranslator
from PySide6.QtWidgets import QApplication, QDialog
from backend import i18n as backend_i18n
from gui.core import settings

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_TRANSLATIONS = os.path.join(_PROJECT_ROOT, "translations")
_TRANSLATOR: QTranslator | None = None
# Qt's own translation (standard buttons such as Yes / No / Cancel), German only
_QT_TRANSLATOR: QTranslator | None = None
# translate functions of other languages (notes in the report language), by code
_NOTE_TRANSLATE: dict[str, Callable[[str, str], str]] = {}

SUPPORTED = settings.LANGUAGES
_DIALOG_HOOKED = False


def bind(owner, widget, source: str, how: str = "text"):
    """Remember an English source string and show it in the current language.

    ``lupdate`` sees these through ``scripts/translations.py``, which records
    every ``bind`` / ``_field_label`` / ``_radio`` / ``_card`` literal.
    """
    widget.setProperty("i18n", source)
    widget.setProperty("i18nCtx", owner.metaObject().className())
    widget.setProperty("i18nHow", how)
    _paint(widget)
    return widget


def _paint(widget) -> None:
    source = widget.property("i18n")
    if not isinstance(source, str) or not source:
        return
    text = QCoreApplication.translate(widget.property("i18nCtx"), source)
    how = widget.property("i18nHow") or "text"
    if how == "window":
        widget.setWindowTitle(text)
    elif how == "tooltip":
        widget.setToolTip(text)
    elif how == "placeholder":
        widget.setPlaceholderText(text)
    elif how == "tab":
        index = widget.property("i18nIndex")
        if index is not None:
            widget.setTabText(int(index), text)
    else:
        widget.setText(text)


def retranslate_tree(root) -> None:
    """Update every widget marked with ``bind`` under ``root``."""
    widgets = [root, *root.findChildren(QObject)]
    for widget in widgets:
        if widget.property("i18n"):
            _paint(widget)


def install_language_hooks() -> None:
    """Make every dialog refresh marked text when the language changes."""
    global _DIALOG_HOOKED  # pylint: disable=global-statement  # hooked once per process
    if _DIALOG_HOOKED:
        return
    _DIALOG_HOOKED = True

    original = QDialog.changeEvent

    def changeEvent(self, event):
        """Retranslate a dialog when Qt reports a language change."""
        if event.type() == QEvent.Type.LanguageChange:
            retranslate_tree(self)
            extra = getattr(self, "retranslateUi", None)
            if callable(extra) and type(self).changeEvent is changeEvent:
                extra()
        original(self, event)

    QDialog.changeEvent = changeEvent


def translations_dir() -> str:
    """Return the folder that holds the translation files."""
    return _TRANSLATIONS


def normalize(code: str | None) -> str:
    """Map a settings value to a supported language code (:data:`SUPPORTED`).

    An empty value is the default language (``settings.DEFAULTS["language"]``,
    English); "de..." is German; any other language is English, the source
    language.  ``settings.load`` already stores such a code as English; this
    is the safety net for a value from elsewhere.
    """
    return settings.normalize_language(code)


def qt_translations_dir() -> str:
    """The folder of Qt's own translations (``qtbase_<code>.qm``; "" when unknown)."""
    try:
        return QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    except (AttributeError, RuntimeError):
        return ""


def _install_qt_translation(app, chosen: str) -> None:
    """Qt's own translation of ``chosen`` (German only: the standard buttons of message
    boxes, "Ja" / "Nein" / "Abbrechen"); the previous one is removed first.  A missing
    ``qtbase_<code>.qm`` (a packaged build without it) leaves Qt's English."""
    global _QT_TRANSLATOR  # pylint: disable=global-statement  # the one installed Qt translator
    if _QT_TRANSLATOR is not None:
        app.removeTranslator(_QT_TRANSLATOR)
        _QT_TRANSLATOR = None
    if chosen != "de":
        return
    translator = QTranslator(app)
    if translator.load(f"qtbase_{chosen}", qt_translations_dir()):
        app.installTranslator(translator)
        _QT_TRANSLATOR = translator
    else:
        translator.deleteLater()


def translator_for(lang) -> Callable[[str, str], str]:
    """``translate(context, text)`` of the language ``lang`` ("de" / "en", see
    :func:`normalize`), independent of the language the program shows: English is the
    source text; another language is read once from ``translations/app_<code>.qm`` (a
    missing file gives English).  A text without a translation stays the source."""
    code = normalize(lang)
    if code == "en":
        return backend_i18n.ENGLISH
    translate = _NOTE_TRANSLATE.get(code)
    if translate is None:
        translate = _qm_translate(os.path.join(_TRANSLATIONS, f"app_{code}.qm"))
        _NOTE_TRANSLATE[code] = translate
    return translate


def _qm_translate(path: str) -> Callable[[str, str], str]:
    """``translate(context, text)`` of the translation file ``path`` (English when it
    cannot be read); the translator is kept by the function, not installed."""
    translator = QTranslator()
    if not translator.load(path):
        return backend_i18n.ENGLISH

    def translate(context: str, text: str) -> str:
        return translator.translate(context, text) or text

    return translate


def note_text(note, lang=None) -> str:
    """A run note (a :class:`backend.i18n.UiText`, its stored node or a text) as text in
    ``lang`` ("de" / "en"; None: the language of the program).  A plain text (a note of
    a run saved before batch T3, a message of SciPy) stays as it is."""
    if lang is None:
        return backend_i18n.render(note)
    return backend_i18n.render(note, translator_for(lang))


def apply_language(code: str | None = None) -> str:
    """Install the translator for the chosen language (and Qt's own for German)."""
    global _TRANSLATOR  # pylint: disable=global-statement  # the one installed app translator

    # backend texts (notes, run messages) are translated by the installed translators too
    backend_i18n.set_translator(QCoreApplication.translate)
    app = QApplication.instance()
    if app is None:
        return normalize(code)
    install_language_hooks()

    raw = settings.get("language") if code is None else code
    chosen = normalize(raw if raw else None)
    if _TRANSLATOR is not None:
        app.removeTranslator(_TRANSLATOR)
        _TRANSLATOR = None
    # Qt's translation first: an app text wins where both translate the same text
    _install_qt_translation(app, chosen)

    qm = os.path.join(_TRANSLATIONS, f"app_{chosen}.qm")
    translator = QTranslator(app)
    if chosen != "en" and translator.load(qm):
        app.installTranslator(translator)
        _TRANSLATOR = translator
    # Qt delivers LanguageChange to the application object. Forward it to the
    # open windows so they can retranslate in place.
    change = QEvent(QEvent.Type.LanguageChange)
    for widget in app.topLevelWidgets():
        app.sendEvent(widget, change)
    return chosen
