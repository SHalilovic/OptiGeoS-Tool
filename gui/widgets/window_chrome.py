# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Menu bar, toolbar and status bar of the start page and of the project.

The menu bar holds File, Calculation (project) and Help.  There is no Home or
Project menu (batch 10): the pages are changed with buttons on the pages, the start
page's Back to project (in its toolbar, while a project is open), the project
overview's Start page and the Back of every other page.  Help > User manual (F1) opens
the manual window (:mod:`gui.dialogs.manual_dialog`, batch 17); Help > User manual (PDF)
opens the PDF manual of the program's language (:func:`open_manual_pdf`, built by
``scripts/manual/build_pdf.py``) in the computer's PDF program; Help is never locked.
:func:`app_icon` is the icon of every window and of the taskbar button (``main.py``).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QCoreApplication, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QMessageBox, QSizePolicy, QToolBar, QToolButton, QWidget

from gui.core import settings
from gui.core.paths import MANUAL_DIR, resource_image
from gui.dialogs.manual_dialog import show_manual
from gui.widgets.icons import icon
from gui.widgets.page_chrome import make_back_pill
from gui.widgets.svg_logo import SvgLogo

# Wordmark height in the toolbars. The asset is wide; we scale by height.
_LOGO_H = 32
_BRAND = "#3E6313"


def _tr(text: str) -> str:
    return QCoreApplication.translate("Chrome", text)


def _about(parent):
    QMessageBox.about(
        parent,
        _tr("About OptiGeoS"),
        _tr(
            "<b>OptiGeoS</b><br>BHE Planning Tool<br><br>"
            "Planning of borehole heat exchanger systems."
        )
        + "<br><br>"
        + _tr("© 2026 OptiGeoS Project Team")
        + "<br>"
        + _tr("Contact: %1").replace(
            "%1",
            "Smajil Halilovic "
            "(<a href='mailto:smajil.halilovic@tum.de'>smajil.halilovic@tum.de</a>)",
        )
        + "<br><br>"
        + _tr("Licence: GNU General Public License, version 3 or later (GPL-3.0-or-later).")
        + "<br>"
        + _tr("This licence is preliminary and will be reviewed; it will most likely be updated in a future release.")
        + "<br><br>"
        + _tr("Funded by the German Federal Ministry for Economic Affairs and Energy (BMWE), joint research project OptiGeoS (grant number 03EE4053).")
        + "<br><br>"
        + _tr("If you use OptiGeoS in a publication, please cite Heinzel et al. (2026), arXiv:2611.30496, and the software (see %1).").replace(
            "%1",
            "<a href='https://github.com/SHalilovic/OptiGeoS-Tool#how-to-cite'>"
            "github.com/SHalilovic/OptiGeoS-Tool</a>",
        ),
    )


def _manual_action(window):
    """Help > User manual (F1): the manual in the interface language."""
    return _act(
        window,
        "User manual",
        lambda: show_manual(window),
        QKeySequence.StandardKey.HelpContents,
        "Open the user manual",
    )


# the PDF user manual of each language in ``docs/manual/`` (``scripts/manual/build_pdf.py``)
MANUAL_PDF_FILES = {"de": "OptiGeoS_Benutzerhandbuch.pdf", "en": "OptiGeoS_User_Manual.pdf"}


def manual_pdf_path(language=None) -> str:
    """The PDF user manual in ``language`` ("de" / "en"; None: the language of the
    program), whether or not the file exists."""
    if language is None:
        language = settings.get("language")
    return os.path.join(MANUAL_DIR, MANUAL_PDF_FILES[settings.normalize_language(language)])


def open_manual_pdf(parent) -> bool:
    """Open the PDF user manual of the program's language in the computer's PDF program;
    a plain message when the file is missing or no program opens it.  True when it was
    handed to the PDF program."""
    path = manual_pdf_path()
    title = _tr("User manual (PDF)")
    if not os.path.isfile(path):
        QMessageBox.information(
            parent,
            title,
            _tr(
                "The PDF user manual is not part of this installation:\n%1\n\n"
                "Help > User manual shows the manual in the program."
            ).replace("%1", path),
        )
        return False
    if QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
        return True
    QMessageBox.information(
        parent,
        title,
        _tr("No program to open PDF files was found. The PDF user manual is here:\n%1").replace(
            "%1", path
        ),
    )
    return False


def _manual_pdf_action(window):
    """Help > User manual (PDF): the PDF manual of the program's language (the manual
    window of Help > User manual stays)."""
    return _act(
        window,
        "User manual (PDF)",
        lambda: open_manual_pdf(window),
        tip="Open the user manual as a PDF file (to read or print)",
    )


def _track(window, action, text, tip):
    window._chrome_actions.append((action, text, tip))


def _act(parent, text, slot, shortcut=None, tip=None):
    action = QAction(_tr(text), parent)
    if shortcut:
        action.setShortcut(shortcut)
    if tip:
        action.setStatusTip(_tr(tip))
        action.setToolTip(_tr(tip))
    action.triggered.connect(slot)
    _track(parent, action, text, tip)
    return action


def _menu(window, title):
    menu = window.menuBar().addMenu(_tr(title))
    window._chrome_menus.append((menu, title))
    return menu


def retranslate_chrome(window):
    """Apply the current language to the menus and toolbar actions."""
    for menu, title in getattr(window, "_chrome_menus", ()):
        menu.setTitle(_tr(title))
    for action, text, tip in getattr(window, "_chrome_actions", ()):
        action.setText(_tr(text))
        if tip:
            action.setStatusTip(_tr(tip))
            action.setToolTip(_tr(tip))
    for toolbar, title in getattr(window, "_chrome_toolbars", ()):
        toolbar.setWindowTitle(_tr(title))
    for button, text, tip in getattr(window, "_chrome_buttons", ()):
        button.setText(_tr(text))
        button.setToolTip(_tr(tip))


def _gear_icon(size: int = 22):
    return icon("gear", "#0F172A", size)


def _brand_logo(height=_LOGO_H):
    """Full OptiGeoS wordmark (vector), sized by height so the aspect stays correct."""
    logo = SvgLogo(height)
    logo.setObjectName("brandLogo")
    return logo


#: the sizes [px] the app icon is drawn in (Windows picks the sharp one it needs)
APP_ICON_SIZES = (16, 24, 32, 48, 64, 256)
_APP_ICON = None


def _rendered_mark(renderer, size):
    """The ring mark drawn by ``renderer`` into a transparent ``size`` px square, centred
    with its aspect kept."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    natural = renderer.defaultSize()
    scale = size / max(natural.width(), natural.height(), 1)
    width, height = natural.width() * scale, natural.height() * scale
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    renderer.render(painter, QRectF((size - width) / 2, (size - height) / 2, width, height))
    painter.end()
    return pixmap


def app_icon() -> QIcon:
    """The OptiGeoS ring mark for the windows and the taskbar (batch P1, V-07): the SVG
    drawn at :data:`APP_ICON_SIZES`; the SVG itself or the PNG when it cannot be drawn.
    Made once (needs the QApplication)."""
    global _APP_ICON  # pylint: disable=global-statement
    if _APP_ICON is not None and not _APP_ICON.isNull():
        return _APP_ICON
    made = QIcon()
    renderer = QSvgRenderer(resource_image("logo_mark.svg"))
    if renderer.isValid():
        for size in APP_ICON_SIZES:
            made.addPixmap(_rendered_mark(renderer, size))
    if made.isNull():
        made = QIcon(resource_image("logo_mark.svg"))
    if made.isNull():
        made = QIcon(resource_image("logo_mark.png"))
    _APP_ICON = made
    return made


def _window_icon():
    """Ring mark for the window and taskbar (:func:`app_icon`)."""
    return app_icon()


def _library_action(window):
    action = _act(
        window,
        "Library",
        window.open_library,
        tip="Materials, grouts, fluids, BHE types and load templates",
    )
    action.setIcon(icon("list", "#0F172A", 22))
    return action


def _icon_button(window, action, object_name):
    button = QToolButton(window)
    button.setObjectName(object_name)
    button.setDefaultAction(action)
    button.setAutoRaise(True)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    return button


def _add_start_toolbar(window, settings_act, library_act):
    """Logo on the left, settings gear on the right. Datei/Hilfe stay in the menu."""
    toolbar = QToolBar(_tr("Start"), window)
    window._chrome_toolbars.append((toolbar, "Start"))
    toolbar.setObjectName("startToolBar")
    toolbar.setMovable(False)
    toolbar.setFloatable(False)
    toolbar.setIconSize(QSize(22, 22))  # as the project toolbar: the same gear button size

    toolbar.addWidget(_brand_logo(_LOGO_H))
    window.setWindowIcon(_window_icon())

    # back to the project open behind the start page; shown while one is open
    # (StartWindow._refresh_nav: the toolbar shows or hides it through its action)
    back = make_back_pill(window._go_project)
    window._chrome_buttons.append((back, "Back to project", "Show the open project again"))
    back.setText(_tr("Back to project"))
    back.setToolTip(_tr("Show the open project again"))
    window._nav_project = toolbar.addWidget(back)
    window._nav_project_button = back

    spacer = QWidget()
    spacer.setObjectName("toolbarSpacer")
    spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    toolbar.addWidget(spacer)

    toolbar.addWidget(_icon_button(window, library_act, "libraryMenuButton"))
    button = QToolButton(window)
    button.setObjectName("settingsMenuButton")
    button.setDefaultAction(settings_act)
    button.setAutoRaise(True)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    toolbar.addWidget(button)

    window.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)


def install_start_chrome(window):
    """Menu, brand toolbar, and status for the start window."""
    window._chrome_menus = []
    window._chrome_actions = []
    window._chrome_toolbars = []
    window._chrome_buttons = []

    datei = _menu(window, "&File")
    datei.addAction(
        _act(
            window,
            "New Project",
            lambda: window._new_project(False),
            QKeySequence.StandardKey.New,
            "Create an empty project",
        )
    )
    datei.addAction(
        _act(
            window,
            "Open Project…",
            window._open_from_file,
            QKeySequence.StandardKey.Open,
            "Open a project file",
        )
    )
    datei.addSeparator()
    datei.addAction(
        _act(
            window,
            "Library…",
            window.open_library,
            tip="Materials, grouts, fluids, BHE types and load templates",
        )
    )
    datei.addSeparator()
    # the start page is a page of the app window (gui.windows.app_shell): Quit closes that
    datei.addAction(
        _act(
            window,
            "Quit",
            lambda: window.window().close(),
            QKeySequence.StandardKey.Quit,
            "Quit OptiGeoS",
        )
    )

    # no Open log folder: the run logs are written for support, not shown to the users
    hilfe = _menu(window, "&Help")
    hilfe.addAction(_manual_action(window))
    hilfe.addAction(_manual_pdf_action(window))
    hilfe.addSeparator()
    hilfe.addAction(_act(window, "About OptiGeoS", lambda: _about(window)))

    settings_act = _act(
        window, "Settings", window.open_settings, QKeySequence("Ctrl+,"), "Global settings"
    )
    settings_act.setIcon(_gear_icon())
    window.addAction(settings_act)
    library_act = _library_action(window)
    _add_start_toolbar(window, settings_act, library_act)

    window.statusBar().showMessage(_tr("Ready"))
    if hasattr(window, "_refresh_nav"):
        window._refresh_nav()


def install_project_chrome(window):
    """Menu, project toolbar, and status for the project workspace."""
    window._chrome_menus = []
    window._chrome_actions = []
    window._chrome_toolbars = []
    window._chrome_buttons = []

    datei = _menu(window, "&File")
    act_open = _act(
        window,
        "Open Project…",
        window._open_from_file,
        QKeySequence.StandardKey.Open,
        "Open another project",
    )
    datei.addAction(act_open)
    act_save = _act(
        window, "Save Project", window._save_project, QKeySequence.StandardKey.Save, "Save project"
    )
    datei.addAction(act_save)
    act_save_as = _act(
        window,
        "Save As…",
        window._save_project_as,
        QKeySequence.StandardKey.SaveAs,
        "Save the project under a new name",
    )
    datei.addAction(act_save_as)
    datei.addSeparator()
    act_scenarios = _act(
        window,
        "Scenarios",
        window._open_scenarios,
        tip="Define, select, and compare scenarios",
    )
    datei.addAction(act_scenarios)
    datei.addSeparator()
    datei.addAction(
        _act(
            window,
            "Library…",
            window.open_library,
            tip="Materials, grouts, fluids, BHE types and load templates",
        )
    )
    datei.addSeparator()
    act_quit = _act(window, "Quit", window.close, QKeySequence.StandardKey.Quit, "Close the window")
    datei.addAction(act_quit)

    berechnung = _menu(window, "&Calculation")
    act_calc = _act(
        window,
        "Start calculation",
        window._start_calculation,
        tip="Start simulation / optimization",
    )
    berechnung.addAction(act_calc)
    # its tip names the page it opens for the shown run (ProjectWindow._sync_results_tip;
    # decision 14, WF-06e)
    act_results = _act(window, "Results", window._open_results)
    act_report = _act(window, "Report", window._open_report, tip="Create the report")
    berechnung.addAction(act_results)
    berechnung.addAction(act_report)
    # enabled together with the Results / Report buttons (ProjectWindow._sync_action_buttons)
    window._act_results, window._act_report = act_results, act_report
    if hasattr(window, "_sync_action_buttons"):
        window._sync_action_buttons()

    hilfe = _menu(window, "&Help")
    hilfe.addAction(_manual_action(window))
    hilfe.addAction(_manual_pdf_action(window))
    hilfe.addSeparator()
    hilfe.addAction(_act(window, "About OptiGeoS", lambda: _about(window)))

    settings_act = _act(
        window, "Settings", window._open_settings, QKeySequence("Ctrl+,"), "Global settings"
    )
    settings_act.setIcon(_gear_icon())
    window.addAction(settings_act)
    library_act = _library_action(window)
    # locked while a page other than the overview / a plant dashboard is shown
    # (set_chrome_locked); Results / Report follow their buttons, in the locked menu
    window._chrome_lockable = [
        datei.menuAction(),
        berechnung.menuAction(),
        act_open,
        act_save,
        act_save_as,
        act_scenarios,
        act_quit,
        act_calc,
        settings_act,
        library_act,
    ]

    act_save.setIcon(icon("save", _BRAND, 20))

    toolbar = QToolBar(_tr("Project"), window)
    window._chrome_toolbars.append((toolbar, "Project"))
    toolbar.setObjectName("projectToolBar")
    toolbar.setMovable(False)
    toolbar.setFloatable(False)
    toolbar.setIconSize(QSize(22, 22))
    toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    window.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)

    toolbar.addWidget(_brand_logo(_LOGO_H))
    window.setWindowIcon(_window_icon())

    spacer = QWidget()
    spacer.setObjectName("toolbarSpacer")
    spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    toolbar.addWidget(spacer)

    # the toolbar's Library and Settings buttons: hidden while the chrome is locked
    # (set_chrome_locked; a QToolBar hides a widget through the action addWidget returns)
    window._chrome_toolbar_items = [
        toolbar.addWidget(_icon_button(window, library_act, "libraryMenuButton"))
    ]
    button = QToolButton(window)
    button.setObjectName("settingsMenuButton")
    button.setDefaultAction(settings_act)
    button.setAutoRaise(True)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    window._chrome_toolbar_items.append(toolbar.addWidget(button))  # pylint: disable=protected-access
    # toolbar.addAction(act_runs)

    refresh_project_status(window)


def set_chrome_locked(window, locked):
    """Disable (``locked``) or enable the project chrome that leaves or changes the
    project: File, Calculation, Settings and Library, menus, shortcuts
    and the toolbar's buttons alike.  Help stays.  The forms, results, report and scenarios are
    pages of the project window; while one is shown, this is the safety the modal
    windows gave before.  The toolbar's Library and Settings buttons are hidden meanwhile
    (batch P1, PE-15: a disabled icon looked usable and gave no hint); their menu entries
    stay, disabled."""
    for action in getattr(window, "_chrome_lockable", ()):
        action.setEnabled(not locked)
    for item in getattr(window, "_chrome_toolbar_items", ()):
        item.setVisible(not locked)


def _catalog():
    """String literals for lupdate. Runtime text goes through ``_tr``."""
    QCoreApplication.translate("Chrome", "About OptiGeoS")
    QCoreApplication.translate(
        "Chrome",
        "<b>OptiGeoS</b><br>BHE Planning Tool<br><br>"
        "Planning of borehole heat exchanger systems.",
    )
    QCoreApplication.translate("Chrome", "Project")
    QCoreApplication.translate("Chrome", "Back to project")
    QCoreApplication.translate("Chrome", "Show the open project again")
    QCoreApplication.translate("Chrome", "&File")
    QCoreApplication.translate("Chrome", "New Project")
    QCoreApplication.translate("Chrome", "Create an empty project")
    QCoreApplication.translate("Chrome", "Open Project…")
    QCoreApplication.translate("Chrome", "Open a project file")
    QCoreApplication.translate("Chrome", "Open another project")
    QCoreApplication.translate("Chrome", "Quit")
    QCoreApplication.translate("Chrome", "Quit OptiGeoS")
    QCoreApplication.translate("Chrome", "Close the window")
    QCoreApplication.translate("Chrome", "&Help")
    QCoreApplication.translate("Chrome", "Settings")
    QCoreApplication.translate("Chrome", "Global settings")
    QCoreApplication.translate("Chrome", "Start")
    QCoreApplication.translate("Chrome", "Ready")
    QCoreApplication.translate("Chrome", "Save Project")
    QCoreApplication.translate("Chrome", "Save project")
    QCoreApplication.translate("Chrome", "Save As…")
    QCoreApplication.translate("Chrome", "Save the project under a new name")
    QCoreApplication.translate("Chrome", "Scenarios")
    QCoreApplication.translate("Chrome", "Define, select, and compare scenarios")
    QCoreApplication.translate("Chrome", "&Calculation")
    QCoreApplication.translate("Chrome", "Start calculation")
    QCoreApplication.translate("Chrome", "Start simulation / optimization")
    QCoreApplication.translate("Chrome", "Results")
    QCoreApplication.translate("Chrome", "Report")
    QCoreApplication.translate("Chrome", "Create the report")
    QCoreApplication.translate("Chrome", "not saved")
    QCoreApplication.translate("Chrome", "User manual")
    QCoreApplication.translate("Chrome", "Open the user manual")
    QCoreApplication.translate("Chrome", "User manual (PDF)")
    QCoreApplication.translate("Chrome", "Open the user manual as a PDF file (to read or print)")
    QCoreApplication.translate(
        "Chrome",
        "The PDF user manual is not part of this installation:\n%1\n\n"
        "Help > User manual shows the manual in the program.",
    )
    QCoreApplication.translate(
        "Chrome", "No program to open PDF files was found. The PDF user manual is here:\n%1"
    )


def refresh_project_status(window, message=None, msecs=4000):
    """Show project name and save path in the status bar (``message`` for ``msecs`` first;
    only the newest message's timer restores them, so an older message's timer never cuts
    a newer message short)."""
    bar = window.statusBar()
    meta = (getattr(window, "project", None) or {}).get("meta", {}) or {}
    name = meta.get("name") or _tr("Project")
    path = getattr(window, "project_path", None) or _tr("not saved")
    idle = f"{name}  ·  {path}"
    if message:
        bar.showMessage(message, msecs)
        token = getattr(window, "_status_message_token", 0) + 1
        setattr(window, "_status_message_token", token)

        def _restore():
            if getattr(window, "_status_message_token", 0) == token:
                refresh_project_status(window)

        QTimer.singleShot(msecs + 100, window, _restore)
        return
    bar.showMessage(idle)
