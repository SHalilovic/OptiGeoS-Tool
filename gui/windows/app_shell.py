# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The one window of the app: the start page and the project are pages of it.

Going from the start page to a project and back, and inside the project to its forms,
results and report (``ProjectWindow.open_page``), only switches pages: the window keeps
its size, position and maximised state, Windows plays no window animation and the
taskbar button stays.  Small pop-ups (messages, file dialogs, the card dialogs) remain
windows of their own, centred over this one.

The window is drawn with Direct3D from its first show (a hidden ``QRhiWidget``), as Qt
WebEngine needs it: the project map would otherwise make Qt destroy and create the
native window again (it disappears and reappears).  Once the start page is shown, the
packages a project needs are imported in a background thread, then the app's own windows
on the main thread, one module per event-loop turn (the start page stays responsive), and
last Qt WebEngine is started with the maps' profile (:mod:`gui.core.web_profile`), so
opening the first project does not stall.

Closing the window or opening another project asks first when something would be lost
(``ProjectWindow.confirm_close``, batch T3).  A text size change rebuilds the start page
(:meth:`AppShell.text_size_changed`, called by :func:`gui.style.live.change_text_size`).

Opening a project file goes through one place, :meth:`AppShell.open_path` (batch P1,
PE-14): the open project's questions come first (its Save writes its file), the file is
read only after them, and the new project page is built before the old one closes, so a
file that cannot be read or a page that cannot be built leaves the open project as it is.

After a session that did not end normally (batch P2, decision 15), the start offers its
recovery copies (:meth:`AppShell.offer_recovery`, scheduled by ``main.main`` only, so
scripts never get the question): Restore opens the copy as unsaved changes of its
project file (or as a project never saved), Delete copy removes it, Later keeps it for
the next start.
"""

from __future__ import annotations

import importlib
import logging
import os
import threading

from PySide6.QtCore import QCoreApplication, QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QStackedWidget, QVBoxLayout, QWidget

from gui.core import project as project_mod
from gui.core import recovery
from gui.core import settings, ui_utils
from gui.widgets import leave_guard, run_log_ui
from gui.windows.start_window import StartWindow

try:  # PySide6 6.7 and later
    from PySide6.QtWidgets import QRhiWidget
except ImportError:  # older PySide6: a hidden web view does the same (_use_direct3d)
    QRhiWidget = None

_log = logging.getLogger(__name__)

# what a map window (the Project location window of New project) needs beyond the start
# page: imported first, so "Choose on map…" waits only for these (wait_for_prewarm)
_MAP_MODULES = ("requests", "branca", "folium")
# imported in a background thread once the start page is shown: packages without Qt only
# (PySide modules and matplotlib.pyplot must be imported on the main thread)
_THREAD_MODULES = _MAP_MODULES + (
    "pandas",
    "shapely",
    "pyproj",
    "geopandas",
    "scipy.optimize",
    "matplotlib.figure",
    "matplotlib.backends.backend_agg",
    "backend.services.optimization_service",
)
# then on the main thread, one module per event-loop turn so the start page stays
# responsive (the longest of them takes about 0.1 s); the project page last
_MAIN_MODULES = tuple(
    "gui.dialogs." + name
    for name in (
        "heatpump_dialog",
        "photo_dialog",
        "simparams_dialog",
        "subsurface_dialog",
        "bhe_dialog",
        "demand_dialog",
        "optimization_settings_dialog",
        "config_dialog",
        "array_dashboard_dialog",
        "results_dialog",
        "opt_results_dialog",
        "optimization_dialog",
        "scenarios_dialog",
        "summary_dialog",
        "report_dialog",
    )
) + ("gui.windows.project_window",)
_PREWARM_DELAY_MS = 300  # the start page is drawn first
_THREAD_POLL_MS = 100  # how often the main-thread imports look whether the thread is done


def _tr(text: str) -> str:
    return QCoreApplication.translate("AppShell", text)


def same_file(first, second) -> bool:
    """``first`` and ``second`` name the same file (case and separators as Windows
    compares them); False when either is empty."""
    if not first or not second:
        return False
    return os.path.normcase(os.path.abspath(str(first))) == os.path.normcase(
        os.path.abspath(str(second))
    )


def show_open_error(parent, exc, path=None) -> None:
    """Say why the project file ``path`` could not be opened: a
    :class:`gui.core.project.ProjectFileError` with its plain message (its technical text
    under "Show details"), any other error with the plain text of
    :func:`backend.errors.explain`.  The open project stays open."""
    title = _tr("Open project")
    if isinstance(exc, project_mod.ProjectFileError):
        _log.warning("the project file could not be opened: %s", exc.technical())
        run_log_ui.show_failure(parent, title, exc.message(), details=exc.technical(), warning=True)
        return
    _log.error("the project %s could not be opened", path, exc_info=exc)
    # pylint: disable-next=import-outside-toplevel  # the error layer of the backend
    from backend.errors import explain

    shown = os.path.normpath(str(path)) if path else ""
    lead = _tr("The project “%1” could not be opened. The project open so far stays open.").replace(
        "%1", shown
    )
    # the plain message and "Please check" (the technical text under "Show details")
    run_log_ui.show_failure(parent, title, lead, report=explain(exc))


def _import_quietly(names, done=None):
    """Import ``names``; a failure is left to the import that needs the module.  Each
    name is added to the set ``done`` (when given) once its import has ended."""
    for name in names:
        try:
            importlib.import_module(name)
        # any import error: logged; the import that needs the module raises it again
        except Exception:  # pylint: disable=broad-exception-caught
            _log.warning("pre-import of %s failed", name, exc_info=True)
        if done is not None:
            done.add(name)


class AppShell(QWidget):
    """The top-level window holding the start page and the open project's page."""

    def __init__(self):
        super().__init__()
        self.setObjectName("appShell")
        self.project_page = None  # the open project (gui.windows.project_window.ProjectWindow)
        self._prewarm_thread = None
        self._prewarmed = set()  # the background thread's modules imported so far
        self._warm_view = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)
        self._use_direct3d()

        self.start_page = StartWindow()
        self._embed(self.start_page)
        self.pages.currentChanged.connect(self._sync_window)

        # each start uses the default size (it is not stored between sessions)
        self.resize(1280, 800)
        ui_utils.fit_to_screen(self, min_w=480, min_h=450)
        self._sync_window()

    # ------------------------------------------------------------- set-up
    def _use_direct3d(self):
        """Make the window a Direct3D surface before its first show (see the module doc)."""
        if QRhiWidget is not None:
            marker = QRhiWidget(self)
        else:
            # pylint: disable-next=import-outside-toplevel  # QtWebEngine only on old PySide6
            from PySide6.QtWebEngineWidgets import QWebEngineView

            marker = QWebEngineView(self)
            marker.setHtml("")
            self._warm_view = marker
        marker.setFixedSize(1, 1)
        marker.hide()

    def _embed(self, page):
        """Add a QMainWindow page (start page, project) to the window."""
        page.setWindowFlags(Qt.WindowType.Widget)
        page.setMinimumSize(1, 1)  # a page never makes the window larger
        page.windowTitleChanged.connect(self._sync_window)
        page.resize(self.pages.size())  # laid out at its final size before it shows
        self.pages.addWidget(page)

    def _sync_window(self, *_args):
        """The window shows the title and icon of the page shown."""
        page = self.pages.currentWidget()
        if page is None:
            return
        page_title = getattr(page, "page_title", None)
        self.setWindowTitle(page_title() if callable(page_title) else page.windowTitle())
        icon = page.windowIcon()
        if not icon.isNull():
            self.setWindowIcon(icon)

    # ------------------------------------------------------------- text size
    def text_size_changed(self):
        """The text size changed (:func:`gui.style.live.change_text_size`): the start page
        is built again at the new size (its search text is kept; shown again when it was
        shown).  The project page follows through its own hook."""
        old = self.start_page
        shown = self.pages.currentWidget() is old
        search = old.search.text()
        page = StartWindow()
        self._embed(page)
        if search:
            page.search.setText(search)
        self.start_page = page
        page.refresh_nav()
        if shown:
            self.pages.setCurrentWidget(page)
        self.pages.removeWidget(old)
        old.deleteLater()

    # ------------------------------------------------------------- pre-warm
    def showEvent(self, event):
        """Start the pre-warm once the start page is on screen."""
        super().showEvent(event)
        if self._prewarm_thread is None:
            self._prewarm_thread = threading.Thread(
                target=_import_quietly,
                args=(_THREAD_MODULES, self._prewarmed),
                name="prewarm",
                daemon=True,
            )
            QTimer.singleShot(_PREWARM_DELAY_MS, self, self._prewarm)

    def _prewarm(self):
        """Import the packages in the background; the app's own modules and Qt WebEngine
        follow on the main thread (:meth:`_import_main_modules`)."""
        self._prewarm_thread.start()
        self._import_main_modules(list(_MAIN_MODULES))

    def _import_main_modules(self, names):
        """After the background imports, the app's own modules on the main thread, one per
        event-loop turn; then Qt WebEngine (:meth:`_start_web_engine`)."""
        if not names:
            self._start_web_engine()
            return
        if self._prewarm_thread.is_alive():
            QTimer.singleShot(_THREAD_POLL_MS, self, lambda: self._import_main_modules(names))
            return
        _import_quietly(names[:1])
        QTimer.singleShot(0, self, lambda: self._import_main_modules(names[1:]))

    def _start_web_engine(self):
        """Start Qt WebEngine and the maps' profile (its disk cache) with a hidden view (its
        first page stalls the UI for about half a second): the first map then opens at
        once."""
        if self._warm_view is not None:
            return
        try:
            # pylint: disable=import-outside-toplevel  # QtWebEngine loads here, not at start
            from PySide6.QtWebEngineWidgets import QWebEngineView

            from gui.core import web_profile

            # never shown and a window of its own: the app window stays as it is
            view = QWebEngineView()
            view.setParent(self, Qt.WindowType.Window)
            web_profile.use_map_profile(view)  # before its first page: makes the profile
            view.setHtml("")
            self._warm_view = view
        # any failure: the maps start when the first one opens
        except Exception:  # pylint: disable=broad-exception-caught
            _log.warning("starting Qt WebEngine in advance failed", exc_info=True)

    def wait_for_prewarm(self, map_only=False):
        """Let the background imports finish: the main thread then imports nothing that
        thread is importing (two threads importing the same packages can deadlock).
        With ``map_only`` only the packages a map window needs (``_MAP_MODULES``, imported
        first): the Project location window then opens about a second after the start,
        not after all of them.  The window keeps painting meanwhile (no "not
        responding"); clicks wait."""
        thread = self._prewarm_thread
        while thread is not None and thread.is_alive():
            if map_only and self._prewarmed.issuperset(_MAP_MODULES):
                return
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            thread.join(0.05)

    _wait_for_prewarm = wait_for_prewarm  # the name of batch T2

    # ------------------------------------------------------------- pages
    def show_start(self):
        """Show the start page; an open project stays open behind it.  Its list of recent
        projects is read again (a project saved meanwhile shows)."""
        self.start_page.refresh_projects()
        self.pages.setCurrentWidget(self.start_page)

    def show_project(self):
        """Show the open project's page."""
        if self.project_page is not None:
            self.pages.setCurrentWidget(self.project_page)

    def open_path(self, path) -> bool:
        """Open the project file ``path``: the one place for it (start page, File > Open;
        batch P1, PE-14).  True when ``path`` is the project shown afterwards.

        1. The file of the open project: it is shown ("This project is already open."),
           nothing is asked and nothing is read again.
        2. Else the open project's questions first (``ProjectWindow.confirm_close``: its
           Save writes its file); Cancel keeps it (False).
        3. Then the file is read; a file that cannot be opened as a project
           (``project.ProjectFileError``) gets its plain message, and the open project
           stays open.  A project of a newer version opens with a note
           (``project.version_note``).
        4. The new project page is built before the old one closes (:meth:`open_project`).
        """
        if not path:
            return False
        old = self.project_page
        if old is not None and same_file(getattr(old, "project_path", None), path):
            self.show_project()
            # pylint: disable-next=import-outside-toplevel  # the project window's status bar
            from gui.widgets.window_chrome import refresh_project_status

            refresh_project_status(old, _tr("This project is already open."))
            return True
        if old is not None and not old.confirm_close("open_project"):
            return False
        try:
            project = project_mod.load_project(path)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # a plain message
            show_open_error(self, exc, path)
            return False
        if not self._replace_project(project, path):
            return False
        note = project_mod.version_note(project, path)
        if note:
            QMessageBox.information(self, _tr("Open project"), note)
        return True

    def open_project(self, project, path=None):
        """Show ``project`` (loaded from ``path``; a new project or a script); the project
        open so far closes, after its questions (``ProjectWindow.confirm_close``).  False
        when the user keeps it, or when the new page could not be built (a message says
        why; the open project stays).  A project file is opened with :meth:`open_path`."""
        old = self.project_page
        if old is not None and not old.confirm_close("open_project"):
            return False
        return self._replace_project(project, path)

    def _replace_project(self, project, path=None):
        """Build the page of ``project`` and show it instead of the open project (its
        questions were asked).  The new page is built first: an error while building it is
        logged, a plain message says so, the half-built page is deleted and the open
        project stays (False)."""
        old = self.project_page
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.wait_for_prewarm()
            # pylint: disable-next=import-outside-toplevel  # pre-warmed after the first show
            from gui.windows.project_window import ProjectWindow

            # the windows there are now (kept, so the comparison by identity holds: the id
            # of a wrapper that was freed may come again)
            before = list(QApplication.topLevelWidgets())
            try:
                page = ProjectWindow(project, path=path)
            except Exception as exc:  # pylint: disable=broad-exception-caught  # old one stays
                self._discard_half_built(before, ProjectWindow, old)
                QApplication.restoreOverrideCursor()
                show_open_error(self, exc, path)
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                return False
            self.project_page = None
            if old is not None:
                old._closing_confirmed = True  # pylint: disable=protected-access  # asked above
                old.close()  # its runs stop and its pages close
            self._embed(page)
            page.layout().activate()
            page.page_changed.connect(self._sync_window)
            page.closed.connect(lambda p=page: self._project_closed(p))
            self.project_page = page
            self.start_page.refresh_nav()
            self.pages.setCurrentWidget(page)
        finally:
            QApplication.restoreOverrideCursor()
        return True

    @staticmethod
    def _discard_half_built(before, kind, old):
        """Delete the project page whose building failed (a window of type ``kind`` that
        is not one of the windows ``before``); the open project ``old`` keeps its map
        anchor."""
        for widget in QApplication.topLevelWidgets():
            if not isinstance(widget, kind) or any(widget is known for known in before):
                continue
            widget._closing_confirmed = True  # pylint: disable=protected-access  # no question
            bridge = getattr(widget, "bridge", None)
            try:
                if bridge is not None:
                    bridge.shutdown(wait=False)
            except Exception:  # pylint: disable=broad-exception-caught  # it is deleted anyway
                _log.warning("the half-built project's runs could not be stopped", exc_info=True)
            widget.hide()
            widget.deleteLater()
        # the new project's location was stored as the map anchor while it was built
        meta = ((getattr(old, "project", None) or {}).get("meta") or {}) if old is not None else {}
        if meta.get("lat") is not None and meta.get("lon") is not None:
            settings.save({"project_lat": meta["lat"], "project_lon": meta["lon"]})

    def _project_closed(self, page):
        """``page`` closed (its Quit, another project, the window): remove it."""
        if self.project_page is page:
            self.project_page = None
            self.start_page.refresh_nav()
            self.show_start()
        self.pages.removeWidget(page)
        page.deleteLater()

    # ------------------------------------------------------------- recovery copies
    def offer_recovery(self):
        """Offer the recovery copies a session that did not end normally left
        (:func:`gui.core.recovery.left_over`, newest first), one question each
        (:func:`leave_guard.ask_restore`).  Restore: the copy opens
        (:meth:`restore_copy`) and the other copies wait for the next start; Delete copy:
        the copy is deleted; Later (or a restore that failed): the copy stays for the
        next start.  Called once by ``main.main`` after the start."""
        try:
            copies = recovery.left_over()
        except Exception:  # pylint: disable=broad-exception-caught  # the start goes on
            _log.warning("the recovery copies could not be listed", exc_info=True)
            return
        for index, copy in enumerate(copies):
            answer = leave_guard.ask_restore(
                self, copy.name, copy.written_text(), copy.original_path
            )
            if answer == leave_guard.RESTORE and self.restore_copy(copy):
                for rest in copies[index + 1:]:
                    rest.release()
                return
            if answer == leave_guard.DISCARD:
                copy.discard()
            else:
                copy.release()

    def restore_copy(self, copy) -> bool:
        """Open the recovery copy ``copy`` as unsaved changes of its project file (Save
        writes that file), or as a project never saved (Save opens Save As); True when it
        is the project shown.  A copy that cannot be read gets the message of File > Open."""
        try:
            project = copy.load()
        except Exception as exc:  # pylint: disable=broad-exception-caught  # a plain message
            show_open_error(self, exc, copy.path)
            return False
        if not self.open_project(project, copy.original_path or None):
            return False
        self.project_page.take_recovery(copy)
        return True

    def closeEvent(self, event):
        """Close the open project first, after its questions (unsaved changes, results kept
        in no scenario, a running calculation): its runs stop and its pages close."""
        page = self.project_page
        if page is not None and not page.confirm_close("close_app"):
            event.ignore()  # the user keeps the app open
            return
        self.project_page = None
        if page is not None:
            page._closing_confirmed = True  # pylint: disable=protected-access  # asked above
            page.close()
        super().closeEvent(event)
