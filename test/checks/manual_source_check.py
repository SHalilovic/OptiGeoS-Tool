# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the single manual source (batch P2, decision 13 C; about 15 s, no
Qt WebEngine): the manual window and the PDF manual come from the same Markdown.

    python -B test/checks/manual_source_check.py

1. Sources: ``docs/manual/manual_de.md`` / ``manual_en.md`` are gone;
   ``paths.manual_path(lang)`` exists, is ``scripts/manual/build_pdf.py``'s
   ``SOURCES[lang]`` and lies in ``docs/manual/pdf/``; an unknown code gives English.
2. Per language: every picture ``![…](…)`` of the Markdown exists; no numbered list item
   has a number of 100 or more (a wrapped line that starts with "25833) …" would become a
   list item); no user profile path.
3. ``ManualDialog(None, language=lang)`` (offscreen, 900 × 820): shows that language and
   file; one image per figure line, each loads, each at most its natural width and the
   text width; the plain text holds no Markdown left-overs (``**``, ``@fig``, ``{width``,
   ``{#``, ``{-}``, ``<!--``, ``](img/``); one contents link ``#hN`` per chapter and
   section of the converter; following the last contents link and every figure reference
   ``#fig-…`` scrolls the text; the links are brand coloured.
4. After ``resize(560, 700)`` and ``_fit()`` every picture is at most the new text width.
5. ``build_pdf.build_html`` (the PDF's HTML) has no missing picture and the same figure and
   heading counts as the window.
6. Merge guard: eight facts of the former in-app manual per language are in the source.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts", "manual"))
TMP = tempfile.mkdtemp(prefix="optigeos_manual_check_")
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(TMP, "data"))
os.environ.setdefault("OPTIGEOS_LOG_DIR", os.path.join(TMP, "logs"))

FAILED = []

#: facts that only the former in-app manual had (merged into the single source)
MERGED = {
    "en": ["E-INP", "(730 h − d)", "tile_cache", "Pipe distance measured as",
           "Repeat the last year", "Updating the preview", "0.5 %", "Re 2126"],
    "de": ["E-INP", "(730 h − d)", "tile_cache", "Bezug des Rohrabstands",
           "Letztes Jahr für die Jahre", "Vorschau wird aktualisiert", "0,5 %", "Re 2126"],
}
LEFTOVERS = ("**", "@fig", "{width", "{#", "{-}", "<!--", "](img/")
_PICTURE = re.compile(r"^!\[[^\]]*\]\(([^)\s]+)\)")
_NUMBERED = re.compile(r"^\s*(\d+)[.)]\s+")


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return ok


def _images(document):
    """``[(name, width)]`` of every image fragment of ``document``."""
    found = []
    block = document.firstBlock()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            if fragment.isValid() and fragment.charFormat().isImageFormat():
                fmt = fragment.charFormat().toImageFormat()
                found.append((fmt.name(), fmt.width()))
            it += 1
        block = block.next()
    return found


def _links(document):
    """``[(href, foreground name, underlined)]`` of every link fragment."""
    found = []
    block = document.firstBlock()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            fmt = fragment.charFormat()
            if fragment.isValid() and fmt.isAnchor() and fmt.anchorHref():
                found.append((fmt.anchorHref(), fmt.foreground().color().name(),
                              fmt.fontUnderline()))
            it += 1
        block = block.next()
    return found


def check_sources():
    from gui.core import paths
    import build_pdf

    print("\n1 sources")
    for name in ("manual_de.md", "manual_en.md"):
        check(not os.path.exists(os.path.join(ROOT, "docs", "manual", name)),
              f"1 docs/manual/{name} is gone")
    pdf_dir = os.path.join(ROOT, "docs", "manual", "pdf")
    for lang in ("de", "en"):
        path = paths.manual_path(lang)
        check(os.path.isfile(path), f"1 {lang}: {os.path.relpath(path, ROOT)} exists")
        check(os.path.normcase(path) == os.path.normcase(build_pdf.SOURCES[lang]),
              f"1 {lang}: the window and build_pdf read the same file")
        check(os.path.normcase(os.path.dirname(path)) == os.path.normcase(pdf_dir),
              f"1 {lang}: the source lies in docs/manual/pdf/")
    check(paths.manual_path("xx") == paths.manual_path("en"), "1 an unknown code gives English")


def check_markdown(lang):
    from gui.core import paths
    import build_pdf

    print(f"\n2 Markdown ({lang})")
    path = paths.manual_path(lang)
    with open(path, encoding="utf-8-sig") as handle:
        text = handle.read()
    base = os.path.dirname(path)
    pictures = [m.group(1) for m in (_PICTURE.match(line.strip()) for line in text.splitlines()) if m]
    missing = [p for p in pictures if not os.path.isfile(os.path.normpath(os.path.join(base, p)))]
    check(pictures and not missing, f"2 {lang}: all {len(pictures)} pictures exist {missing[:5]}")
    traps = [line.strip()[:60] for line in text.splitlines()
             if _NUMBERED.match(line) and int(_NUMBERED.match(line).group(1)) >= 100]
    check(not traps, f"2 {lang}: no numbered list item of 100 or more {traps[:5]}")
    check(not build_pdf.PROFILE_PATH.search(text), f"2 {lang}: no user profile path")
    return text, base, len(pictures)


def check_window(app, lang, text, base, n_pictures):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QColor, QImageReader, QTextDocument

    from gui.dialogs.manual_dialog import ManualDialog, manual_html
    from gui.style import C
    import build_pdf

    print(f"\n3 window ({lang})")
    dialog = ManualDialog(None, language=lang)
    dialog.resize(900, 820)
    dialog.show()
    app.processEvents()
    dialog._fit()  # pylint: disable=protected-access
    from gui.core import paths

    check(dialog.language == lang and dialog.path is not None
          and os.path.normcase(dialog.path) == os.path.normcase(paths.manual_path(lang)),
          f"3 {lang}: the window shows the {lang} source ({dialog.language})")
    document = dialog.browser.document()
    images = _images(document)
    check(len(images) == n_pictures, f"3 {lang}: {len(images)} pictures for {n_pictures} figure lines")
    figures = dialog._figures  # pylint: disable=protected-access
    width = dialog.text_width()
    bad_load, too_wide = [], []
    for name, shown in images:
        path = figures.get(name, (None, 0))[0]
        resource = document.resource(QTextDocument.ResourceType.ImageResource, QUrl(name))
        if path is None or resource is None or (hasattr(resource, "isNull") and resource.isNull()):
            bad_load.append(os.path.basename(name))
            continue
        natural = QImageReader(path).size().width()
        if shown > natural + 0.5 or shown > width + 0.5 or shown <= 0:
            too_wide.append((os.path.basename(path), shown, natural, width))
    check(not bad_load, f"3 {lang}: every picture loads {bad_load[:5]}")
    check(not too_wide, f"3 {lang}: every picture at most its natural width and the text width ({width} px) {too_wide[:3]}")
    plain = document.toPlainText()
    left = [s for s in LEFTOVERS if s in plain]
    check(not left, f"3 {lang}: no Markdown left in the text {left}")

    _html, conv = manual_html(text, base, lang)
    links = _links(document)
    contents = [href for href, _c, _u in links if re.fullmatch(r"#h\d+", href)]
    check(len(contents) == len(conv.headings) and len(contents) > 0,
          f"3 {lang}: {len(contents)} contents links for {len(conv.headings)} chapters and sections")
    brand = QColor(C["brand"]).name()
    check(links and all(c == brand and u for _h, c, u in links),
          f"3 {lang}: all {len(links)} links brand coloured and underlined")
    bar = dialog.browser.verticalScrollBar()
    dialog.show_contents()
    dialog._follow(QUrl(contents[-1]))  # pylint: disable=protected-access
    check(bar.value() > 0, f"3 {lang}: the last contents link scrolls ({contents[-1]}, {bar.value()} px)")
    refs = sorted({href for href, _c, _u in links if href.startswith("#fig-")})
    not_scrolled = []
    for href in refs:
        dialog.show_contents()
        if not dialog.scroll_to_anchor(href[1:]) or bar.value() <= 0:
            not_scrolled.append(href)
    check(refs and not not_scrolled, f"3 {lang}: all {len(refs)} figure references scroll {not_scrolled[:5]}")
    check(not dialog.scroll_to_anchor("h99999"), f"3 {lang}: an unknown target does not scroll")

    print(f"\n4 narrow window ({lang})")
    dialog.resize(560, 700)
    app.processEvents()
    dialog._fit()  # pylint: disable=protected-access
    narrow = dialog.text_width()
    wide = [(os.path.basename(n), w) for n, w in _images(document) if w > narrow + 0.5]
    check(narrow < width and not wide, f"4 {lang}: every picture at most the new text width ({narrow} px) {wide[:3]}")

    print(f"\n5 PDF HTML ({lang})")
    _doc, pdf = build_pdf.build_html(text, base, lang)
    check(not pdf.missing, f"5 {lang}: no missing picture or figure reference {pdf.missing[:5]}")
    check(len(pdf.pictures) == len(images) and len(pdf.headings) == len(conv.headings),
          f"5 {lang}: PDF and window have the same figures ({len(pdf.pictures)}/{len(images)}) "
          f"and headings ({len(pdf.headings)}/{len(conv.headings)})")
    dialog.close()
    dialog.deleteLater()
    app.processEvents()


def check_merged(lang, text):
    print(f"\n6 merged facts ({lang})")
    missing = [phrase for phrase in MERGED[lang] if phrase not in text]
    check(not missing, f"6 {lang}: the {len(MERGED[lang])} facts of the former in-app manual are in the source {missing}")


def main():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv[:1])
    try:
        check_sources()
        for lang in ("en", "de"):
            text, base, n_pictures = check_markdown(lang)
            check_window(app, lang, text, base, n_pictures)
            check_merged(lang, text)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print()
    if FAILED:
        print(f"{len(FAILED)} check(s) failed:")
        for what in FAILED:
            print(f"  - {what}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
