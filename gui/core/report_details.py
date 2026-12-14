# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Report details (batch T2): what the tool cannot know, entered once for both documents.

Stored in ``project["report"]["details"]`` (display only: no calculation input, not in a
scenario, not in a run's inputs).  The texts appear in the report as entered, in either
report language (:mod:`gui.core.report_document`; they are not translated); an empty one
is a marked gap "[Angaben ergänzen: …]" / "[To be completed: …]" while the status is
"draft" or "checked" and is left out when "released".  The names of the status and of the
gaps are given in German and English (:func:`status_text`, :func:`gap_text`; batch T3).

:func:`set_details` updates only the ``details`` key of ``project["report"]``: the report
window's own keys (``document``, ``parts``, ``recommended``) and the keys of earlier
versions (``template``, ``sections``) stay (C27).
"""

from __future__ import annotations

import copy

#: the report's key in the project (as :data:`gui.core.project.REPORT_KEY`)
REPORT_KEY = "report"
DETAILS_KEY = "details"

STATUSES = ("draft", "checked", "released")
#: the status as the German report writes it
STATUS_DE = {"draft": "Entwurf", "checked": "geprüft", "released": "freigegeben"}
#: the status as the English report writes it
STATUS_EN = {"draft": "Draft", "checked": "Checked", "released": "Released"}

#: the rows of the two tables of the details
DOCUMENT_FIELDS = ("title", "issuer", "date", "use")
OPEN_POINT_FIELDS = ("point", "responsible", "due")

DEFAULTS = {
    "company": "",
    "doc_version": "1.0",
    "doc_date": "",
    "status": "draft",
    "place": "",
    "author": "",
    "checker": "",
    "approver": "",
    "task": "",
    "scope": "",
    "documents": [],
    "site": "",
    "geology": "",
    "building": "",
    "variants": "",
    "recommendation": "",
    "validity": "",
    "open_points": [],
}

#: the texts the report shows as a gap when they are empty, with the parts that show them
#: (in this order); "documents" is a gap only in the Kurzbericht's list of sources (the
#: Bericht's list of documents has the automatic status rows as well)
TEXT_USES = (
    ("company", None),
    ("task", ("b1_summary", "b2_basis", "k1_result")),
    ("scope", ("b2_basis",)),
    ("site", ("b3_site",)),
    ("geology", ("b5_geology",)),
    ("building", ("b6_loads", "k2_basis")),
    ("variants", ("b8_variants",)),
    ("documents", ("ka_sources",)),
)
#: the name of each text in the German gap "[Angaben ergänzen: …]"
GAP_DE = {
    "company": "Firma",
    "task": "Aufgabenstellung",
    "scope": "Untersuchungsumfang, Datenstand und Annahmen",
    "site": "Standort, Gebäudenutzung und Energiekonzept",
    "geology": "Geologie und Hydrogeologie",
    "building": "Herkunft der Heiz-, Warmwasser- und Kühldaten",
    "variants": "Begründung der Varianten",
    "documents": "Unterlagen",
    "recommendation": "Empfehlung",
    "validity": "weitere Gültigkeitsbedingungen",
    "open_points": "offene Punkte",
}
#: the same in the English gap "[To be completed: …]" (as the report details window names
#: its fields)
GAP_EN = {
    "company": "Company",
    "task": "Task",
    "scope": "Scope, data status and assumptions",
    "site": "Site, building use and energy concept",
    "geology": "Geology and hydrogeology",
    "building": "Origin of the heating, hot water and cooling data",
    "variants": "Reason for the variants",
    "documents": "Documents",
    "recommendation": "Recommendation",
    "validity": "further validity conditions",
    "open_points": "open points",
}


def _english(lang) -> bool:
    """``lang`` is English (None: the active report language, ``report_lang.code``)."""
    if lang is None:
        from gui.core import report_lang  # Qt-free; only when no language is given

        lang = report_lang.code()
    return str(lang).lower().startswith("en")


def status_text(status, lang=None) -> str:
    """The name of ``status`` in ``lang`` ("de" / "en"; None: the active report language);
    an unknown status is a draft."""
    names = STATUS_EN if _english(lang) else STATUS_DE
    return names.get(status, names["draft"])


def gap_text(key, lang=None) -> str:
    """The name of the details text ``key`` in a gap, in ``lang`` ("de" / "en"; None: the
    active report language); an unknown key as it is."""
    names = GAP_EN if _english(lang) else GAP_DE
    return names.get(key, str(key))


def _text(value) -> str:
    return "" if value is None else str(value)


def _rows(value, fields) -> list:
    """A table of the details as a list of ``{field: text}`` (rows without any text and
    rows that are not dicts are dropped)."""
    out = []
    for row in value if isinstance(value, (list, tuple)) else []:
        if not isinstance(row, dict):
            continue
        clean = {field: _text(row.get(field)).strip() for field in fields}
        if any(clean.values()):
            out.append(clean)
    return out


def normalize(details) -> dict:
    """``details`` with every default filled in and each value of its kind (texts as text,
    the two tables as rows of texts, the status one of :data:`STATUSES`); unknown keys are
    kept as they are."""
    stored = details if isinstance(details, dict) else {}
    out = copy.deepcopy(DEFAULTS)
    for key, value in stored.items():
        if key not in DEFAULTS:
            out[key] = copy.deepcopy(value)
    for key, default in DEFAULTS.items():
        if key not in stored:
            continue
        value = stored[key]
        if key == "documents":
            out[key] = _rows(value, DOCUMENT_FIELDS)
        elif key == "open_points":
            out[key] = _rows(value, OPEN_POINT_FIELDS)
        elif key == "status":
            out[key] = value if value in STATUSES else default
        else:
            out[key] = _text(value)
    return out


def details_of(project) -> dict:
    """The report details of ``project`` (:data:`DEFAULTS` for a project without them)."""
    report = (project or {}).get(REPORT_KEY) if isinstance(project, dict) else None
    stored = report.get(DETAILS_KEY) if isinstance(report, dict) else None
    return normalize(stored)


def set_details(project: dict, details) -> bool:
    """Store ``details`` (normalized) in ``project["report"]["details"]``; every other key
    of ``project["report"]`` stays.  True when the stored details changed."""
    new = normalize(details)
    report = project.get(REPORT_KEY)
    report = dict(report) if isinstance(report, dict) else {}
    old = report.get(DETAILS_KEY)
    report[DETAILS_KEY] = new
    project[REPORT_KEY] = report
    return old != new


def is_blank(details, key) -> bool:
    """The text (or table) ``key`` of ``details`` is empty."""
    value = (details or {}).get(key)
    if isinstance(value, (list, tuple)):
        return not value
    return not _text(value).strip()


def shows_gaps(details) -> bool:
    """Empty texts appear as marked gaps (status "draft" or "checked")."""
    return (details or {}).get("status", "draft") != "released"


def missing_texts(details, document, parts, *, variants=None) -> list:
    """The keys of the texts of ``details`` the report shows as a gap: empty texts of
    :data:`TEXT_USES` that a part of ``parts`` (keys of ``document``; None: its defaults)
    uses, in that order.  ``variants``: the number of variants compared (the reason for
    the variants is needed only for more than one; None: not known, it counts)."""
    from gui.core import report_outline

    chosen = set(report_outline.normalize_parts(document, parts))
    details = normalize(details)
    out = []
    for key, uses in TEXT_USES:
        if not is_blank(details, key):
            continue
        if uses is not None and not chosen & set(uses):
            continue
        if key == "variants" and variants is not None and variants <= 1:
            continue
        out.append(key)
    return out


__all__ = [
    "REPORT_KEY",
    "DETAILS_KEY",
    "STATUSES",
    "STATUS_DE",
    "STATUS_EN",
    "DOCUMENT_FIELDS",
    "OPEN_POINT_FIELDS",
    "DEFAULTS",
    "TEXT_USES",
    "GAP_DE",
    "GAP_EN",
    "status_text",
    "gap_text",
    "normalize",
    "details_of",
    "set_details",
    "is_blank",
    "shows_gaps",
    "missing_texts",
]
