# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Printing the report documents to PDF (batch T3): the page of :mod:`gui.core.report_layout`.

The HTML of a report is printed by Qt WebEngine (Chromium) with the page layout
:func:`page_layout` (A4 portrait, the margins of ``report_layout.PAGE_MARGINS_MM``).
Chromium uses these margins and draws the CSS ``@page`` margin boxes of the document in
them (the running footer with "Seite n von N", ``report_layout.page_css``).

- :func:`write_pdf` prints and saves in one blocking call (the export of a report and of
  the project overview, ``summary_export``).
- :class:`PdfPrinter` prints in the background for the report window: the window shows
  the printed PDF as its preview, so the preview is the saved PDF page for page.  One job
  runs at a time; a new request replaces the one waiting (the newest wins), and
  :meth:`PdfPrinter.close` makes later callbacks no-ops.
- :func:`show_html` loads a document into a page or view: with ``setHtml`` below
  :data:`SET_HTML_LIMIT`, else from a temporary file (``setHtml`` takes at most 2 MB; a
  report with photos or two BHE systems is larger), removed by :func:`remove_file`.
"""

from __future__ import annotations

import os
import tempfile

import shiboken6
from PySide6.QtCore import QCoreApplication, QEventLoop, QMarginsF, QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QPageLayout, QPageSize

from gui.core import report_layout

#: above this size [bytes] a document is loaded from a temporary file (``setHtml``: 2 MB)
SET_HTML_LIMIT = 1_500_000
#: the longest wait for one document to load and print [ms]
TIMEOUT_MS = 60000
#: the dark stage the PDF preview shows its pages on (report.css's HTML preview has it too)
STAGE_COLOR = "#3A3F46"


def _tr(text: str) -> str:
    return QCoreApplication.translate("ReportPrint", text)


def stage_palette(view, color=STAGE_COLOR) -> None:
    """Give a ``QPdfView`` the dark stage behind its pages.  QPdfView fills its stage with
    the palette's Dark role, which a style sheet cannot reach (report.qss
    ``#reportPdfView`` sets the border and the page spacing)."""
    from PySide6.QtGui import QColor, QPalette  # the preview only

    palette = view.palette()
    palette.setColor(QPalette.ColorRole.Dark, QColor(color))
    view.setPalette(palette)


def page_layout() -> QPageLayout:
    """A4 portrait with the report's margins (mm), for ``QWebEnginePage.printToPdf``."""
    top, right, bottom, left = report_layout.PAGE_MARGINS_MM
    return QPageLayout(
        QPageSize(QPageSize.PageSizeId.A4),
        QPageLayout.Orientation.Portrait,
        QMarginsF(left, top, right, bottom),
        QPageLayout.Unit.Millimeter,
    )


def show_html(target, html_text, base_url=None):
    """Show ``html_text`` in ``target`` (a QWebEngineView or QWebEnginePage): with
    ``setHtml`` when it is small, else from a temporary file.  Returns that file's path
    (the caller removes it with :func:`remove_file` when the page no longer needs it),
    None for ``setHtml``."""
    data = html_text.encode("utf-8")
    if len(data) < SET_HTML_LIMIT:
        if base_url is None:
            target.setHtml(html_text)
        else:
            target.setHtml(html_text, base_url)
        return None
    handle, path = tempfile.mkstemp(prefix="optigeos_report_", suffix=".html")
    with os.fdopen(handle, "wb") as f:
        f.write(data)
    target.load(QUrl.fromLocalFile(path))
    return path


def remove_file(path) -> None:
    """Remove a temporary file of :func:`show_html` (gone already: nothing to do)."""
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def write_pdf(path, html_text, timeout_ms=TIMEOUT_MS):
    """Print the report HTML to a paginated A4 PDF (:func:`page_layout`) via Qt WebEngine,
    write it to ``path`` and return ``path`` (also for other documents in the report's
    style, e.g. the project overview).  Blocks until the PDF is written; RuntimeError when
    the document cannot be loaded or the PDF is not written in time."""
    from PySide6.QtWebEngineCore import QWebEnginePage  # deferred: Qt WebEngine only to print

    page = QWebEnginePage()
    loop = QEventLoop()
    result = {}

    def on_pdf(data):
        """Store the printed PDF bytes and leave the wait loop."""
        result["data"] = bytes(data)
        loop.quit()

    def on_load(ok):
        """Print the loaded document to PDF, or stop if the page failed."""
        if not ok:
            result["error"] = _tr("The document could not be loaded.")
            loop.quit()
            return
        page.printToPdf(on_pdf, page_layout())

    page.loadFinished.connect(on_load)
    temp = show_html(page, html_text, QUrl("file:///"))
    try:
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()
    finally:
        remove_file(temp)
        page.deleteLater()

    data = result.get("data")
    if result.get("error"):
        raise RuntimeError(result["error"])
    if not data:
        raise RuntimeError(_tr("Timeout while writing the PDF."))
    with open(path, "wb") as f:
        f.write(data)
    return path


class PdfPrinter(QObject):
    """Prints report documents to PDF in the background, one job at a time.

    :meth:`request` hands over a document with a token (the caller's counter); when it is
    printed, :attr:`printed` gives the PDF bytes with that token, and after a load error,
    an empty result or :data:`TIMEOUT_MS` :attr:`failed` gives a message with it.  A request
    made while a job runs waits; a newer request replaces a waiting one, and a job whose
    document is replaced before it has loaded is not printed.
    """

    printed = Signal(bytes, int)
    failed = Signal(str, int)

    def __init__(self, parent=None, *, timeout_ms=TIMEOUT_MS):
        super().__init__(parent)
        self._page = None
        self._pending = None  # (html, token) waiting
        self._job = None  # token of the job running
        self._temp = None
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(int(timeout_ms))
        self._timer.timeout.connect(self._on_timeout)

    # -- public ---------------------------------------------------------------------------
    def request(self, html_text: str, token: int) -> None:
        """Print ``html_text``; the result carries ``token``.  Replaces a waiting request."""
        if self._closed:
            return
        self._pending = (str(html_text), int(token))
        if self._job is None:
            self._start_next()

    def busy(self) -> bool:
        """A job runs or waits."""
        return self._job is not None or self._pending is not None

    def close(self) -> None:
        """Stop: later loads and print results are ignored, the temporary file is removed."""
        if self._closed:
            return
        self._closed = True
        self._pending = None
        self._job = None
        if shiboken6.isValid(self._timer):
            self._timer.stop()
        remove_file(self._temp)
        self._temp = None
        self._drop_page()

    # -- jobs -----------------------------------------------------------------------------
    def _drop_page(self) -> None:
        """Let go of the page (its late signals and print results reach nobody)."""
        page, self._page = self._page, None
        if page is not None and shiboken6.isValid(page):
            try:
                page.loadFinished.disconnect(self._on_load)
            except (RuntimeError, TypeError):  # never connected or already gone
                pass
            page.deleteLater()

    def _ensure_page(self):
        if self._page is None:
            from PySide6.QtWebEngineCore import QWebEnginePage  # deferred: Qt WebEngine

            self._page = QWebEnginePage(self)
            self._page.loadFinished.connect(self._on_load)
        return self._page

    def _start_next(self) -> None:
        if self._closed or self._pending is None:
            self._job = None
            return
        html_text, token = self._pending
        self._pending = None
        self._job = token
        page = self._ensure_page()
        old, self._temp = self._temp, None
        self._temp = show_html(page, html_text, QUrl("file:///"))
        remove_file(old)
        self._timer.start()

    def _finish(self) -> None:
        """The job is done: start the waiting one, if any."""
        self._timer.stop()
        self._job = None
        self._start_next()

    def _on_load(self, ok) -> None:
        if self._closed or self._job is None or not shiboken6.isValid(self):
            return
        token = self._job
        if self._pending is not None:  # replaced while loading: print the newer one
            self._finish()
            return
        if not ok:
            self.failed.emit(_tr("The document could not be loaded."), token)
            self._finish()
            return
        page = self._page

        def on_pdf(data, token=token):
            self._on_pdf(data, token)

        page.printToPdf(on_pdf, page_layout())

    def _on_pdf(self, data, token) -> None:
        if self._closed or not shiboken6.isValid(self) or token != self._job:
            return
        data = bytes(data)
        if data:
            self.printed.emit(data, token)
        else:
            self.failed.emit(_tr("The PDF could not be written."), token)
        self._finish()

    def _on_timeout(self) -> None:
        if self._closed or self._job is None:
            return
        token = self._job
        self.failed.emit(_tr("Timeout while writing the PDF."), token)
        self._drop_page()  # the next job starts on a fresh page
        self._finish()


__all__ = ["SET_HTML_LIMIT", "TIMEOUT_MS", "page_layout", "show_html", "remove_file",
           "write_pdf", "PdfPrinter"]
