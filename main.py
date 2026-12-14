# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Start OptiGeoS: the app log, the display scale, a splash screen, then the app window.

The splash screen (:func:`show_splash`) is on screen right after the QApplication exists,
before the app's own modules are imported and Qt WebEngine's profile is made
(:func:`identify_web_maps`, together a few seconds on a slow machine); it closes when the
app window shows, and also when the start fails (the error is then not hidden behind it).

On Windows the process gets the app's own ID before any window (:data:`APP_USER_MODEL_ID`),
so the taskbar shows the OptiGeoS icon of :func:`gui.widgets.window_chrome.app_icon`, and
the palette stays light in a dark colour scheme (:func:`gui.style.force_light_palette`).
"""

import sys

# Errors outside a run and native crashes go to logs/app_<date>.log (runs write
# their own logs); installed first so that start-up errors are logged too.
from gui.core.app_log import install as install_app_log

install_app_log()

# These imports stay below install_app_log() and configure_high_dpi().
# Moving them up would create Qt before logging and DPI are ready.
# pylint: disable=wrong-import-position,wrong-import-order,ungrouped-imports
from gui.core.ui_utils import configure_high_dpi
from gui.style import force_light_palette, load_style, scale_app_font, set_text_size

# Per-monitor DPI (100/125/150/200%) must be configured before QApplication.
# https://doc.qt.io/qt-6/highdpi.html
configure_high_dpi()

# Qt WebEngine must be imported before QApplication is created.
import PySide6.QtWebEngineWidgets  # noqa: F401  # pylint: disable=unused-import
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QSplashScreen

from gui.core import paths

# appended to the User-Agent of the web maps (OpenStreetMap tile usage policy: requests
# identify the application); the geocoder and the map backgrounds send their own
WEB_USER_AGENT_TOKEN = " OptiGeoS-BHE-Planning-Tool/1.0"

#: width of the logo on the splash screen (device-independent pixels), and its margin
SPLASH_WIDTH = 420
SPLASH_MARGIN = 28

#: the app's own ID on Windows (batch P1, V-07): the taskbar groups the app's windows under
#: it and shows the app's icon, not the one of pythonw.exe
APP_USER_MODEL_ID = "TUM.OptiGeoS.BHEPlanningTool"


def set_app_user_model_id() -> bool:
    """Give the process :data:`APP_USER_MODEL_ID` on Windows (before any window exists);
    True when it was set.  Elsewhere, or when Windows refuses, nothing happens."""
    if sys.platform != "win32":
        return False
    try:
        # pylint: disable-next=import-outside-toplevel
        import ctypes

        result = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        return False
    return result == 0  # S_OK


def identify_web_maps() -> None:
    """Append the app's token to the User-Agent of QtWebEngine's default profile (the
    profile of every web map); without QtWebEngine the maps keep their default."""
    try:
        # pylint: disable-next=import-outside-toplevel
        from PySide6.QtWebEngineCore import QWebEngineProfile

        profile = QWebEngineProfile.defaultProfile()
        agent = profile.httpUserAgent()
        if WEB_USER_AGENT_TOKEN.strip() not in agent:
            profile.setHttpUserAgent(agent + WEB_USER_AGENT_TOKEN)
    except (ImportError, RuntimeError, AttributeError):
        pass


def _splash_pixmap(ratio):
    """The splash image: the logo :data:`SPLASH_WIDTH` px wide on a white card with a thin
    border, drawn for the device pixel ratio ``ratio`` (None when the logo is missing)."""
    logo = QPixmap(paths.resource_image("logo.png"))
    if logo.isNull():
        return None
    logo = logo.scaledToWidth(
        round(SPLASH_WIDTH * ratio), Qt.TransformationMode.SmoothTransformation
    )
    margin = round(SPLASH_MARGIN * ratio)
    card = QPixmap(logo.width() + 2 * margin, logo.height() + 2 * margin)
    card.fill(QColor("#FFFFFF"))
    painter = QPainter(card)
    painter.setPen(QPen(QColor("#E2E8F0"), max(1, round(ratio))))
    painter.drawRect(card.rect().adjusted(0, 0, -1, -1))
    painter.drawPixmap(margin, margin, logo)
    painter.end()
    card.setDevicePixelRatio(ratio)
    return card


def show_splash(app):
    """Show the start-up splash screen at once (the logo on a white card, no text) and
    return it; ``splash.finish(window)`` closes it when the window shows.  None when the
    logo cannot be read (the start goes on without it)."""
    screen = app.primaryScreen()
    ratio = screen.devicePixelRatio() if screen is not None else 1.0
    pixmap = _splash_pixmap(ratio)
    if pixmap is None:
        return None
    splash = QSplashScreen(pixmap)
    splash.show()
    app.processEvents()  # on screen before the imports below take the main thread
    return splash


def main():
    """Start the app: the QApplication, the splash screen, the app's modules and
    settings, the app window (it opens on the start page), then the offer of the recovery
    copies a session that did not end normally left (``AppShell.offer_recovery``)."""
    set_app_user_model_id()  # the taskbar shows the app's icon (before any window)
    app = QApplication(sys.argv)
    # the mouse wheel scrolls the page, not an unselected field's value
    from gui.core import wheel_guard  # pylint: disable=import-outside-toplevel

    wheel_guard.install(app)
    splash = show_splash(app)
    window = None
    try:
        # the app's own modules, imported while the splash is on screen
        # pylint: disable=import-outside-toplevel
        from database import initialize as initialize_database
        from gui.core import settings
        from gui.core.i18n import apply_language
        from gui.widgets.window_chrome import app_icon
        from gui.windows.app_shell import AppShell

        app.setWindowIcon(app_icon())  # every window and the taskbar button
        identify_web_maps()
        initialize_database()
        settings.load()
        apply_language()
        app.setStyle("Fusion")
        # light in a dark Windows colour scheme too (the style sheets assume it)
        force_light_palette(app)
        # the text size of the settings, for every style loaded from now on (the settings
        # window changes it live: gui.style.live)
        set_text_size(settings.text_size())
        scale_app_font(app)

        try:
            app.setStyleSheet(load_style("app.qss", "buttons.qss"))
        except FileNotFoundError as exc:
            print(f"Warning: {exc}")

        # The app's one window; it opens on the start page.
        window = AppShell()
        window.show()
    finally:
        if splash is not None:
            if window is not None:
                splash.finish(window)
            else:  # the start failed: the error box must not hide behind the splash
                splash.close()

    # recovery copies a session that did not end normally left (batch P2, decision 15):
    # asked once the event loop runs, after the splash closed; only here, so scripts and
    # checks that build the app window themselves never get the question
    QTimer.singleShot(0, window, window.offer_recovery)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
