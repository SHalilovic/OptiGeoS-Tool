# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Filesystem locations used by the GUI.

File-selection dialogs start in the bundled ``test/`` folder so the example
datasets (load profiles, borehole/area GeoJSON, stratigraphy, T-Log) are one
click away.  If that folder has been removed, the project root is used instead,
so a missing test folder can never break a file dialog.

The user manual is Markdown in ``docs/manual/pdf/``, one file per language with its
pictures in ``img/``: the single source of the manual window (Help > User manual) and of
the PDF manual (``scripts/manual/build_pdf.py``).  It is found relative to the program
folder like ``data/`` and ``translations/`` (:func:`manual_path`); an installed build must
ship that folder.
"""

from __future__ import annotations

import os

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: Bundled example datasets — see ``test/README.md``.
TEST_DIR = os.path.join(_PROJECT_ROOT, "test")

#: The user manual: the PDFs here, the Markdown sources in ``pdf/`` (:func:`manual_path`).
MANUAL_DIR = os.path.join(_PROJECT_ROOT, "docs", "manual")
#: The Markdown source of the manual in each language (in ``MANUAL_DIR/pdf``).
MANUAL_SOURCES = {"de": "handbuch_de.md", "en": "user_manual_en.md"}


def project_root() -> str:
    """Return the repository root."""
    return _PROJECT_ROOT


def data_dir() -> str:
    """Start directory for open/import dialogs."""
    return TEST_DIR if os.path.isdir(TEST_DIR) else _PROJECT_ROOT


def resource_image(name: str) -> str:
    """Return the path of one image in gui/resources/images."""
    return os.path.join(_PROJECT_ROOT, "gui", "resources", "images", name)


def manual_path(language: str) -> str:
    """Return the path of the Markdown source of the user manual in ``language`` ("de" or
    "en"; another code: English), whether or not the file exists."""
    name = MANUAL_SOURCES.get(language, MANUAL_SOURCES["en"])
    return os.path.join(MANUAL_DIR, "pdf", name)
