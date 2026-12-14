# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The outlines of the two report documents (batch T2): "Bericht" and "Kurzbericht".

Both follow the project partner's outlines (``Struktur_Bericht_…`` / ``Struktur_Kurzbericht_…``): the
chapter titles are his headings without their numbers, the numbers are given when a
document is written (:mod:`gui.core.report_document`; an unticked optional chapter is left
out and the rest renumbered).  Each chapter has its tables, figures and annexes as
children (``parent``).  The keys are frozen: the project stores the ticked ones
(``project["report"]["parts"]``, :func:`gui.core.project.report_settings`).

``title_de`` is the German text of the document (a chapter's heading, a figure's or a
table's caption), ``title_en`` the English one (batch T3: the report language,
:mod:`gui.core.report_lang`; :func:`title` picks one); ``label`` is the English name in the
report window, translated with the context "ReportOutline" (to the German titles).
Qt-free apart from ``QT_TRANSLATE_NOOP``.
"""

from __future__ import annotations

from typing import NamedTuple, Optional

from PySide6.QtCore import QT_TRANSLATE_NOOP

BERICHT = "bericht"
KURZBERICHT = "kurzbericht"
#: the two documents, in the order of the report window's buttons
DOCUMENTS = (BERICHT, KURZBERICHT)
DEFAULT_DOCUMENT = BERICHT
#: the documents' titles (German, as the project partner's outlines)
DOCUMENT_TITLES = {
    BERICHT: "Bericht zur geothermischen Dimensionierung",
    KURZBERICHT: "Kurzbericht zur geothermischen Dimensionierung",
}
#: the documents' titles in English
DOCUMENT_TITLES_EN = {
    BERICHT: "Report on the geothermal design",
    KURZBERICHT: "Short report on the geothermal design",
}
#: the name of each document in a file name: <project>_<name>_<date>
FILE_LABELS = {BERICHT: "Bericht", KURZBERICHT: "Kurzbericht"}
FILE_LABELS_EN = {BERICHT: "Report", KURZBERICHT: "Short_report"}
#: the kinds of an item
KINDS = ("chapter", "table", "figure", "annex")


class Item(NamedTuple):
    """One part of a document: a chapter (``parent`` None) or a table, figure or annex
    of a chapter.  ``number``: the project partner's chapter number (None: a chapter without one, and
    every child); ``required``: always written (the window locks it); ``default``:
    ticked in a document that was not changed yet; ``title_en``: the English title."""

    key: str
    document: str
    kind: str
    parent: Optional[str]
    number: Optional[int]
    title_de: str
    label: str
    required: bool
    default: bool
    title_en: str = ""


def _item(key, document, kind, parent, number, title_de, label, required, default, title_en=""):
    return Item(key, document, kind, parent, number, title_de, label, required, default, title_en)


B, K = BERICHT, KURZBERICHT
# fmt: off
_ITEMS = (
    _item("b1_summary", B, "chapter", None, 1, "Zusammenfassung und Dimensionierungsergebnis",
          QT_TRANSLATE_NOOP("ReportOutline", "Summary and design result"), True, True,
          "Summary and design result"),
    _item("b1_result", B, "table", "b1_summary", None, "Ergebnisblock",
          QT_TRANSLATE_NOOP("ReportOutline", "Result block"), True, True,
          "Result block"),
    _item("b1_site_small", B, "figure", "b1_summary", None,
          "Lageplanausschnitt der Vorzugsvariante",
          QT_TRANSLATE_NOOP("ReportOutline", "Site plan detail of the recommended variant"), False, True,
          "Site plan detail of the recommended variant"),
    _item("b2_basis", B, "chapter", None, 2, "Aufgabenstellung und Projektgrundlagen",
          QT_TRANSLATE_NOOP("ReportOutline", "Task and project basis"), False, True,
          "Task and project basis"),
    _item("b2_documents", B, "table", "b2_basis", None,
          "Unterlagenverzeichnis und Status der Eingangsdaten",
          QT_TRANSLATE_NOOP("ReportOutline", "List of documents and status of the inputs"), False, True,
          "List of documents and status of the input data"),
    _item("b3_site", B, "chapter", None, 3, "Standort und Anlagenkonzept",
          QT_TRANSLATE_NOOP("ReportOutline", "Site and system concept"), False, True,
          "Site and system concept"),
    _item("b3_site_plan", B, "figure", "b3_site", None,
          "Sondenfeldplan mit Sonden-IDs, Grenzen und Abständen",
          QT_TRANSLATE_NOOP("ReportOutline", "BHE field plan with IDs, boundaries and distances"), False, True,
          "BHE field plan with BHE IDs, boundaries and distances"),
    _item("b3_overview_map", B, "figure", "b3_site", None, "Übersichtskarte (OpenStreetMap)",
          QT_TRANSLATE_NOOP("ReportOutline", "Overview map (OpenStreetMap)"), False, False,
          "Overview map (OpenStreetMap)"),
    _item("b4_system", B, "chapter", None, 4, "Technische Systembeschreibung",
          QT_TRANSLATE_NOOP("ReportOutline", "Technical system description"), False, True,
          "Technical system description"),
    _item("b4_cross_section", B, "figure", "b4_system", None, "Sondenquerschnitt",
          QT_TRANSLATE_NOOP("ReportOutline", "BHE cross section"), False, True,
          "BHE cross section"),
    _item("b5_geology", B, "chapter", None, 5, "Geologische und geothermische Grundlagen",
          QT_TRANSLATE_NOOP("ReportOutline", "Geological and geothermal basis"), True, True,
          "Geological and geothermal basis"),
    _item("b5_profile", B, "figure", "b5_geology", None, "Geologisches Profil",
          QT_TRANSLATE_NOOP("ReportOutline", "Geological profile"), False, False,
          "Geological profile"),
    _item("b6_loads", B, "chapter", None, 6, "Haustechnische Randbedingungen",
          QT_TRANSLATE_NOOP("ReportOutline", "Building services boundary conditions"), True, True,
          "Building services boundary conditions"),
    _item("b6_monthly", B, "figure", "b6_loads", None,
          "Monatlicher Wärmeentzug und Wärmeeintrag (Erdreich), Januar bis Dezember",
          QT_TRANSLATE_NOOP("ReportOutline", "Monthly heat extraction and injection"), False, True,
          "Monthly heat extraction and injection (ground), January to December"),
    _item("b7_method", B, "chapter", None, 7, "Berechnungs- und Dimensionierungsmethodik",
          QT_TRANSLATE_NOOP("ReportOutline", "Calculation and design method"), True, True,
          "Calculation and design method"),
    _item("b7_chain", B, "figure", "b7_method", None, "Berechnungskette",
          QT_TRANSLATE_NOOP("ReportOutline", "Calculation chain"), False, False,
          "Calculation chain"),
    _item("b8_variants", B, "chapter", None, 8, "Untersuchte Varianten",
          QT_TRANSLATE_NOOP("ReportOutline", "Variants examined"), False, True,
          "Variants examined"),
    _item("b8_geometry", B, "figure", "b8_variants", None, "Modellgeometrie der Varianten",
          QT_TRANSLATE_NOOP("ReportOutline", "Model geometry of the variants"), False, False,
          "Model geometry of the variants"),
    _item("b9_results", B, "chapter", None, 9, "Simulationsergebnisse und Bewertung",
          QT_TRANSLATE_NOOP("ReportOutline", "Simulation results and evaluation"), True, True,
          "Simulation results and evaluation"),
    _item("b9_fluid", B, "figure", "b9_results", None,
          "Fluidtemperaturen über den Simulationszeitraum mit Grund- und Spitzenlast "
          "und Grenzwerten",
          QT_TRANSLATE_NOOP("ReportOutline", "Fluid temperatures over the simulation period"), True, True,
          "Fluid temperatures over the simulation period with base and peak load and limits"),
    _item("b9_fluid_year", B, "figure", "b9_results", None,
          "Fluidtemperaturen im letzten Betriebsjahr",
          QT_TRANSLATE_NOOP("ReportOutline", "Fluid temperatures in the last operating year"), False, True,
          "Fluid temperatures in the last operating year"),
    _item("b9_soil_map", B, "figure", "b9_results", None,
          "Untergrundtemperatur am Ende des Betriebs",
          QT_TRANSLATE_NOOP("ReportOutline", "Ground temperature map"), False, True,
          "Ground temperature at the end of operation"),
    _item("b10_preferred", B, "chapter", None, 10, "Vorzugsvariante und Anlagenplanung",
          QT_TRANSLATE_NOOP("ReportOutline", "Recommended variant and system planning"), True, True,
          "Recommended variant and system planning"),
    _item("b10_final_plan", B, "figure", "b10_preferred", None,
          "Finaler Lageplan mit Sonden-IDs, Tiefen und Abständen",
          QT_TRANSLATE_NOOP("ReportOutline", "Final site plan with IDs, depths and distances"), False, True,
          "Final site plan with BHE IDs, depths and distances"),
    _item("b11_conclusion", B, "chapter", None, 11,
          "Fazit, Gültigkeitsbedingungen und weitere Planung",
          QT_TRANSLATE_NOOP("ReportOutline", "Conclusion, validity conditions and further planning"), True, True,
          "Conclusion, validity conditions and further planning"),
    _item("b_annex", B, "chapter", None, None, "Anlagen",
          QT_TRANSLATE_NOOP("ReportOutline", "Annexes"), False, True,
          "Annexes"),
    _item("a_site_plan", B, "annex", "b_annex", None, "Lageplan",
          QT_TRANSLATE_NOOP("ReportOutline", "Site plan (full page)"), False, False,
          "Site plan"),
    _item("a_coords", B, "annex", "b_annex", None, "Sondenkoordinaten",
          QT_TRANSLATE_NOOP("ReportOutline", "BHE coordinates"), False, True,
          "BHE coordinates"),
    _item("a_inputs", B, "annex", "b_annex", None, "Eingangsdaten im Überblick",
          QT_TRANSLATE_NOOP("ReportOutline", "Inputs at a glance"), False, True,
          "Input data at a glance"),
    _item("a_simparams", B, "annex", "b_annex", None, "Simulationsparameter",
          QT_TRANSLATE_NOOP("ReportOutline", "Simulation parameters"), False, True,
          "Simulation parameters"),
    _item("a_monthly", B, "annex", "b_annex", None, "Monatswerte und Spitzenlasten",
          QT_TRANSLATE_NOOP("ReportOutline", "Monthly values and peak loads"), False, True,
          "Monthly values and peak loads"),
    _item("a_protocol", B, "annex", "b_annex", None, "Berechnungsprotokoll der Vorzugsvariante",
          QT_TRANSLATE_NOOP("ReportOutline", "Calculation record of the recommended variant"), False, False,
          "Calculation record of the recommended variant"),
    _item("a_photos", B, "annex", "b_annex", None, "Fotodokumentation und Pläne",
          QT_TRANSLATE_NOOP("ReportOutline", "Photos and plans"), False, True,
          "Photo documentation and plans"),
    _item("k1_result", K, "chapter", None, 1, "Aufgabenstellung und Dimensionierungsergebnis",
          QT_TRANSLATE_NOOP("ReportOutline", "Task and design result"), True, True,
          "Task and design result"),
    _item("k1_table", K, "table", "k1_result", None, "Dimensionierungsergebnis",
          QT_TRANSLATE_NOOP("ReportOutline", "Design result"), True, True,
          "Design result"),
    _item("k1_site_plan", K, "figure", "k1_result", None,
          "Kompakter Lageplan des empfohlenen Sondenfeldes",
          QT_TRANSLATE_NOOP("ReportOutline", "Compact site plan of the recommended BHE field"), False, True,
          "Compact site plan of the recommended BHE field"),
    _item("k2_basis", K, "chapter", None, 2, "Berechnungsgrundlagen",
          QT_TRANSLATE_NOOP("ReportOutline", "Calculation basis"), True, True,
          "Calculation basis"),
    _item("k2_monthly", K, "figure", "k2_basis", None, "Monatliches Lastdiagramm (Erdreich)",
          QT_TRANSLATE_NOOP("ReportOutline", "Monthly load chart"), False, True,
          "Monthly load chart (ground)"),
    _item("k3_method", K, "chapter", None, 3, "Berechnungsmethodik und Bewertungskriterien",
          QT_TRANSLATE_NOOP("ReportOutline", "Method and assessment criteria"), True, True,
          "Calculation method and assessment criteria"),
    _item("k3_chain", K, "figure", "k3_method", None, "Methodenschema",
          QT_TRANSLATE_NOOP("ReportOutline", "Method diagram"), False, False,
          "Method diagram"),
    _item("k4_results", K, "chapter", None, 4, "Simulationsergebnisse",
          QT_TRANSLATE_NOOP("ReportOutline", "Simulation results"), True, True,
          "Simulation results"),
    _item("k4_variants", K, "table", "k4_results", None, "Variantenvergleich",
          QT_TRANSLATE_NOOP("ReportOutline", "Comparison of variants"), False, False,
          "Comparison of variants"),
    _item("k4_fluid", K, "figure", "k4_results", None,
          "Langfristiger Verlauf der Fluidtemperaturen mit Grundlast, Spitzenlast und Grenzwerten",
          QT_TRANSLATE_NOOP("ReportOutline", "Long-term fluid temperatures"), True, True,
          "Long-term fluid temperatures with base load, peak load and limits"),
    _item("k5_recommendation", K, "chapter", None, 5,
          "Empfehlung, Gültigkeitsbedingungen und Hinweise",
          QT_TRANSLATE_NOOP("ReportOutline", "Recommendation, validity conditions and notes"), True, True,
          "Recommendation, validity conditions and notes"),
    _item("k6_release", K, "chapter", None, None, "Freigabe und optionale Anlagen",
          QT_TRANSLATE_NOOP("ReportOutline", "Release and optional annexes"), True, True,
          "Release and optional annexes"),
    _item("ka_site_large", K, "annex", "k6_release", None, "Lageplan (groß)",
          QT_TRANSLATE_NOOP("ReportOutline", "Larger site plan"), False, False,
          "Site plan (large)"),
    _item("ka_results", K, "annex", "k6_release", None, "Detaillierte Ergebnistabelle",
          QT_TRANSLATE_NOOP("ReportOutline", "Detailed result table"), False, False,
          "Detailed result table"),
    _item("ka_sources", K, "annex", "k6_release", None, "Quellenverzeichnis",
          QT_TRANSLATE_NOOP("ReportOutline", "List of sources"), False, False,
          "List of sources"),
)
# fmt: on
del B, K

_BY_KEY = {entry.key: entry for entry in _ITEMS}


def _document(document) -> str:
    """``document`` when it is one of :data:`DOCUMENTS`, else :data:`DEFAULT_DOCUMENT`."""
    return document if document in DOCUMENTS else DEFAULT_DOCUMENT


def items(document) -> list:
    """Every :class:`Item` of ``document`` in outline order (a chapter, then its children)."""
    document = _document(document)
    return [entry for entry in _ITEMS if entry.document == document]


def item(key) -> Optional[Item]:
    """The :class:`Item` of ``key`` (None for an unknown key)."""
    return _BY_KEY.get(str(key)) if key is not None else None


def chapters(document) -> list:
    """The chapters of ``document`` in order."""
    return [entry for entry in items(document) if entry.parent is None]


def children(key) -> list:
    """The tables, figures and annexes of chapter ``key`` in order."""
    return [entry for entry in _ITEMS if entry.parent == key]


def default_parts(document) -> list:
    """The keys a document has before the user changes it: every required item and every
    item ticked by default, in outline order."""
    return [entry.key for entry in items(document) if entry.required or entry.default]


def required_keys(document) -> set:
    """The keys of ``document`` that are always written."""
    return {entry.key for entry in items(document) if entry.required}


def _language(lang) -> str:
    """``lang`` ("de" / "en"; None: the report language active, ``report_lang.code``)."""
    if lang is None:
        from gui.core import report_lang  # Qt-free; imported here to keep this module light

        return report_lang.code()
    return "en" if str(lang).lower().startswith("en") else "de"


def title(entry, lang=None) -> str:
    """The title of ``entry`` (an :class:`Item` or its key) in ``lang`` ("de" / "en"; None:
    the active report language); the German one when there is no English one; "" for an
    unknown key."""
    if not isinstance(entry, Item):
        entry = item(entry)
    if entry is None:
        return ""
    if _language(lang) == "en" and entry.title_en:
        return entry.title_en
    return entry.title_de


def document_title(document, lang=None) -> str:
    """The title of ``document`` in ``lang`` (None: the active report language)."""
    titles = DOCUMENT_TITLES_EN if _language(lang) == "en" else DOCUMENT_TITLES
    return titles[_document(document)]


def file_label(document, lang=None) -> str:
    """The name of ``document`` in a file name: "Bericht" / "Kurzbericht" in German,
    "Report" / "Short_report" in English (None: the active report language)."""
    labels = FILE_LABELS_EN if _language(lang) == "en" else FILE_LABELS
    return labels[_document(document)]


def normalize_parts(document, keys) -> list:
    """The parts of ``document`` to write: the known keys of ``keys`` that belong to it, in
    outline order, every required key added; a table, figure or annex whose chapter is not
    ticked is dropped.  ``keys`` None: :func:`default_parts`."""
    if keys is None:
        return default_parts(document)
    wanted = {str(key) for key in keys}
    wanted |= required_keys(document)
    out = []
    for entry in items(document):
        if entry.key not in wanted:
            continue
        if entry.parent is not None and entry.parent not in wanted:
            continue
        out.append(entry.key)
    return out


__all__ = [
    "BERICHT",
    "KURZBERICHT",
    "DOCUMENTS",
    "DEFAULT_DOCUMENT",
    "DOCUMENT_TITLES",
    "DOCUMENT_TITLES_EN",
    "FILE_LABELS",
    "FILE_LABELS_EN",
    "KINDS",
    "Item",
    "items",
    "item",
    "chapters",
    "children",
    "default_parts",
    "required_keys",
    "normalize_parts",
    "title",
    "document_title",
    "file_label",
]
