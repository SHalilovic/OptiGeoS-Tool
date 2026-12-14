# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The PDF user manual from its Markdown text (German and English).

    python -B scripts/manual/build_pdf.py de
    python -B scripts/manual/build_pdf.py en
    python -B scripts/manual/build_pdf.py de --md some.md --out some.pdf [--html some.html]

``de`` reads ``docs/manual/pdf/handbuch_de.md`` and writes
``docs/manual/OptiGeoS_Benutzerhandbuch.pdf``; ``en`` reads ``user_manual_en.md`` and writes
``OptiGeoS_User_Manual.pdf``.  The Markdown becomes HTML (a small converter for the subset
described below, no new dependency), the HTML an A4 PDF with the report's printer
(:func:`gui.core.report_print.write_pdf`, Qt WebEngine) and the report's page
(:func:`gui.core.report_layout.page_css`: A4, the report's margins, the running footer
"OptiGeoS – Benutzerhandbuch" bottom left and "Seite n von N" / "Page n of N" bottom
right).  The PDF has a title page with the app logo, a table of contents with page numbers
(the document is printed twice: the first print tells on which page each heading is) and
numbered figure captions.

**The Markdown subset** is described in :mod:`gui.core.manual_markup`, whose converter
makes the HTML (picture paths relative to the Markdown file; the same text is the in-app
manual, :mod:`gui.dialogs.manual_dialog`).  The source files are
:func:`gui.core.paths.manual_path`.

Every run checks the result: the pictures referenced exist (a missing one is an error), no
text holds a user profile path (``C:\\Users\\…``).
"""

from __future__ import annotations

import base64
import html
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
# pylint: disable=wrong-import-position
from gui.core import paths  # noqa: E402
from gui.core.manual_markup import TEXTS, Converter  # noqa: E402

DOCS = os.path.join(ROOT, "docs", "manual")
#: the Markdown sources, the same files the manual window shows
SOURCES = {lang: paths.manual_path(lang) for lang in ("de", "en")}
OUTPUTS = {"de": os.path.join(DOCS, "OptiGeoS_Benutzerhandbuch.pdf"),
           "en": os.path.join(DOCS, "OptiGeoS_User_Manual.pdf")}
LOGO = os.path.join(ROOT, "gui", "resources", "images", "logo.svg")
LOGO_PNG = os.path.join(ROOT, "gui", "resources", "images", "logo.png")

#: a user profile path (never in the manual)
PROFILE_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+", re.I)


class ManualError(Exception):
    """The Markdown cannot be built (a picture is missing, a private path, …)."""


# ---------------------------------------------------------------------------------------
# the document
# ---------------------------------------------------------------------------------------
CSS = """
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10.5pt; line-height: 1.45;
       color: #1E293B; margin: 0; }
h1, h2, h3, h4 { color: #0F172A; line-height: 1.25; break-after: avoid; page-break-after: avoid;
                 position: relative; }
h1 { font-size: 20pt; color: #3E6313; margin: 0 0 6mm 0; padding-bottom: 2mm;
     border-bottom: 1.2pt solid #3E6313; }
h1.chapter { break-before: page; page-break-before: always; }
h2 { font-size: 14pt; margin: 7mm 0 2.5mm 0; color: #3E6313; }
h3 { font-size: 11.5pt; margin: 5mm 0 2mm 0; }
h4 { font-size: 10.5pt; margin: 4mm 0 1.5mm 0; }
.num { display: inline-block; min-width: 9mm; }
h1 .num { min-width: 12mm; }  /* two-digit chapter numbers keep a gap to the title */
h2 .num { min-width: 13mm; }
.mark { position: absolute; left: 0; top: 0; font-size: 2px; line-height: 2px; color: #FEFEFE; }
p { margin: 0 0 2.6mm 0; orphans: 3; widows: 3; }
ul, ol { margin: 0 0 3mm 0; padding-left: 7mm; }
li { margin: 0 0 1.2mm 0; }
li > ul, li > ol { margin: 1.2mm 0 0 0; }
a { color: #2F5A0F; text-decoration: none; }
code { font-family: Consolas, "Courier New", monospace; font-size: 9.5pt; background: #F1F5F9;
       padding: 0 1mm; border-radius: 1mm; }
pre { font-family: Consolas, "Courier New", monospace; font-size: 9pt; background: #F1F5F9;
      padding: 3mm; border-radius: 1.5mm; white-space: pre-wrap; break-inside: avoid; }
figure { margin: 4mm 0 5mm 0; text-align: center; break-inside: avoid; page-break-inside: avoid; }
figure img { max-width: 100%; max-height: 228mm; height: auto; border: 0.4pt solid #CBD5E1;
             box-sizing: border-box; }
figcaption { font-size: 9pt; color: #475569; margin-top: 1.8mm; text-align: center;
             break-before: avoid; page-break-before: avoid; }
.fignum { font-weight: 600; color: #334155; }
.missing { border: 1pt dashed #B91C1C; color: #B91C1C; padding: 10mm; }
table { border-collapse: collapse; width: 100%; margin: 2mm 0 4mm 0; font-size: 9.5pt;
        break-inside: auto; }
thead { display: table-header-group; }
tr { break-inside: avoid; page-break-inside: avoid; }
th, td { border: 0.5pt solid #CBD5E1; padding: 1.4mm 2mm; text-align: left; vertical-align: top; }
th { background: #EEF2E6; color: #1E293B; font-weight: 600; }
table.compact th, table.compact td { padding: 1mm 1.2mm; }
table.breakall td { word-break: break-all; }
blockquote { margin: 0 0 3mm 0; padding: 0 0 0 5mm; border-left: 1pt solid #CBD5E1;
             color: #334155; }
.box { margin: 3mm 0 4mm 0; padding: 2.6mm 3.6mm 0.6mm 3.6mm; border-radius: 1.6mm;
       border-left: 1.6mm solid; break-inside: avoid; page-break-inside: avoid; }
.box.tip { background: #EEF6E8; border-color: #3E6313; }
.box.note { background: #EAF2FB; border-color: #2B6CB0; }
.box.warn { background: #FFF7E0; border-color: #B7791F; }
.boxlabel { font-weight: 700; }
.box.tip .boxlabel { color: #2F5A0F; }
.box.note .boxlabel { color: #1E4E8C; }
.box.warn .boxlabel { color: #8A5A00; }
.pagebreak { break-after: page; page-break-after: always; }
/* title page */
.titlepage { height: 245mm; display: flex; flex-direction: column; justify-content: center;
             align-items: flex-start; break-after: page; page-break-after: always; }
.titlepage img { width: 105mm; margin-bottom: 18mm; }
.titlepage .title { font-size: 28pt; font-weight: 700; color: #0F172A; line-height: 1.2;
                    border-bottom: 2pt solid #3E6313; padding-bottom: 4mm; margin-bottom: 5mm; }
.titlepage .subtitle { font-size: 15pt; color: #3E6313; margin-bottom: 14mm; }
.titlepage .version { font-size: 11pt; color: #475569; }
/* contents */
.toc { break-after: page; page-break-after: always; }
.toc h1 { break-before: auto; page-break-before: auto; }
.toc .entry { display: flex; align-items: baseline; margin: 0; }
.toc .entry.l1 { font-weight: 600; margin-top: 3mm; font-size: 11pt; }
.toc .entry.l2 { padding-left: 9mm; font-size: 10pt; margin-top: 0.8mm; }
.toc .entry .t { flex: 0 1 auto; }
.toc .entry .t .num { min-width: 9mm; }
.toc .entry.l2 .t .num { min-width: 12mm; }
.toc .entry .dots { flex: 1 1 auto; border-bottom: 0.6pt dotted #94A3B8; margin: 0 2mm;
                    transform: translateY(-1mm); }
.toc .entry .p { flex: 0 0 10mm; text-align: right; }
.toc a { color: inherit; }
"""

#: the footer boxes stay empty on the title page
FIRST_PAGE_CSS = """
@page :first {
    @bottom-left { content: none; }
    @bottom-right { content: none; }
}
"""


def _logo_uri():
    for path, mime in ((LOGO, "image/svg+xml"), (LOGO_PNG, "image/png")):
        if os.path.isfile(path):
            with open(path, "rb") as handle:
                return f"data:{mime};base64,{base64.b64encode(handle.read()).decode('ascii')}"
    return None


def _toc_html(headings, pages, lang):
    rows = []
    for level, number, text, anchor in headings:
        page = pages.get(anchor)
        shown = str(page) if page is not None else "000"
        # an unnumbered section (the appendix's "A Begriffe") lines up with the numbered ones
        num = f'<span class="num">{html.escape(number)}</span>' if number or level == 2 else ""
        label = re.sub(r"<[^>]+>", "", Converter("", "", lang).inline(text))
        rows.append(
            f'<div class="entry l{level}"><span class="t"><a href="#{anchor}">{num}{label}</a>'
            f'</span><span class="dots"></span><span class="p">{shown}</span></div>'
        )
    title = html.escape(TEXTS[lang]["contents"])
    return f'<div class="toc"><h1>{title}</h1>{"".join(rows)}</div>'


def build_html(text, base_dir, lang, pages=None, marks=False):
    """``(html, converter)`` of the Markdown ``text``: the title page, the contents (with
    ``pages``: anchor -> page number; None: placeholders) and the body; ``marks`` keeps
    the hidden heading marks (``§§hN§§``, read back from the first print)."""
    from gui.core import report_layout  # pylint: disable=import-outside-toplevel

    conv = Converter(text, base_dir, lang)
    body = conv.convert()
    texts = TEXTS[lang]
    title = conv.meta.get("title") or texts["title"]
    subtitle = conv.meta.get("subtitle", "")
    version = conv.meta.get("version", "")
    logo = _logo_uri()
    title_page = (
        '<div class="titlepage">'
        + (f'<img src="{logo}" alt=""/>' if logo else "")
        + f'<div class="title">{html.escape(title)}</div>'
        + (f'<div class="subtitle">{html.escape(subtitle)}</div>' if subtitle else "")
        + (f'<div class="version">{html.escape(version)}</div>' if version else "")
        + "</div>"
    )
    if marks:
        body = re.sub(r'<span class="mark" data-mark="(h\d+)"></span>',
                      r'<span class="mark">§§\1§§</span>', body)
    else:
        body = re.sub(r'<span class="mark" data-mark="h\d+"></span>', "", body)
    toc = _toc_html(conv.headings, pages or {}, lang)
    page_rule = report_layout.page_css(conv.meta.get("footer") or texts["footer"], texts["page"])
    document = (
        f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title>"
        f"<style>{CSS}\n{page_rule}\n{FIRST_PAGE_CSS}</style></head>"
        f"<body>{title_page}{toc}{report_layout.fit_tables(body)}</body></html>"
    )
    return document, conv


def pdf_pages_text(path):
    """The text of every page of the PDF ``path`` (QtPdf)."""
    from PySide6.QtPdf import QPdfDocument  # pylint: disable=import-outside-toplevel

    doc = QPdfDocument()
    doc.load(path)
    texts = [doc.getAllText(page).text() for page in range(doc.pageCount())]
    doc.close()
    return texts


def heading_pages(path):
    """``{anchor: page number}`` from the hidden marks of a first print."""
    pages = {}
    for number, text in enumerate(pdf_pages_text(path), start=1):
        for anchor in re.findall(r"§§(h\d+)§§", text):
            pages.setdefault(anchor, number)
    return pages


def _app():
    """A QApplication for Qt WebEngine (offscreen unless a platform is set)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")
    # pylint: disable=import-outside-toplevel
    import PySide6.QtWebEngineWidgets  # noqa: F401  # pylint: disable=unused-import
    from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv[:1])
    settings = QWebEngineProfile.defaultProfile().settings()
    for name, family in (("StandardFont", "Times New Roman"), ("SerifFont", "Times New Roman"),
                         ("SansSerifFont", "Arial"), ("FixedFont", "Consolas")):
        settings.setFontFamily(getattr(QWebEngineSettings.FontFamily, name), family)
    return app


def build(lang, md_path, out_path, html_path=None):
    """Build the PDF ``out_path`` from ``md_path``; returns a summary dict."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from gui.core.report_print import write_pdf  # pylint: disable=import-outside-toplevel

    with open(md_path, encoding="utf-8-sig") as handle:
        text = handle.read()
    if PROFILE_PATH.search(text):
        raise ManualError(f"{md_path} holds a user profile path")
    base_dir = os.path.dirname(os.path.abspath(md_path))
    _app()
    # first print: the pages of the headings (hidden marks), the contents with placeholders
    document, conv = build_html(text, base_dir, lang, pages=None, marks=True)
    if conv.missing:
        raise ManualError("missing: " + ", ".join(conv.missing))
    folder = tempfile.mkdtemp(prefix="optigeos_manual_")
    first = os.path.join(folder, "first.pdf")
    write_pdf(first, document)
    pages = heading_pages(first)
    # second print: the contents with the page numbers (the layout is the same)
    document, conv = build_html(text, base_dir, lang, pages=pages, marks=False)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    write_pdf(out_path, document)
    if html_path:
        with open(html_path, "w", encoding="utf-8") as handle:
            handle.write(document)
    first_count = len(pdf_pages_text(first))
    final_text = pdf_pages_text(out_path)
    for name in os.listdir(folder):
        os.remove(os.path.join(folder, name))
    os.rmdir(folder)
    unplaced = [anchor for _l, _n, _t, anchor in conv.headings if anchor not in pages]
    joined = "\n".join(final_text)
    if PROFILE_PATH.search(joined):
        raise ManualError(f"{out_path}: the text holds a user profile path")
    return {
        "pages": len(final_text),
        "pages_first": first_count,
        "headings": len(conv.headings),
        "headings_without_page": unplaced,
        "figures": len(conv.pictures),
        "pictures": sorted(set(conv.pictures)),
        "size_kb": os.path.getsize(out_path) / 1024,
    }


def main(argv):
    """Build the PDF of the language in ``argv[0]`` (see the module text)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if not argv or argv[0] not in ("de", "en"):
        raise SystemExit("usage: build_pdf.py <de|en> [--md FILE] [--out FILE] [--html FILE]")
    lang = argv[0]

    def option(name, default):
        return argv[argv.index(name) + 1] if name in argv else default

    md_path = option("--md", SOURCES[lang])
    out_path = option("--out", OUTPUTS[lang])
    html_path = option("--html", None)
    if not os.path.isfile(md_path):
        raise SystemExit(f"{md_path} not found")
    try:
        info = build(lang, md_path, out_path, html_path)
    except ManualError as exc:
        print(f"FAIL  {exc}", flush=True)
        sys.stdout.flush()
        os._exit(1)  # pylint: disable=protected-access
    inside = os.path.abspath(out_path).startswith(ROOT)
    rel = os.path.relpath(out_path, ROOT) if inside else os.path.basename(out_path)
    print(f"ok    {rel}: {info['pages']} pages, {info['figures']} figures "
          f"({len(info['pictures'])} pictures), {info['headings']} headings in the contents, "
          f"{info['size_kb']:.0f} kB", flush=True)
    if info["pages"] != info["pages_first"]:
        print(f"note  the first print had {info['pages_first']} pages: "
              "check the contents' page numbers")
    if info["headings_without_page"]:
        print(f"note  headings without a page number: {info['headings_without_page']}")
    sys.stdout.flush()
    # Qt WebEngine may crash at teardown: leave at once
    os._exit(0)  # pylint: disable=protected-access


if __name__ == "__main__":
    main(sys.argv[1:])
