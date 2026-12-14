# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The browser profile of the web maps and the native window a web view needs (batch T3).

**Map profile.**  The web maps (project map, System configuration, Project location window,
"Borehole layout") share one persistent ``QWebEngineProfile`` (:data:`PROFILE_NAME`): its
storage in ``<data>/web_profile`` and a disk HTTP cache of :data:`CACHE_MB` in
``<data>/web_cache`` (``<data>`` = ``database.connection.data_directory()``; both folders
can be deleted at any time), no persistent cookies, and the app token in its User-Agent
(the OpenStreetMap tile policy asks apps to identify themselves).  OpenStreetMap sends its
tiles with ``stale-while-revalidate`` of 7 days, so a tile seen in the last days shows
again without internet; the policy allows exactly this ("repeat views from a compliant
cache") and no downloading for offline use.  The libraries of the pages come from disk
(:mod:`gui.core.web_assets`).  A second running instance of the app finds the cache folder
locked: its maps work, without a disk cache.  The report preview keeps the default profile.

Every web view of a map calls :func:`use_map_profile` right after it is created, before
``view.settings()`` and before ``QWebChannel(view.page())``: the page and its settings are
replaced.

**Native window first.**  Qt WebEngine draws through Direct3D and needs a native window
with such a surface.  When a web view loads its first page inside a window that has no
native window of its own yet, Qt takes the closest native window of the parent chain
instead and creates it anew.  For the Project location window that was the New project /
Project details form: re-creating it hid it, which ended its ``exec()`` (the form closed
as "Cancel") and left the app window disabled for ever, which is the freeze of the T2 test.
:func:`ensure_native_window` gives the view's window its native window before the first
page.  A web view placed into a raster dialog that is already shown would still re-create
that dialog; such views belong into a window of their own or into the app window.
"""

from __future__ import annotations

import logging
import os

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings

try:  # PySide6 6.9 and later
    from PySide6.QtWebEngineCore import QWebEngineProfileBuilder
except ImportError:  # older PySide6: the profile is configured with setters
    QWebEngineProfileBuilder = None

_log = logging.getLogger(__name__)

PROFILE_NAME = "OptiGeoS-maps"
#: folders of the profile in the user data folder
STORAGE_FOLDER, CACHE_FOLDER = "web_profile", "web_cache"
CACHE_MB = 100
#: appended to the User-Agent (the same text as ``main.WEB_USER_AGENT_TOKEN``)
USER_AGENT_TOKEN = " OptiGeoS-BHE-Planning-Tool/1.0"

#: "profile": the map profile once made (see map_profile)
_STATE = {"profile": None}


def _folders() -> tuple:
    """``(storage, cache)`` in the user data folder, made if needed (OSError if not)."""
    # pylint: disable-next=import-outside-toplevel
    from database.connection import data_directory

    base = data_directory()
    storage, cache = base / STORAGE_FOLDER, base / CACHE_FOLDER
    storage.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    return os.fspath(storage), os.fspath(cache)


def _identify(profile) -> None:
    agent = profile.httpUserAgent()
    if USER_AGENT_TOKEN.strip() not in agent:
        profile.setHttpUserAgent(agent + USER_AGENT_TOKEN)


def _create():
    try:
        storage, cache = _folders()
    except OSError:
        _log.warning("the folders of the map profile could not be made; the maps use the "
                     "default profile (no tile cache on disk)", exc_info=True)
        return QWebEngineProfile.defaultProfile()
    app = QCoreApplication.instance()
    cache_bytes = CACHE_MB * 1024 * 1024
    no_cookies = QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
    disk = QWebEngineProfile.HttpCacheType.DiskHttpCache
    if QWebEngineProfileBuilder is not None:
        builder = QWebEngineProfileBuilder()
        builder.setPersistentStoragePath(storage)
        builder.setCachePath(cache)
        builder.setHttpCacheType(disk)
        builder.setHttpCacheMaximumSize(cache_bytes)
        builder.setPersistentCookiesPolicy(no_cookies)
        return builder.createProfile(PROFILE_NAME, app)
    profile = QWebEngineProfile(PROFILE_NAME, app)
    profile.setPersistentStoragePath(storage)
    profile.setCachePath(cache)
    profile.setHttpCacheType(disk)
    profile.setHttpCacheMaximumSize(cache_bytes)
    profile.setPersistentCookiesPolicy(no_cookies)
    return profile


def map_profile() -> QWebEngineProfile:
    """The profile of the web maps (made on the first call; GUI thread, after the
    ``QApplication``; it lives as long as the application)."""
    if _STATE["profile"] is None:
        profile = _create()
        _identify(profile)
        _STATE["profile"] = profile
    return _STATE["profile"]


def map_page(parent=None) -> QWebEnginePage:
    """A new page on :func:`map_profile` that may load the bundled ``file:`` libraries
    and the remote tiles from a local page."""
    page = QWebEnginePage(map_profile(), parent)
    attrs = QWebEngineSettings.WebAttribute
    page.settings().setAttribute(attrs.LocalContentCanAccessRemoteUrls, True)
    page.settings().setAttribute(attrs.LocalContentCanAccessFileUrls, True)
    return page


def use_map_profile(view) -> QWebEnginePage:
    """Give ``view`` (a ``QWebEngineView``) a page of the map profile and return it.
    Call it right after creating the view, before ``view.settings()`` and before a
    ``QWebChannel`` is made for ``view.page()``."""
    page = map_page(view)
    view.setPage(page)
    return page


def ensure_native_window(widget) -> None:
    """Give the window of ``widget`` its own native window now, before a web view in it
    loads its first page (see the module text: otherwise Qt re-creates the closest native
    window, the parent dialog, which hides it, ends its ``exec()`` and leaves the app
    window disabled).  Call it before the window is shown; nothing happens when the
    window has its native window already or ``widget`` is a window itself."""
    window = widget.window()
    if window is widget or window.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
        return
    window.winId()


__all__ = [
    "CACHE_FOLDER",
    "CACHE_MB",
    "PROFILE_NAME",
    "STORAGE_FOLDER",
    "USER_AGENT_TOKEN",
    "ensure_native_window",
    "map_page",
    "map_profile",
    "use_map_profile",
]
