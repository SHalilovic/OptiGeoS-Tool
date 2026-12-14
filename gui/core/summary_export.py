# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export of the project summary (the inputs of the active BHE systems) as PDF or HTML.

The document is built like the report: one self-contained HTML file with the report's CSS
(:func:`gui.core.report_builder.document_css`, the report's A4 page and margins) and its
tables fitted to the page (:func:`gui.core.report_layout.fit_tables`), written as it is or
printed to an A4 PDF by the report's writer (QtWebEngine,
:func:`gui.core.report_print.write_pdf`).  Its texts are those of the summary window, in the
language of the program.

The export is a document only: it lists the inputs, it is not a project file and cannot
be opened as a project (ID 165).

Batch P1 (V-19): the document is the "Summary" ("Zusammenfassung"), as its window and the
button that opens it; "Project overview" is the main page of a project.
"""

from __future__ import annotations

import datetime as _dt
import html
import os
from typing import Optional, Sequence

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from gui.core import geo, paths, report_builder, report_layout
from gui.core.project_summary import PlantSummary, blocks_calculation
from gui.core.report_print import write_pdf

# the formats: extension -> file dialog filter
FORMATS = {"pdf": "PDF (*.pdf)", "html": "HTML (*.html)"}

# a few rules on top of the report's CSS (the table of each section and its notes)
_EXTRA_CSS = """
.ogs-report td.block { color: var(--ogs-fail); font-weight: 600; }
.ogs-report td.warn { color: #8A5A00; }
.ogs-report .mode { color: var(--ogs-muted); margin: 0 0 1mm 0; }
.ogs-report .badge { font-size: var(--ogs-small); font-weight: 600; }
.ogs-report .badge.ok { color: var(--ogs-pass); }
.ogs-report .badge.warn { color: #8A5A00; }
"""


def _tr_sum(text: str) -> str:
    return QCoreApplication.translate("SummaryExport", text)


def _esc(value) -> str:
    return html.escape("" if value is None else str(value))


def _notes_text(count: int) -> str:
    if count == 0:
        return "OK"
    if count == 1:
        return _tr_sum("1 note")
    return _tr_sum("%1 notes").replace("%1", str(count))


def _project_rows(project) -> list:
    meta = (project or {}).get("meta") or {}
    location = None
    if meta.get("lat") is not None and meta.get("lon") is not None:
        try:
            location = geo.format_latlon(meta["lat"], meta["lon"])
        except (TypeError, ValueError):
            location = None
    rows = [
        (_tr_sum("Project"), meta.get("name")),
        (_tr_sum("Customer"), meta.get("customer")),
        (_tr_sum("Address"), meta.get("address")),
        (_tr_sum("Project number"), meta.get("project_number")),
        (_tr_sum("Location (lat / lon)"), location),
    ]
    return [(label, value) for label, value in rows if value not in (None, "")]


def _table(head, rows, widths) -> str:
    cols = "".join(f'<col style="width:{w}"/>' for w in widths)
    top = "".join(f"<th>{_esc(h)}</th>" for h in head)
    return (
        f"<table><colgroup>{cols}</colgroup><thead><tr>{top}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _plant_html(plant: PlantSummary) -> str:
    parts = [f"<h2>{_esc(plant.name)}</h2>"]
    state = "ok" if plant.note_count == 0 else "warn"
    parts.append(
        f'<p class="mode">{_esc(plant.mode)} · '
        f'<span class="badge {state}">{_esc(_notes_text(plant.note_count))}</span></p>'
    )
    head = (_tr_sum("Input"), _tr_sum("Value"), _tr_sum("Note"))
    for section in plant.sections:
        parts.append(f"<h3>{section.number}&nbsp;&nbsp;{_esc(section.title)}</h3>")
        rows = []
        for row in section.rows:
            note = row.issue or row.warning
            kind = "block" if blocks_calculation(section, row) else "warn"
            rows.append(
                f"<tr><td>{_esc(row.label)}</td><td>{_esc(row.value)}</td>"
                f'<td class="{kind if note else ""}">{_esc(note)}</td></tr>'
            )
        parts.append(_table(head, rows, ("34%", "36%", "30%")))
    return "".join(parts)


def build_html(plants: Sequence[PlantSummary], project=None) -> str:
    """The summary of ``plants`` (:func:`gui.core.project_summary.build_plant_summary`)
    as a self-contained HTML document; ``project``: for its name, customer, address and
    location."""
    meta = (project or {}).get("meta") or {}
    name = meta.get("name") or _tr_sum("Project")
    now = _dt.datetime.now().strftime("%d.%m.%Y %H:%M")
    title = _tr_sum("Summary")
    parts = [
        f'<div class="titlebar"><h1>{_esc(title)}</h1>'
        f'<div class="sub">{_esc(name)} · '
        f"{_esc(_tr_sum('Inputs of the active BHE systems'))} · "
        f"{_esc(_tr_sum('created on %1').replace('%1', now))}</div></div>",
        '<p class="muted">'
        + _esc(
            _tr_sum(
                "This document lists the saved inputs. It is not a project file and cannot "
                "be opened as a project."
            )
        )
        + "</p>",
    ]
    meta_rows = _project_rows(project)
    if meta_rows:
        parts.append(f"<h2>{_esc(_tr_sum('Project'))}</h2>")
        rows = [f"<tr><td>{_esc(k)}</td><td>{_esc(v)}</td></tr>" for k, v in meta_rows]
        parts.append(_table((_tr_sum("Input"), _tr_sum("Value")), rows, ("40%", "60%")))
    if not plants:
        parts.append(f'<p class="muted">{_esc(_tr_sum("No active system."))}</p>')
    for plant in plants:
        parts.append(_plant_html(plant))
    parts.append(f"<footer>OptiGeoS · {_esc(name)} · {_esc(title)} · {_esc(now)}</footer>")
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>{_esc(name)} – {_esc(title)}</title>"
        f"<style>{report_builder.document_css()}\n{_EXTRA_CSS}</style></head>"
        f"<body class=\"ogs-report\">{report_layout.fit_tables(''.join(parts))}</body></html>"
    )


def write(path: str, html_text: str) -> str:
    """Write ``html_text`` to ``path`` as HTML or, for a .pdf path, as an A4 PDF (the
    report's writers); returns ``path``."""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext == "pdf":
        write_pdf(path, html_text)  # the report's PDF writer (also HTML over 2 MB)
    elif ext in ("html", "htm"):
        report_builder.write_html(path, html_text)
    else:
        raise ValueError(f"Unknown export format: {path}")
    return path


def default_file_name(project, ext: str = "pdf") -> str:
    """``"<project>_summary.pdf"`` (German: ``"<project>_Zusammenfassung.pdf"``)."""
    name = ((project or {}).get("meta") or {}).get("name") or "OptiGeoS"
    name = "".join(c for c in str(name) if c.isalnum() or c in " _-").strip() or "OptiGeoS"
    return f"{name}_{_tr_sum('summary')}.{ext}"


def export_summary(
    parent, plants: Sequence[PlantSummary], project=None, directory: Optional[str] = None
) -> Optional[str]:
    """Ask for the file (PDF or HTML), write the summary and say where; the path written,
    or None (cancelled, or an error the user was told about)."""
    title = _tr_sum("Export the summary")
    start = os.path.join(directory or paths.data_dir(), default_file_name(project))
    path, chosen = QFileDialog.getSaveFileName(parent, title, start, ";;".join(FORMATS.values()))
    if not path:
        return None
    if os.path.splitext(path)[1].lower().lstrip(".") not in ("pdf", "html", "htm"):
        ext = next((key for key, text in FORMATS.items() if text == chosen), "pdf")
        path += f".{ext}"
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        write(path, build_html(plants, project))
    except (OSError, RuntimeError, ValueError) as exc:
        QApplication.restoreOverrideCursor()
        # batch P1: a plain message; the technical reason only under "Show details"
        from gui.widgets import run_log_ui  # pylint: disable=import-outside-toplevel  # lazy: a widget module

        run_log_ui.show_failure(
            parent,
            title,
            _tr_sum(
                "The summary could not be saved as %1. Please check that the folder can be "
                "written and that the file is not open in another program, then try again."
            ).replace("%1", path),
            details=f"{type(exc).__name__}: {exc}",
            warning=True,
        )
        return None
    QApplication.restoreOverrideCursor()
    size_kb = os.path.getsize(path) / 1024
    QMessageBox.information(
        parent,
        title,
        _tr_sum("The summary was saved:\n\n%1\n(%2 KB)")
        .replace("%1", path)
        .replace("%2", f"{size_kb:,.0f}"),
    )
    return path
