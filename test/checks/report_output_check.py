# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check of the report's output (batch T3): page, PDF printing, table fit, DOCX, language.

    python -B test/checks/report_output_check.py [--part layout,lang,document,fit,pdf,preview,docx,details,requirements]

Offscreen (``QT_QPA_PLATFORM=offscreen``; ``QT_QPA_FONTDIR=C:/Windows/Fonts`` for the
report font), about 60 s for every part; no internet (the overview map is stubbed), every
file in a temporary folder.  The S5 recipe of ``report_check.simulate_s5``: S5 simulated,
the scenarios "Variante B" and "Variante C – längere Sonden mit freier Kühlung und
Warmwasser" (another BHE distance each), two generated photos, report details filled.

Parts:

- ``layout``: ``report_print.page_layout`` is A4 portrait with the margins of
  ``report_layout.PAGE_MARGINS_MM``; ``document_css`` has one ``@page`` rule with
  "margin: 18mm 16mm 20mm 16mm"; the HTML preview's padding is the margins;
  ``page_css`` writes the footer boxes (CSS-escaped text, ``counter(page)`` /
  ``counter(pages)``); ``fit_table`` / ``fit_tables`` (font steps, the writer's widths
  kept when valid, replaced when too narrow, words broken only when nothing fits, a
  ``colspan`` cell not measured per column, attributes and classes, a second pass changes
  nothing); a synthetic two-page document printed by ``report_print.write_pdf``: A4 pages,
  the ink inside the margins, "Seite 1 von N" … "Seite N von N" (pypdf);
  ``report_print.PdfPrinter``: two requests at once print only the newer one, ``close``
  ignores later requests; translate calls of the new modules on one line.
- ``lang``: ``report_lang`` (numbers, dates, months, ``T`` in nested ``use``, German
  outside a build, ``effective``, quotes, names, goals, optimization states, ``note`` of a
  plain and of a language-neutral note), the outline's English titles, the report
  details' English status and gap names, the builder's texts in both languages, the
  ReportBuilder chart labels' German equal to ``translations/app_de.ts``, the helpers'
  ``lang`` (``demand_model``, ``pipe_spacing``), ``_photo_parts(systems=…)``,
  ``plots.draw_site_plan(others=…)``.
- ``document`` (report_doc's head and b8, W2): both metas and the ``@bottom-right`` box in
  the Bericht; every table has ``data-fit``; the b8 variant table transposed ("Kenngröße",
  the current results, "Variante B", "Variante C …"; a "Regime" row; the recommended
  column's th / td ``class="recommended"``); with 5 scenarios two parts, the second
  caption ending "(Fortsetzung)".
- ``fit``: the Bericht (every part) and the Kurzbericht (defaults) in Chromium (the HTML
  preview): every table at most 178.2 mm wide; with whole words (``overflow-wrap:
  normal``) no table grows and no cell overflows; no table breaks words (W1: except the
  variant table while it is not transposed); the monthly peak table at 8.5 pt.  Documents
  written before report_doc fits them are passed through ``fit_tables`` here, and the fit
  rules of report.css are added when report.css does not have them yet (a note says so).
- ``pdf`` (W3): the default Kurzbericht printed by ``report_print.write_pdf``: 3-5 pages,
  page 1's ink from ≥ 15 mm to ≤ 195 mm, "Seite 1 von N" on page 1 and "Seite N von N" on
  the last page.
- ``preview`` (W3): the report window on S5 (compute bridge in a temporary run folder):
  the PDF preview gets ready, a saved PDF has the preview's bytes and page count;
  unticking a chapter prints a new preview.
- ``docx``: ``report_docx.write_docx`` for both documents and for a synthetic sample of
  the whole vocabulary (C8: group rows, a system's line in the validity box, a
  recommended column, key-value tables with several value columns, an English document):
  ``html_blocks == docx_blocks``; A4 with the margins; the footer with PAGE / NUMPAGES
  fields and its text; one picture per image; recommended cells shaded and bold; table
  widths 178 ± 0.5 mm; an 8.5 pt table's runs at 8.5 pt; group rows merged and shaded.
- ``details`` (W3): ``ReportDetailsDialog(None)`` has no height-for-width and is
  780 × 660.
- ``requirements`` (finish): ``requirements.txt`` has an uncommented python-docx line.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import ast
import base64
import copy
import functools
import json
import os
import re
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="optigeos_report_output_check_")
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(TMP, "data"))
os.environ.setdefault("OPTIGEOS_LOG_DIR", os.path.join(TMP, "logs"))

PARTS = ("layout", "lang", "document", "fit", "pdf", "preview", "docx", "details", "requirements")
FAILED = []
#: the widest a table may be [mm] (the text width 178 mm and Chromium's rounding)
MAX_TABLE_MM = 178.2
#: the chart labels report_builder translated with the context "ReportBuilder" before T3
#: (now pairs whose German must be app_de.ts's, so a German report's charts stay the same)
#: (batch P1, V-09: "Time [years]" became "Time [a]" / "Zeit [a]", a new pair checked in
#: check_lang; app_de.ts's old "ReportBuilder" entry no longer applies)
CHART_LABELS = {
    "Open area", "Borehole heat exchangers", "Pilot boreholes", "Borehole inlet",
    "Borehole outlet", "Mean temperature", "Temperature [°C]",
    "Outlet at peak load", "Inlet at peak load", "Month of the year", "Entire simulation period",
    "Last year (%1)", "Other BHE systems", "Hour of the year", "Day of the year",
    "Ground load [kW]", "Peak load (heating)", "Peak load (cooling)",
    "After the length correction", "Iteration", "Borehole length [m]",
}
#: the new modules whose Qt translate calls must stay on one line
NEW_MODULES = ("gui/core/report_lang.py", "gui/core/report_layout.py", "gui/core/report_print.py",
               "gui/core/report_docx.py")
#: the table rules report_doc adds to report.css (report_output §3.1); added for the fit
#: measurement while report.css does not have them yet (W1)
FIT_RULES = """
.ogs-report { overflow-wrap: break-word; }
.ogs-report table { page-break-inside: auto; break-inside: auto; }
.ogs-report table.keep { page-break-inside: avoid; break-inside: avoid; }
.ogs-report tr { page-break-inside: avoid; break-inside: avoid; }
.ogs-report thead { display: table-header-group; }
.ogs-report th, .ogs-report td { overflow-wrap: break-word; }
.ogs-report table.compact th, .ogs-report table.compact td { padding: 1mm 1.2mm; }
.ogs-report table.breakall th, .ogs-report table.breakall td { overflow-wrap: anywhere; }
.ogs-report td.recommended, .ogs-report th.recommended { font-weight: 600; background: var(--ogs-recommended) !important; }
"""
#: the measuring script of the fit (report_output design, exp_fit.py)
MEASURE_JS = r"""
(() => {
  const pxPerMm = 96 / 25.4; const out = [];
  const page = document.querySelector('.ogs-preview-page'); const cs = getComputedStyle(page);
  const inner = page.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  document.querySelectorAll('table').forEach((t, i) => {
    let prev = t.previousElementSibling;
    const cap = prev ? (prev.textContent || '') : '';
    const w1 = t.getBoundingClientRect().width;
    t.querySelectorAll('td,th').forEach(c => c.style.overflowWrap = 'normal');
    const w2 = t.getBoundingClientRect().width;
    let over = 0;
    t.querySelectorAll('td,th').forEach(c => { if (c.scrollWidth > c.clientWidth + 1) over++; });
    t.querySelectorAll('td,th').forEach(c => c.style.overflowWrap = '');
    out.push({i: i, cap: cap.slice(0, 60), fit: t.dataset.fit || '', part: t.dataset.part || '',
              cls: t.className || '', inner: inner / pxPerMm, width: w1 / pxPerMm,
              whole: w2 / pxPerMm, cells: over});
  });
  return JSON.stringify(out);
})()
"""


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return ok


def note(text):
    print("note  " + text, flush=True)


# ---------------------------------------------------------------------------
# set-up
# ---------------------------------------------------------------------------
_STATE = {}


def _app():
    if "app" not in _STATE:
        import run_checks as rc

        _STATE["app"] = rc._setup()  # pylint: disable=protected-access
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401  (QtWebEngine first)
    return _STATE["app"]


def _wait(app, condition, timeout_s):
    """Process events until ``condition()`` (True) or ``timeout_s`` (False)."""
    end = time.perf_counter() + timeout_s
    while time.perf_counter() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    app.processEvents()
    return bool(condition())


def _photo(width, height, color, name, caption):
    from PySide6.QtGui import QColor, QImage

    from gui.core import photos

    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    entry = photos.entry_from_image(image, name)
    entry["caption"] = caption
    return entry


def s5():
    """The S5 project, its states, the run, the operating years and the details (once)."""
    if "s5" in _STATE:
        return _STATE["s5"]
    import run_checks as rc

    _app()
    from backend.services.simulation_service import run_simulation
    from gui.core import basemap, gui_adapter, photos, report_details, run_cache
    from gui.core import project as pm

    project = rc._load_project(os.path.join(ROOT, "test", "stage_checks", "S5_monthly_peaks.optigeos"))  # noqa
    states = rc._plant_states(project, "1")  # pylint: disable=protected-access
    start, years, operate, plants = rc._timeline(project, "1")  # pylint: disable=protected-access
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants)
    t0 = time.perf_counter()
    sim = run_simulation(cfg)
    print(f"      S5 simulated in {time.perf_counter() - t0:.1f} s", flush=True)
    run = run_cache.new_run("simulation", inputs=run_cache.copy_inputs(project))
    run.update(sim=sim, array_index=1, array_name="EWS-Anlage 1", array_states=states)
    for name, d_min in (("Variante B", "6"),
                        ("Variante C – längere Sonden mit freier Kühlung und Warmwasser", "7")):
        snapshot = pm.snapshot_of(project)
        snapshot["arrays"]["1"]["boundary"]["d_min"] = d_min
        pm.save_version(project, name, summary=run_cache.summary(run),
                        run=run_cache.encode_run(run), snapshot=snapshot)
    photos.set_photos(project, 1, [
        _photo(1600, 1200, "#77AA99", "bohrplatz.png", "Bohrplatz von Süden"),
        _photo(900, 1400, "#AA9977", "plan.png", "Lageplan (hochkant)"),
    ])
    basemap.load_blocking = lambda *args, **kwargs: None  # no internet: the map's note
    details = report_details.normalize({
        "company": "Musterplanung GmbH",
        "task": "Heizen und Kühlen eines Bürogebäudes.",
        "documents": [{"title": "Geologisches Gutachten", "issuer": "LfU", "date": "2026",
                       "use": "λ, T0"}],
        "open_points": [{"point": "TRT durchführen", "responsible": "Bauherr", "due": "Q1"}],
    })
    _STATE["s5"] = (project, states, run, operate, details)
    return _STATE["s5"]


def build(document, *, every_part=False, project=None, details=True):
    """A document of S5 (German): ``every_part`` every item of the outline, else the
    defaults; ``details`` the filled report details (False: the project's)."""
    from gui.core import report_document, report_outline

    s5_project, states, run, years, filled = s5()
    project = s5_project if project is None else project
    kwargs = dict(document=document, array_index=1, array_name="EWS-Anlage 1", years=years,
                  current=run)
    if every_part:
        kwargs["parts"] = [entry.key for entry in report_outline.items(document)]
    if details:
        kwargs["details"] = filled
    return report_document.build_html(project, states, run, **kwargs)


def _tables(html_text):
    """``[{attrs, classes, head, rows, cells, caption}]`` of every table (lxml)."""
    from lxml import html as lxml_html

    root = lxml_html.document_fromstring(html_text)
    out = []
    for table in root.iter("table"):
        previous = table.getprevious()
        caption = previous.text_content() if previous is not None else ""
        rows = []
        head = []
        for section in table:
            for tr in (section if section.tag in ("thead", "tbody") else [section]):
                if tr.tag != "tr":
                    continue
                cells = [(c.tag, c.get("class") or "", re.sub(r"\s+", " ", c.text_content()).strip())
                         for c in tr if c.tag in ("td", "th")]
                if section.tag == "thead":
                    head = [text for _t, _c, text in cells]
                else:
                    rows.append({"cls": tr.get("class") or "", "cells": cells})
        out.append({"attrs": dict(table.attrib), "classes": set((table.get("class") or "").split()),
                    "head": head, "rows": rows, "caption": caption})
    return out


# ---------------------------------------------------------------------------
# layout
# ---------------------------------------------------------------------------
def _pdf_pages(path):
    from PySide6.QtPdf import QPdfDocument

    document = QPdfDocument(None)
    document.load(path)
    return document


def _ink_box_mm(document, page):
    """``(left, right)`` [mm] of the drawn (non-white) area of ``page`` rendered at 1 px/pt."""
    import numpy as np
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QImage

    size = document.pagePointSize(page)
    image = document.render(page, QSize(int(size.width()), int(size.height())))
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    width, height = image.width(), image.height()
    data = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.sizeInBytes())
    pixels = data.reshape(height, image.bytesPerLine())[:, : width * 4].reshape(height, width, 4)
    ink = (pixels[..., 3] > 0) & (pixels[..., :3].min(axis=2) < 235)
    columns = np.flatnonzero(ink.any(axis=0))
    if not columns.size:
        return None
    scale = 25.4 / 72.0 * size.width() / width
    return columns[0] * scale, (columns[-1] + 1) * scale


def _pdf_texts(path):
    from pypdf import PdfReader

    return [page.extract_text() or "" for page in PdfReader(path).pages]


def check_layout():
    print("\n1. Layout: page, CSS, table fit, printing", flush=True)
    app = _app()
    from PySide6.QtGui import QPageLayout, QPageSize

    from gui.core import report_builder, report_layout, report_print

    layout = report_print.page_layout()
    margins = layout.margins(QPageLayout.Unit.Millimeter)
    got = (margins.top(), margins.right(), margins.bottom(), margins.left())
    check(layout.pageSize().id() == QPageSize.PageSizeId.A4
          and layout.orientation() == QPageLayout.Orientation.Portrait
          and all(abs(a - b) < 1e-6 for a, b in zip(got, report_layout.PAGE_MARGINS_MM)),
          f"page_layout: A4 portrait, margins {got} mm = PAGE_MARGINS_MM")
    check(abs(report_layout.TEXT_WIDTH_MM - 178.0) < 1e-9
          and abs(report_builder._PAGE_WIDTH_IN * 25.4 - 177.8) < 1e-9,  # noqa
          "text width 178 mm; the charts' 7 in (177.8 mm) fit it")
    css = report_builder.document_css()
    check(css.count("@page") == 1 and "margin: 18mm 16mm 20mm 16mm" in css,
          "document_css: one @page rule, margin 18mm 16mm 20mm 16mm")
    check("padding: 18mm 16mm 20mm 16mm" in report_builder.preview_css(),
          "preview_css: the sheet's padding is the page margins")
    page = report_layout.page_css('Projekt "A\\B"\nzwei · Bericht', "Seite %1 von %2")
    check('@bottom-left { content: "Projekt \\"A\\\\B\\" zwei · Bericht";' in page
          and '"Seite " counter(page) " von " counter(pages)' in page and "@bottom-right" in page,
          "page_css: the footer text CSS-escaped, the page number as counters")
    check("@bottom" not in report_layout.page_css(), "page_css(): no footer boxes")

    # fit_table
    cells = [[("Kenngröße", True), ("Wert", True)],
             [("Mindestvolumenstrom", False), ("1,2 m³/h je Sonde", False)]]
    fit = report_layout.fit_table(cells, [45.0, 55.0])
    check(fit.font_pt == 9.5 and fit.widths_pct == [45.0, 55.0] and fit.keep and not fit.break_words,
          f"fit_table: a small table keeps the writer's widths ({fit})")
    fit = report_layout.fit_table(cells, [5.0, 95.0])
    check(fit.widths_pct != [5.0, 95.0] and abs(sum(fit.widths_pct) - 100.0) < 0.05,
          f"fit_table: a writer's width narrower than a word is replaced ({fit.widths_pct})")
    header = [(f"Spalte {k}", True) for k in range(8)]
    body = [[("Wärmeentzug", False)] * 8 for _r in range(3)]
    wide = report_layout.fit_table([header] + body)
    check(wide.font_pt < 9.5 and not wide.break_words and abs(sum(wide.widths_pct) - 100) < 0.1,
          f"fit_table: a wide table steps down to {wide.font_pt} pt, words whole")
    huge = report_layout.fit_table([[("Donaudampfschifffahrtsgesellschaftskapitän", True)] * 9])
    check(huge.break_words and huge.font_pt == report_layout.FONT_STEPS[-1][0],
          f"fit_table: nothing fits at 7.5 pt -> words broken ({huge.font_pt} pt)")
    spanned = report_layout.fit_table(
        [[("A", True), ("B", True)], [("EWS-Anlage 2 mit einem sehr langen Gruppentitel", True, 2)],
         [("x", False), ("y", False)]])
    check(spanned.font_pt == 9.5 and max(spanned.widths_pct) < 75,
          f"fit_table: a colspan cell is not measured per column ({spanned.widths_pct})")
    many = [[("a", True)]] + [[(str(k), False)] for k in range(8)]
    check(not report_layout.fit_table(many).keep, "fit_table: 8 body rows are not kept together")

    fragment = (
        '<div class="tcap">Tabelle 1: X</div><table data-part="b1_result">'
        '<colgroup><col style="width:45%"/><col style="width:55%"/></colgroup>'
        "<thead><tr><th>Kenngröße</th><th>Wert</th></tr></thead><tbody>"
        "<tr><td>a</td><td>1</td></tr></tbody></table>"
        '<table class="titletable"><tbody><tr><td>Firma</td></tr></tbody></table>'
        "<table><thead><tr>" + "".join(f"<th>Spalte{k} Wärmeentzug</th>" for k in range(12))
        + "</tr></thead><tbody>" + "".join(
            "<tr>" + "<td>Jahresarbeitszahl</td>" * 12 + "</tr>" for _r in range(8))
        + "</tbody></table>")
    fitted = report_layout.fit_tables(fragment)
    tables = re.findall(r"<table\b[^>]*>", fitted)
    check(len(tables) == 3 and all('data-fit="' in t for t in tables)
          and 'data-part="b1_result"' in tables[0] and 'class="keep"' in tables[0]
          and '<col style="width:45.00%"/>' in fitted,
          f"fit_tables: data-fit on every table, data-part and the writer's widths kept {tables[:1]}")
    check("titletable" in tables[1] and "keep" in tables[1], "fit_tables: the title table is kept")
    check("compact" in tables[2] and "font-size:" in tables[2] and "keep" not in tables[2],
          f"fit_tables: the wide table compact with its font size ({tables[2]})")
    check(report_layout.fit_tables(fitted) == fitted, "fit_tables: a second pass changes nothing")

    # printing: a synthetic two-page document
    body = "".join(f"<p>Absatz {k}: " + "Wärmeentzug aus dem Erdreich. " * 12 + "</p>"
                   for k in range(40))
    html_text = ("<!DOCTYPE html><html lang=\"de\"><head><meta charset='utf-8'><title>t</title>"
                 f"<style>{report_builder.document_css()}"
                 f"{report_layout.page_css('Prüfprojekt · Bericht', 'Seite %1 von %2')}</style>"
                 f'</head><body class="ogs-report"><h1>Seitenprobe</h1>{body}</body></html>')
    path = os.path.join(TMP, "layout.pdf")
    t0 = time.perf_counter()
    try:
        report_print.write_pdf(path, html_text)
    except RuntimeError as exc:
        check(False, f"write_pdf printed ({exc})")
        return
    document = _pdf_pages(path)
    pages = document.pageCount()
    size = document.pagePointSize(0)
    check(pages >= 2 and abs(size.width() - 595.3) < 1.5 and abs(size.height() - 841.9) < 1.5,
          f"write_pdf: {pages} A4 pages ({size.width():.1f} x {size.height():.1f} pt, "
          f"{time.perf_counter() - t0:.1f} s)")
    box = _ink_box_mm(document, 0)
    check(box is not None and box[0] >= 15.0 and box[1] <= 195.0,
          f"write_pdf: page 1's ink from {box[0]:.1f} to {box[1]:.1f} mm (15 … 195)" if box else
          "write_pdf: page 1 has ink")
    texts = _pdf_texts(path)
    check(f"Seite 1 von {pages}" in texts[0] and f"Seite {pages} von {pages}" in texts[-1]
          and "Prüfprojekt · Bericht" in texts[0],
          f"write_pdf: the running footer 'Seite 1 von {pages}' … 'Seite {pages} von {pages}'")

    # the background printer: the newest request wins, close() ignores later ones
    printer = report_print.PdfPrinter()
    printed, failed = [], []
    printer.printed.connect(lambda data, token: printed.append((token, data)))
    printer.failed.connect(lambda message, token: failed.append((token, message)))
    printer.request(html_text.replace("Seitenprobe", "Erste Fassung"), 1)
    printer.request(html_text.replace("Seitenprobe", "Zweite Fassung"), 2)
    check(printer.busy(), "PdfPrinter: busy while printing")
    done = _wait(app, lambda: (printed or failed) and not printer.busy(), 90)
    tokens = [token for token, _data in printed]
    check(done and tokens == [2] and not failed and printed[0][1].startswith(b"%PDF"),
          f"PdfPrinter: two requests at once print only the newer one (tokens {tokens}, "
          f"failed {failed})")
    printer.close()
    printer.request(html_text, 3)
    app.processEvents()
    check(not printer.busy(), "PdfPrinter: a request after close() is ignored")
    printer.deleteLater()

    bad = []
    for relative in NEW_MODULES:
        tree = ast.parse(open(os.path.join(ROOT, relative), encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                if name in ("translate", "tr", "bind", "QT_TRANSLATE_NOOP") and node.lineno != node.end_lineno:
                    bad.append(f"{relative}:{node.lineno}")
    check(not bad, f"translate calls of the new modules on one line {bad or ''}")


# ---------------------------------------------------------------------------
# lang
# ---------------------------------------------------------------------------
def _backend_entry():
    """``(source, German)`` of a finished "Backend" entry of app_de.ts without placeholders."""
    import xml.etree.ElementTree as ET

    root = ET.parse(os.path.join(ROOT, "translations", "app_de.ts")).getroot()
    for context in root.iter("context"):
        if context.findtext("name") != "Backend":
            continue
        for message in context.iter("message"):
            source = message.findtext("source") or ""
            translation = message.find("translation")
            if (translation is None or translation.get("type") or not translation.text
                    or "{" in source or "%" in source or translation.text == source):
                continue
            return source, translation.text
    return None


def _report_builder_labels():
    """The German of app_de.ts's "ReportBuilder" entries: {source: German}."""
    import xml.etree.ElementTree as ET

    root = ET.parse(os.path.join(ROOT, "translations", "app_de.ts")).getroot()
    out = {}
    for context in root.iter("context"):
        if context.findtext("name") != "ReportBuilder":
            continue
        for message in context.iter("message"):
            translation = message.find("translation")
            if translation is not None and translation.text:
                out[message.findtext("source")] = translation.text
    return out


def check_lang():
    print("\n2. Report language", flush=True)
    _app()
    from gui.core import demand_model, pipe_spacing, plots, report_builder, report_details
    from gui.core import report_lang as rl
    from gui.core import report_outline as ro

    check(rl.code() == "de" and rl.T("de", "en") == "de", "outside a build the report is German")
    check(rl.num(1234.5, 1) == "1234,5" and rl.num(1e-7) == "10⁻⁷" and rl.num(None) == "–"
          and rl.num(-0.0001, 2) == "0,00" and rl.num(20, None, "K") == "20 K",
          f"num German: {rl.num(1234.5, 1)}, {rl.num(1e-7)}, {rl.num(-0.0001, 2)}")
    with rl.use("en"):
        check(rl.num(1234.5, 1) == "1234.5" and rl.num(1.5e-7) == "1.5·10⁻⁷",
              f"num English: {rl.num(1234.5, 1)}, {rl.num(1.5e-7)}")
        check(rl.date("2026-11-25") == "2026-11-25" and rl.month(2) == "February"
              and rl.month_short(3) == "Mar" and rl.quote("x") == "“x”"
              and rl.datetime_text("2026-11-25T14:30:00") == "2026-11-25 14:30",
              "English: ISO date, February, Mar, “x”, 2026-11-25 14:30")
        with rl.use("de"):
            inner = (rl.T("de", "en"), rl.month(2), rl.date("2026-11-25"), rl.month_short(3))
        outer = rl.T("de", "en")
    check(inner == ("de", "Februar", "25.11.2026", "Mär") and outer == "en" and rl.code() == "de",
          f"use nests: inner {inner}, outer {outer}, after {rl.code()}")
    check(rl.quote("x") == "„x“" and rl.system_name(2) == "EWS-Anlage 2"
          and rl.datetime_text("2026-11-25T14:30:00") == "25.11.2026 14:30",
          "German: „x“, EWS-Anlage 2, 25.11.2026 14:30")
    check(rl.normalize("de_DE") == "de" and rl.normalize("English") == "en" and rl.normalize("fr") is None
          and rl.normalize("") is None, "normalize")
    check(rl.effective("en", "de") == "en" and rl.effective(None, "en") == "en"
          and rl.effective(None, "de") == "de" and rl.effective("xx", "en") == "en",
          "effective: the stored language, else the UI language")
    with rl.use("en"):
        english = (rl.system_name(2), rl.goal_text("Länge (nur Tiefe)"),
                   rl.opt_state_text("not converged"), rl.opt_state_text("limits"))
    check(english == ("BHE system 2", "length (depth only)", "not converged", "limits exceeded")
          and rl.goal_text("Länge (nur Tiefe)") == "Länge (nur Tiefe)"
          and rl.opt_state_text("not converged") == "nicht konvergiert"
          and rl.opt_state_text("odd") == "odd",
          f"names, goals and states: {english}")
    check(rl.note("Ein Hinweis.") == ("Ein Hinweis.", False), "note: a plain text stays (False)")
    entry = _backend_entry()
    try:
        from backend.i18n import as_ui_text
    except ImportError:
        as_ui_text = None
    if check(entry is not None and as_ui_text is not None,
             "a language-neutral note can be made (backend.i18n.as_ui_text, a Backend entry)"):
        source, german = entry
        neutral = as_ui_text(source, source, "Backend")
        with rl.use("de"):
            in_german = rl.note(neutral)
        with rl.use("en"):
            in_english = rl.note(neutral)
        check(in_german == (german, True) and in_english == (source, True),
              f"note: a language-neutral note in the report language ({in_german[0][:40]!r} / "
              f"{in_english[0][:40]!r})")

    missing = [e.key for d in ro.DOCUMENTS for e in ro.items(d) if not e.title_en]
    check(not missing, f"outline: every item has an English title {missing or ''}")
    with rl.use("en"):
        active = ro.title("b8_variants")
    check(ro.title("b1_summary", "en") == "Summary and design result"
          and ro.title("b1_summary", "de") == "Zusammenfassung und Dimensionierungsergebnis"
          and active == "Variants examined"
          and ro.document_title("bericht", "en") == "Report on the geothermal design"
          and ro.document_title("kurzbericht", "de") == ro.DOCUMENT_TITLES["kurzbericht"]
          and ro.file_label("kurzbericht", "en") == "Short_report"
          and ro.file_label("bericht", "de") == "Bericht",
          "outline: title, document_title, file_label in both languages")
    check(report_details.status_text("checked", "en") == "Checked"
          and report_details.status_text("checked", "de") == "geprüft"
          and report_details.status_text("odd", "en") == "Draft"
          and report_details.gap_text("task", "en") == "Task"
          and report_details.gap_text("task", "de") == "Aufgabenstellung"
          and set(report_details.GAP_EN) == set(report_details.GAP_DE),
          "report details: status and gap names in both languages")

    rb = report_builder
    check(rb._de is rl.num, "report_builder._de is report_lang.num")  # noqa
    with rl.use("en"):
        texts_en = rb._fluid_texts()  # noqa
        status_en = rb._status(True), rb._status(None)  # noqa
        event_en = rb._peak_event_de({"kind": 1, "month": 2, "year": 1})  # noqa
        violations_en = rb._violations_de([{"kind": "T_min", "value": 1.234, "limit": 2}])  # noqa
    texts_de = rb._fluid_texts()  # noqa
    # batch P1 (B-07b / OW-01): the broken fluid limit names its point
    check(violations_en == "fluid temperature at the BHE outlet 1.23 °C < T_min 2 °C"
          and rb._violations_de([{"kind": "T_min", "value": 1.234, "limit": 2}])  # noqa
          == "Fluidtemperatur am Sondenausgang 1,23 °C < T_min 2 °C",
          f"broken limits in both languages: {violations_en}")
    # batch P1 (V-09): the time axis in years as "[a]"
    check(texts_en["time"] == "Time [a]" and texts_de["time"] == "Zeit [a]"
          and texts_de["outlet"] == "Sondenausgang", "_fluid_texts in the report language")
    check(">met<" in status_en[0] and ">not assessed<" in status_en[1]
          and ">erfüllt<" in rb._status(True), "_status in both languages")  # noqa
    check(event_en == "heating peak in February, year 1"
          and rb._peak_event_de({"kind": 1, "month": 2, "year": 1}) == "Heizspitze im Februar, Jahr 1",  # noqa
          f"peak events: {event_en}")
    labels = _report_builder_labels()
    tree = ast.parse(open(os.path.join(ROOT, "gui/core/report_builder.py"), encoding="utf-8").read())
    found, wrong = set(), []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "T" and len(node.args) == 2
                and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in node.args)):
            german, english = node.args[0].value, node.args[1].value
            if english in CHART_LABELS:
                found.add(english)
                if labels.get(english) != german:
                    wrong.append(f"{english!r}: {german!r} != {labels.get(english)!r}")
    missing = sorted(CHART_LABELS - found)
    check(not missing and not wrong,
          f"the {len(found)} chart labels of report_builder: German as in app_de.ts "
          f"{wrong or ''}{missing or ''}")
    demand = {"source": "building", "cop": "4.5", "eer": "5.2"}
    en, de = (demand_model.conversion_text(demand, lang="en"),
              demand_model.conversion_text(demand, lang="de"))
    check("4.5" in en and "chiller" in en and "4,5" in de and "Kältemaschine" in de
          and de == demand_model.conversion_text(demand, german=True)
          and demand_model.cooling_text(demand, lang="en") == "chiller / reversible heat pump",
          f"demand_model in the report language: {en!r} / {de!r}")
    check(pipe_spacing.describe("70.5", "centre_adjacent", lang="en")
          == "70.5 mm (centre distance of adjacent pipes)"
          and pipe_spacing.describe("70.5", "centre_adjacent", lang="de")
          == "70,5 mm (Mittelpunktabstand benachbarter Rohre)"
          == pipe_spacing.describe("70,5", "centre_adjacent", german=True),
          "pipe_spacing.describe in the report language")
    project = {"photos": {"1": [{"data": "AAAA", "format": "png", "caption": "Bohrplatz"}]}}
    with rl.use("en"):
        parts_en = rb._photo_parts(project)  # noqa
    check(rb._photo_parts(project, systems=[2]) == [] and len(rb._photo_parts(project, systems=[1])) == 2  # noqa
          and "BHE system 1" in parts_en[0] and "Photo 1: Bohrplatz" in parts_en[1],
          "_photo_parts: the reported systems only, names in the report language")

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots()
    texts = {"area": "Freifläche", "boreholes": "EWS-Anlage 1", "neighbours": "Nachbaranlagen",
             "decimal": ","}
    others = [plots.SiteSystem([[100.0, 0.0], [110.0, 0.0]], ("N1", "N2"), muted=True),
              plots.SiteSystem([[0.0, 80.0]], ("C1",), color="#1565C0", label="EWS-Anlage 3"),
              plots.SiteSystem([[-50.0, -40.0]], ("N3",), muted=True)]
    found = plots.draw_site_plan(ax, [[0.0, 0.0], [6.0, 0.0]], ["S1", "S2"], texts=texts,
                                 others=others)
    labels = ax.get_legend_handles_labels()[1]
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    shown = [t.get_text() for t in ax.texts]
    plt.close(fig)
    check(labels.count("Nachbaranlagen") == 1 and "EWS-Anlage 3" in labels
          and x0 < -50 and x1 > 110 and y0 < -40 and y1 > 80
          and "C1" in shown and "N1" not in shown and found["pair"][2] == 6.0,
          f"draw_site_plan(others): one neighbour entry, IDs of the coloured system only, every "
          f"system inside the axes ({labels})")


# ---------------------------------------------------------------------------
# document (W2: report_doc's head and b8)
# ---------------------------------------------------------------------------
def check_document():
    print("\n3. Document head and tables (report_doc)", flush=True)
    from gui.core import project as pm
    from gui.core import run_cache

    bericht = build("bericht", every_part=True)
    kurz = build("kurzbericht")
    check('<meta name="ogs-footer"' in bericht and '<meta name="ogs-page-format"' in bericht
          and "@bottom-right" in bericht, "Bericht: both metas and the @bottom-right box")
    for name, text in (("Bericht", bericht), ("Kurzbericht", kurz)):
        tables = _tables(text)
        missing = [t["caption"][:30] for t in tables if "data-fit" not in t["attrs"]]
        check(tables and not missing, f"{name}: every table has data-fit {missing[:3] or ''}")
    variants = [t for t in _tables(bericht) if t["attrs"].get("data-part") == "b8_variants"]
    table = variants[0] if variants else None
    head = table["head"] if table else []
    regime = [r for r in (table or {}).get("rows", []) if r["cells"] and r["cells"][0][2] == "Regime"]
    check(table is not None and head[:3] == ["Kenngröße", "Aktuelle Ergebnisse (Vorzugsvariante)", "Variante B"]
          and len(head) == 4 and head[3].startswith("Variante C") and regime
          and all(c[2] in ("laminar", "turbulent") for c in regime[0]["cells"][1:]),
          f"b8 transposed: {head}")
    marked = re.search(r'<table[^>]*data-part="b8_variants".*?</table>', bericht, re.S)
    check(marked is not None and '<th class="recommended">' in marked.group(0)
          and '<td class="recommended">' in marked.group(0),
          "b8: the recommended column's th / td are marked")
    project, _states, run, _years, _details = s5()
    more = copy.deepcopy(project)
    for k, name in enumerate(("Variante D", "Variante E", "Variante F")):
        snapshot = pm.snapshot_of(more)
        snapshot["arrays"]["1"]["boundary"]["d_min"] = str(8 + k)
        pm.save_version(more, name, summary=run_cache.summary(run), run=run_cache.encode_run(run),
                        snapshot=snapshot)
    text = build("bericht", every_part=True, project=more)
    parts = [t for t in _tables(text) if t["attrs"].get("data-part") == "b8_variants"]
    check(len(parts) == 2 and parts[1]["caption"].strip().endswith("(Fortsetzung)")
          and len(parts[0]["head"]) == 5,
          f"b8 with 5 scenarios: {len(parts)} parts, the second '…(Fortsetzung)'")


# ---------------------------------------------------------------------------
# fit (Chromium)
# ---------------------------------------------------------------------------
def _measure(app, html_text):
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtWebEngineWidgets import QWebEngineView

    from gui.core import report_print
    from gui.dialogs.report_dialog import ReportDialog

    view = QWebEngineView()
    view.resize(1100, 900)
    view.show()
    loaded = {}
    view.loadFinished.connect(lambda ok: loaded.setdefault("ok", ok))
    temp = report_print.show_html(view, ReportDialog._preview_html(html_text), QUrl("file:///"))  # noqa
    _wait(app, lambda: "ok" in loaded, 60)
    box = {}
    loop = QEventLoop()
    view.page().runJavaScript(MEASURE_JS, 0, lambda result: (box.setdefault("r", result), loop.quit()))
    QTimer.singleShot(20000, loop.quit)
    loop.exec()
    view.close()
    view.deleteLater()
    report_print.remove_file(temp)
    return json.loads(box["r"]) if box.get("r") else None


def check_fit():
    print("\n4. Table fit in Chromium", flush=True)
    app = _app()
    from gui.core import report_builder, report_layout

    w1_css = "table.compact" not in report_builder.document_css()
    if w1_css:
        note("report.css has no fit rules yet (report_doc, W2): the check adds them")
    for name, document, every in (("Bericht", "bericht", True), ("Kurzbericht", "kurzbericht", False)):
        html_text = build(document, every_part=every)
        if 'data-fit="' not in html_text:
            note(f"{name}: build_html does not fit its tables yet (report_doc, W2): fit_tables here")
            html_text = report_layout.fit_tables(html_text)
        if w1_css:
            html_text = html_text.replace("</style>", FIT_RULES + "</style>", 1)
        t0 = time.perf_counter()
        rows = _measure(app, html_text)
        if not check(rows is not None, f"{name}: measured in Chromium"):
            continue
        inner = rows[0]["inner"] if rows else 178.0
        wide = [r for r in rows if r["width"] > MAX_TABLE_MM]
        check(not wide and abs(inner - 178.0) < 0.3,
              f"{name}: {len(rows)} tables, all ≤ {MAX_TABLE_MM} mm (text {inner:.1f} mm; widest "
              f"{max(r['width'] for r in rows):.1f} mm; {time.perf_counter() - t0:.1f} s) "
              f"{[(r['cap'][:30], round(r['width'], 1)) for r in wide] or ''}")
        whole = [r for r in rows if "breakall" not in r["cls"].split()]
        grown = [(r["cap"][:30], round(r["whole"], 1), r["cells"]) for r in whole
                 if r["whole"] > r["width"] + 0.1 or r["cells"]]
        check(not grown, f"{name}: with whole words no table grows and no cell overflows {grown or ''}")
        broken = [r for r in rows if "breakall" in r["cls"].split()]
        untransposed = [r for r in broken if r["part"] == "b8_variants" and "Regime" in html_text.split(
            'data-part="b8_variants"')[1].split("</thead>")[0]]
        if untransposed:
            note(f"{name}: the variant table is not transposed yet (report_doc, W2): it breaks words")
        rest = [r["cap"][:30] for r in broken if r not in untransposed]
        check(not rest, f"{name}: no table breaks words {rest or ''}")
        if document == "bericht":
            monthly = [r for r in rows if r["cap"].startswith("Monatswerte (")]
            check(monthly and all(r["fit"] == "8.5" for r in monthly),
                  f"Bericht: the monthly peak table at 8.5 pt ({[r['fit'] for r in monthly]})")
        steps = {}
        for r in rows:
            steps[r["fit"]] = steps.get(r["fit"], 0) + 1
        print(f"      {name}: font steps {steps}", flush=True)


# ---------------------------------------------------------------------------
# pdf (W3)
# ---------------------------------------------------------------------------
def check_pdf():
    print("\n5. PDF of the Kurzbericht", flush=True)
    _app()
    from gui.core import report_print

    kurz = build("kurzbericht", details=False)
    path = os.path.join(TMP, "kurzbericht.pdf")
    t0 = time.perf_counter()
    try:
        report_print.write_pdf(path, kurz)
    except RuntimeError as exc:
        check(False, f"Kurzbericht printed ({exc})")
        return
    document = _pdf_pages(path)
    pages = document.pageCount()
    check(3 <= pages <= 5, f"Kurzbericht PDF: {pages} pages (3-5; {time.perf_counter() - t0:.1f} s)")
    box = _ink_box_mm(document, 0)
    check(box is not None and box[0] >= 15.0 and box[1] <= 195.0,
          f"page 1's ink from {box[0]:.1f} to {box[1]:.1f} mm (15 … 195)" if box else "page 1 has ink")
    texts = _pdf_texts(path)
    check(f"Seite 1 von {pages}" in texts[0] and f"Seite {pages} von {pages}" in texts[-1],
          f"'Seite 1 von {pages}' on page 1, 'Seite {pages} von {pages}' on the last page")


# ---------------------------------------------------------------------------
# preview (W3)
# ---------------------------------------------------------------------------
def check_preview():
    print("\n6. Report window: the preview is the saved PDF", flush=True)
    app = _app()
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from gui.core import compute_bridge
    import gui.windows.project_window as project_window
    from gui.dialogs import report_dialog

    project, _states, run, _years, _details = s5()
    project_window.ComputeBridge = functools.partial(compute_bridge.ComputeBridge,
                                                     run_dir=os.path.join(TMP, "runs"))
    pw = project_window.ProjectWindow(copy.deepcopy(project), None)
    pw.resize(1400, 900)
    app.processEvents()
    saved = {}
    patched = (QFileDialog.getSaveFileName, QMessageBox.information, QMessageBox.critical)
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (os.path.join(TMP, "saved.pdf"), ""))
    QMessageBox.information = staticmethod(lambda *a, **k: saved.setdefault("info", a[2] if len(a) > 2 else ""))
    QMessageBox.critical = staticmethod(lambda *a, **k: saved.setdefault("error", a[2] if len(a) > 2 else ""))
    dlg = None
    try:
        pw._show_run(run)  # pylint: disable=protected-access
        dlg = report_dialog.ReportDialog(pw)
        dlg.resize(1400, 900)
        dlg.show()
        t0 = time.perf_counter()
        ready = _wait(app, dlg.preview_ready, 60)
        check(ready and dlg.preview_pdf() and dlg.preview_pages() >= 3,
              f"the PDF preview is ready ({dlg.preview_pages()} pages, {time.perf_counter() - t0:.1f} s)")
        if ready:
            group = getattr(dlg, "grp_format", None)  # the format buttons: PDF is the first
            if group is not None and group.button(0) is not None:
                group.button(0).setChecked(True)
            dlg.generate_report()
            app.processEvents()
            path = os.path.join(TMP, "saved.pdf")
            data = open(path, "rb").read() if os.path.exists(path) else b""
            check(data == dlg.preview_pdf() and _pdf_pages(path).pageCount() == dlg.preview_pages()
                  and "error" not in saved,
                  f"the saved PDF has the preview's bytes and page count ({len(data) // 1024} KB)")
            token = getattr(dlg, "_token", None)
            pages = dlg.preview_pages()
            dlg.set_part("b2_basis", False)
            again = _wait(app, lambda: getattr(dlg, "_token", None) != token and dlg.preview_ready(), 60)
            check(again and dlg.preview_pages() >= 1,
                  f"unticking a chapter prints a new preview ({pages} -> {dlg.preview_pages()} pages)")
    finally:
        QFileDialog.getSaveFileName, QMessageBox.information, QMessageBox.critical = patched
        if dlg is not None:
            dlg.done(0)
            dlg.deleteLater()
        pw._reset_project_state()  # pylint: disable=protected-access
        pw._closing_confirmed = True  # pylint: disable=protected-access  # rule 12: no question
        pw.close()
        app.processEvents()


# ---------------------------------------------------------------------------
# docx
# ---------------------------------------------------------------------------
def _png_b64(width, height, color, fmt="PNG"):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, fmt)
    return base64.b64encode(bytes(buffer.data())).decode("ascii")


def sample_html():
    """A synthetic English report with every element of the vocabulary (C8)."""
    from gui.core import report_builder, report_layout

    chart = _png_b64(800, 400, "#1565C0")
    photo = _png_b64(600, 1000, "#77AA99", "JPG")
    body = f"""
<div class="titlebar"><div class="company">Sample Planning Ltd</div><h1>Report on the geothermal design</h1>
<div class="sub">Sample project · Calculated on 2026-11-25</div></div>
<table class="titletable"><tbody><tr><td>Company</td><td>Version 1.0</td><td>Date</td><td>Draft</td></tr></tbody></table>
<h2 id="b1_summary">1&nbsp;&nbsp;Summary and design result</h2>
<p>For <b>Sample</b>, 2 BHE systems were calculated together; <i>this report</i> covers both.<br>Second line
with <span class="pass">met</span>, <span class="fail">not met</span>, <span class="na">not assessed</span>,
<span class="todo">[To be completed: Task]</span> and <span class="muted">muted</span>.</p>
<p class="todo">[To be completed: Scope, data status and assumptions]</p>
<h3>BHE system 1</h3><h4 class="keep-next">Inputs</h4>
<div class="tcap keep-next">Table 1: Result block</div>
<table data-part="b1_result"><colgroup><col style="width:34%"/><col style="width:33%"/><col style="width:33%"/></colgroup>
<thead><tr><th>Parameter</th><th>BHE system 1</th><th>BHE system 2</th></tr></thead><tbody>
<tr><td>Number of BHEs</td><td>25</td><td>8</td></tr><tr><td>Length</td><td>50 m</td><td>100 m</td></tr></tbody></table>
<div class="tcap keep-next">Table 2: Energy balance</div>
<table><thead><tr><th>Month</th><th>Heat [MWh]</th><th>Peak [kW]</th><th>Cooling [MWh]</th></tr></thead><tbody>
<tr class="group"><th colspan="4">BHE system 1</th></tr>
<tr><td>January</td><td>12.5</td><td>40.0</td><td>0.0</td></tr><tr><td>February</td><td>11.0</td><td>38.5</td><td>0.0</td></tr>
<tr class="group"><th colspan="4">BHE system 2</th></tr>
<tr><td>January</td><td>4.5</td><td>15.0</td><td>0.0</td></tr></tbody></table>
<div class="tcap keep-next">Table 3: Variants examined</div>
<table data-part="b8_variants"><thead><tr><th>Parameter</th><th class="recommended">Current results (recommended variant)</th><th>Variant B</th></tr></thead><tbody>
<tr><td>Regime</td><td class="recommended">turbulent</td><td>laminar</td></tr>
<tr><td>Status</td><td class="recommended">met (not converged)</td><td>met</td></tr></tbody></table>
<div class="tcap keep-next">Table 4: Comparison of variants</div>
<table><thead><tr><th>Variant</th><th>n × L</th><th>T_min [°C]</th><th>T_max [°C]</th><th>Status</th></tr></thead><tbody>
<tr class="recommended"><td>Current results</td><td>25 × 50 m</td><td>2.89</td><td>37.30</td><td>met</td></tr>
<tr><td>Variant B</td><td>25 × 52 m</td><td>3.10</td><td>36.90</td><td>met</td></tr></tbody></table>
<figure class="chart" data-part="b9_fluid"><img src="data:image/png;base64,{chart}" style="width:150.0mm" alt=""/>
<div class="cap">Figure 1: Fluid temperatures over the simulation period</div></figure>
<div class="note"><b>Caution:</b> the lowest fluid temperature is close to the freezing point.</div>
<ul class="notes"><li>Note one</li><li>Note two with <b>bold</b></li></ul>
<div class="validity"><div class="vtitle">Validity conditions</div><p class="vsys"><b>BHE system 1</b></p>
<ul><li>Flow rate at least 1.2 m³/h per BHE</li><li>Loads as in table 2</li></ul>
<p class="vsys"><b>All BHE systems</b></p><ul><li>Ground as in chapter 5</li></ul></div>
<h2 id="b_annex" class="annex-start">Annexes</h2>
<figure class="photo"><img src="data:image/jpeg;base64,{photo}" alt=""/><div class="cap">Photo 1: Drilling site</div></figure>
<table class="release"><tbody><tr><td>Prepared</td><td></td></tr><tr><td>Checked</td><td></td></tr></tbody></table>
<footer>OptiGeoS · Sample · Report · version 1.0 · Draft · created on 2026-11-25</footer>
"""
    footer = "Sample project · Report · version 1.0 · Draft"
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="author" content="A. Author">'
        f'<meta name="ogs-footer" content="{footer}">'
        '<meta name="ogs-page-format" content="Page %1 of %2">'
        "<title>Sample – Report</title>"
        f"<style>{report_builder.document_css()}"
        f"{report_layout.page_css(footer, 'Page %1 of %2')}</style></head>"
        f'<body class="ogs-report">{report_layout.fit_tables(body)}</body></html>'
    ), footer


def _docx_facts(path):
    """Section, footer, styles, pictures and table facts of a written DOCX."""
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Mm

    doc = Document(path)
    section = doc.sections[0]
    footer_xml = section.footer._element.xml  # pylint: disable=protected-access
    tables = []
    for tbl in doc.element.body.iterchildren(qn("w:tbl")):
        description = tbl.find(".//" + qn("w:tblDescription"))
        if description is not None and description.get(qn("w:val"), "").startswith("ogs-box"):
            continue
        grid = [int(col.get(qn("w:w"))) for col in tbl.find(qn("w:tblGrid")).findall(qn("w:gridCol"))]
        cells = []
        for r, tr in enumerate(tbl.findall(qn("w:tr"))):
            for tc in tr.findall(qn("w:tc")):
                shade = tc.find(qn("w:tcPr") + "/" + qn("w:shd"))
                span = tc.find(qn("w:tcPr") + "/" + qn("w:gridSpan"))
                runs = tc.findall(".//" + qn("w:r"))
                sizes = {int(s.get(qn("w:val"))) for s in tc.findall(".//" + qn("w:sz"))}
                bold = all(r_.find(qn("w:rPr") + "/" + qn("w:b")) is not None for r_ in runs if
                           "".join(t.text or "" for t in r_.findall(qn("w:t"))).strip())
                cells.append({"row": r, "fill": None if shade is None else shade.get(qn("w:fill")),
                              "span": 1 if span is None else int(span.get(qn("w:val"))),
                              "bold": bold, "sizes": sizes,
                              "text": "".join(t.text or "" for t in tc.iter(qn("w:t")))})
        tables.append({"width_mm": sum(grid) / 1440 * 25.4, "cells": cells, "cols": len(grid)})
    lang = doc.styles["Normal"].element.find(".//" + qn("w:lang"))
    return {
        "page": (section.page_width, section.page_height),
        "margins": (section.top_margin, section.right_margin, section.bottom_margin, section.left_margin),
        "mm": Mm,
        "footer_xml": footer_xml,
        "pictures": len(doc.inline_shapes),
        "tables": tables,
        "lang": None if lang is None else lang.get(qn("w:val")),
        "core": doc.core_properties,
        "break_before": len(doc.element.body.findall(".//" + qn("w:pageBreakBefore"))),
    }


def _docx_common(name, html_text, path, footer_text):
    """The checks every written DOCX passes."""
    from gui.core import report_docx, report_layout

    fitted = report_layout.fit_tables(html_text)
    html_blocks = report_docx.html_blocks(fitted)
    docx_blocks = report_docx.docx_blocks(path)
    first = next((k for k, (a, b) in enumerate(zip(html_blocks, docx_blocks)) if a != b), None)
    kinds = {}
    for block in html_blocks:
        kinds[block[0]] = kinds.get(block[0], 0) + 1
    check(html_blocks == docx_blocks,
          f"{name}: html_blocks == docx_blocks ({kinds})" + (
              "" if first is None else f"; first difference {str(html_blocks[first])[:120]} / "
              f"{str(docx_blocks[first])[:120]}") + (
              "" if len(html_blocks) == len(docx_blocks) else f"; {len(html_blocks)} / {len(docx_blocks)}"))
    facts = _docx_facts(path)
    mm = facts["mm"]
    top, right, bottom, left = report_layout.PAGE_MARGINS_MM
    # Word stores twips: compare within 0.05 mm
    check(all(abs(a - mm(b)) < mm(0.05) for a, b in zip(facts["page"], (210, 297)))
          and all(abs(a - mm(b)) < mm(0.05) for a, b in zip(facts["margins"], (top, right, bottom, left))),
          f"{name}: A4 with the margins 18/16/20/16 mm")
    xml = facts["footer_xml"]
    check('w:instr=" PAGE "' in xml and 'w:instr=" NUMPAGES "' in xml
          and (not footer_text or footer_text in xml),
          f"{name}: the footer with PAGE / NUMPAGES fields and its text")
    check(facts["pictures"] == len(re.findall(r"<img\b", html_text)),
          f"{name}: {facts['pictures']} pictures = the images of the HTML")
    widths = [round(t["width_mm"], 1) for t in facts["tables"]]
    check(facts["tables"] and all(abs(w - 178.0) <= 0.5 for w in widths),
          f"{name}: every table 178 ± 0.5 mm wide ({sorted(set(widths))})")
    html_tables = re.findall(r"<table\b[^>]*>", fitted)
    small = [k for k, t in enumerate(html_tables) if 'data-fit="8.5"' in t]
    ok = all(k < len(facts["tables"]) and all(c["sizes"] <= {17} and c["sizes"] for c in facts["tables"][k]["cells"]
                                             if c["text"].strip()) for k in small)
    check(ok, f"{name}: the runs of the {len(small)} table(s) at 8.5 pt are 8.5 pt")
    recommended = len(re.findall(r"<t[dh]\b[^>]*class=\"recommended\"", fitted))
    for row in re.findall(r'<tr class="recommended">(.*?)</tr>', fitted, re.S):
        recommended += len(re.findall(r"<t[dh]\b", row))
    shaded = [c for t in facts["tables"] for c in t["cells"] if c["fill"] == "EEF4E2"]
    check(len(shaded) == recommended and all(c["bold"] for c in shaded),
          f"{name}: the {recommended} recommended cells shaded EEF4E2 and bold ({len(shaded)})")
    return facts


def check_docx():
    print("\n7. DOCX from the same HTML", flush=True)
    _app()
    try:
        import docx  # noqa: F401
    except ImportError:
        note("python-docx is not installed: DOCX not checked")
        return
    from gui.core import report_docx

    sample, footer = sample_html()
    path = os.path.join(TMP, "sample.docx")
    t0 = time.perf_counter()
    report_docx.write_docx(path, sample)
    facts = _docx_common("sample (C8)", sample, path, footer)
    print(f"      sample written in {time.perf_counter() - t0:.2f} s", flush=True)
    groups = [c for t in facts["tables"] for c in t["cells"] if c["text"].startswith("BHE system")
              and c["span"] > 1]
    check(len(groups) == 2 and all(c["span"] == 4 and c["fill"] == "F0F2F5" and c["bold"] for c in groups),
          "sample: the group rows are one merged cell across the table, shaded and bold")
    kv = facts["tables"][1] if len(facts["tables"]) > 1 else None
    check(kv is not None and kv["cols"] == 3, "sample: a key-value table with two value columns")
    core = facts["core"]
    check(facts["lang"] == "en-GB" and core.title == "Sample – Report"
          and core.subject == "Report on the geothermal design" and core.author == "A. Author",
          f"sample: English (w:lang {facts['lang']}), title, subject, author")
    check(facts["break_before"] >= 1, "sample: the annexes start on a new page")
    check('Page </w:t>' in facts["footer_xml"] and ' of </w:t>' in facts["footer_xml"],
          "sample: the footer reads 'Page n of N'")
    from docx import Document
    from docx.shared import Mm

    doc = Document(path)
    photo = [s for s in doc.inline_shapes if s.height > Mm(100)]
    check(photo and all(s.height <= Mm(120.5) and s.width <= Mm(178.5) for s in photo),
          "sample: the portrait photo at most 120 mm high")
    styles = [p.style.name for p in doc.paragraphs]
    check(styles.count("List Bullet") >= 2, "sample: the notes as bullet paragraphs")

    for name, document, every in (("Bericht", "bericht", True), ("Kurzbericht", "kurzbericht", False)):
        html_text = build(document, every_part=every)
        path = os.path.join(TMP, f"{document}.docx")
        t0 = time.perf_counter()
        report_docx.write_docx(path, html_text)
        seconds = time.perf_counter() - t0
        footer = re.search(r'<meta name="ogs-footer" content="([^"]*)"', html_text)
        _docx_common(name, html_text, path, footer.group(1) if footer else "")
        print(f"      {name}: {seconds:.1f} s, {os.path.getsize(path) // 1024} KB", flush=True)


# ---------------------------------------------------------------------------
# details (W3), requirements (finish)
# ---------------------------------------------------------------------------
def check_details():
    print("\n8. Report details window", flush=True)
    _app()
    from gui.dialogs.report_details_dialog import ReportDetailsDialog

    dlg = ReportDetailsDialog(None)
    size = dlg.size()
    check(not dlg.layout().hasHeightForWidth() and (size.width(), size.height()) == (780, 660),
          f"ReportDetailsDialog: no height-for-width, {size.width()} x {size.height()}")
    dlg.deleteLater()


def check_requirements():
    print("\n9. requirements.txt", flush=True)
    text = open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8").read()
    check(re.search(r"^\s*python-docx\s*[>=~]", text, re.M) is not None,
          "requirements.txt: python-docx is required (an uncommented line)")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--part", default=",".join(PARTS),
                        help="comma-separated parts: " + ", ".join(PARTS))
    args = parser.parse_args()
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        print(f"unknown part(s): {unknown}")
        return 2
    t0 = time.perf_counter()
    try:
        for part in PARTS:
            if part in parts:
                globals()[f"check_{part}"]()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"\n{time.perf_counter() - t0:.0f} s")
    if FAILED:
        print(f"{len(FAILED)} check(s) failed:")
        for what in FAILED:
            print(f"  - {what}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
