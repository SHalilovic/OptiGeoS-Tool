# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The web libraries of the maps, bundled with the app (batch T3).

The four web maps (project map, System configuration, Project location window, "Borehole
layout") are folium pages.  folium links its libraries (Leaflet, jQuery, Bootstrap, the
awesome-markers plug-in, Font Awesome) from public CDNs, and the System configuration
adds Leaflet-Geoman from unpkg; without internet these pages stayed empty.  The files now
lie in ``gui/resources/web/<library>-<version>/`` (``scripts/fetch_web_assets.py`` fetches
and verifies them, ``NOTICE.txt`` there names their licences), and the pages load them as
``file://`` URLs.  Every map builder calls :func:`use_local_folium_assets` right before
``folium.Map(...)``.

A file that is missing keeps its CDN address (the map then needs the internet, as
before).  The map tiles still come from OpenStreetMap; the persistent cache of the map
profile (:mod:`gui.core.web_profile`) keeps the tiles seen in the last days.
No QtWebEngine here (only ``QUrl``).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QUrl

from gui.core import paths

ASSET_DIR = os.path.join(paths.project_root(), "gui", "resources", "web")

#: folium's asset name -> the bundled file (relative to :data:`ASSET_DIR`); None: the
#: entry is dropped (glyphicons: not used by the maps, its fonts are not bundled)
FOLIUM_LOCAL = {
    "leaflet": "leaflet-1.9.3/leaflet.js",
    "jquery": "jquery-3.7.1/jquery-3.7.1.min.js",
    "bootstrap": "bootstrap-5.2.2/js/bootstrap.bundle.min.js",
    "awesome_markers": "leaflet.awesome-markers-2.0.2/leaflet.awesome-markers.js",
    "leaflet_css": "leaflet-1.9.3/leaflet.css",
    "bootstrap_css": "bootstrap-5.2.2/css/bootstrap.min.css",
    "glyphicons_css": None,
    "awesome_markers_font_css": "fontawesome-free-6.2.0/css/all.min.css",
    "awesome_markers_css": "leaflet.awesome-markers-2.0.2/leaflet.awesome-markers.css",
    "awesome_rotate_css": "folium-0.20.0/leaflet.awesome.rotate.css",
}
#: Leaflet-Geoman of the System configuration's map (``config_dialog._GeomanAssets``)
GEOMAN_JS = "leaflet-geoman-free-2.17.0/leaflet-geoman.js"
GEOMAN_CSS = "leaflet-geoman-free-2.17.0/leaflet-geoman.css"

#: every bundled file the pages refer to directly or through the CSS
_FILES = (
    "leaflet-1.9.3/leaflet.js",
    "leaflet-1.9.3/leaflet.css",
    "leaflet-1.9.3/images/layers.png",
    "leaflet-1.9.3/images/layers-2x.png",
    "leaflet-1.9.3/images/marker-icon.png",
    "leaflet-1.9.3/images/marker-icon-2x.png",
    "leaflet-1.9.3/images/marker-shadow.png",
    "jquery-3.7.1/jquery-3.7.1.min.js",
    "bootstrap-5.2.2/js/bootstrap.bundle.min.js",
    "bootstrap-5.2.2/css/bootstrap.min.css",
    "leaflet.awesome-markers-2.0.2/leaflet.awesome-markers.js",
    "leaflet.awesome-markers-2.0.2/leaflet.awesome-markers.css",
    "leaflet.awesome-markers-2.0.2/images/markers-soft.png",
    "leaflet.awesome-markers-2.0.2/images/markers-soft@2x.png",
    "leaflet.awesome-markers-2.0.2/images/markers-shadow.png",
    "leaflet.awesome-markers-2.0.2/images/markers-shadow@2x.png",
    "fontawesome-free-6.2.0/css/all.min.css",
    "fontawesome-free-6.2.0/webfonts/fa-brands-400.woff2",
    "fontawesome-free-6.2.0/webfonts/fa-brands-400.ttf",
    "fontawesome-free-6.2.0/webfonts/fa-regular-400.woff2",
    "fontawesome-free-6.2.0/webfonts/fa-regular-400.ttf",
    "fontawesome-free-6.2.0/webfonts/fa-solid-900.woff2",
    "fontawesome-free-6.2.0/webfonts/fa-solid-900.ttf",
    "fontawesome-free-6.2.0/webfonts/fa-v4compatibility.woff2",
    "fontawesome-free-6.2.0/webfonts/fa-v4compatibility.ttf",
    "folium-0.20.0/leaflet.awesome.rotate.css",
    GEOMAN_JS,
    GEOMAN_CSS,
)

#: folium's own lists ("js", "css"), kept on the first call of use_local_folium_assets
_ORIGINAL = {}


def path(rel: str) -> str:
    """The local path of a bundled file (``rel`` with "/" separators)."""
    return os.path.join(ASSET_DIR, *str(rel).split("/"))


def url(rel: str, fallback=None):
    """The ``file:`` URL of a bundled file (percent-encoded, so a folder with spaces
    works), or ``fallback`` when the file is not there."""
    local = path(rel)
    if not os.path.isfile(local):
        return fallback
    return QUrl.fromLocalFile(local).toString(QUrl.ComponentFormattingOption.FullyEncoded)


def missing() -> list:
    """The bundled files that are not there ([] when the maps work offline)."""
    return [rel for rel in _FILES if not os.path.isfile(path(rel))]


def _rebuilt(original):
    """folium's list with the bundled files' URLs; dropped and unknown names handled as
    described in :func:`use_local_folium_assets`."""
    out = []
    for name, address in original:
        if name in FOLIUM_LOCAL:
            rel = FOLIUM_LOCAL[name]
            if rel is None:
                continue
            address = url(rel, address)
        out.append((name, address))
    return out


def use_local_folium_assets() -> bool:
    """Point folium's default libraries at the bundled files; True when Leaflet itself
    comes from disk.

    folium's own lists are kept once and the class attributes ``folium.Map.default_js`` /
    ``default_css`` rebuilt from them by name: a name of :data:`FOLIUM_LOCAL` whose file
    is there gets its ``file:`` URL, a name mapped to None is dropped, and a name folium
    adds later keeps its CDN URL.  Calling it again changes nothing."""
    # pylint: disable-next=import-outside-toplevel
    import folium  # loaded only by the map builders (slow to import)

    if not _ORIGINAL:
        _ORIGINAL["js"] = list(folium.Map.default_js)
        _ORIGINAL["css"] = list(folium.Map.default_css)
    folium.Map.default_js = _rebuilt(_ORIGINAL["js"])
    folium.Map.default_css = _rebuilt(_ORIGINAL["css"])
    leaflet = dict(folium.Map.default_js).get("leaflet", "")
    return str(leaflet).startswith("file:")


__all__ = [
    "ASSET_DIR",
    "FOLIUM_LOCAL",
    "GEOMAN_CSS",
    "GEOMAN_JS",
    "missing",
    "path",
    "url",
    "use_local_folium_assets",
]
