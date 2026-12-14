# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Load QSS files from ``gui/style/`` by filename.

Callers pass the file name at the import site, e.g.::

    from gui.style import load_style
    app.setStyleSheet(load_style("app.qss", "buttons.qss"))

Text size: the ``font-size`` values of the style files are scaled when they are loaded
(:func:`scale_fonts`): by :data:`BASE_TEXT_SCALE` (the default text is 15 % larger than
the sizes the files give) times the text size chosen in the settings
(:func:`set_text_size`, 100 / 115 / 130 % of that default).  ``min-height`` and
``max-height`` of text boxes (20 px and more) follow the chosen size.  The size is set
at start (``main.py``) and changed live by :func:`gui.style.live.change_text_size`
(batch T3), which styles the open windows again from what these helpers recorded:

- :func:`apply_style` keeps its file list in the dynamic property ``qssFiles``;
- :func:`set_scaled_style` keeps an inline style in ``qssInline`` (scaled when set);
- :func:`fit_height`, :func:`fit_width`, :func:`fit_size` keep a fixed size made for the
  default text in ``fitHeight``, ``fitWidth``, ``fitSize`` (set through :func:`fit_px`);
- :func:`scale_app_font` scales the application font from its unscaled size, so calling
  it again gives the same font.

A widget with any other size of its own follows a change through its
``text_size_changed()`` hook, or when it is built again.  Inline styles and fixed sizes
in Python use :func:`scale_fonts`, :func:`scale_px` and :func:`fit_px` (or the recording
helpers above); chart fonts :func:`chart_pt`.
"""

from __future__ import annotations

import re
from pathlib import Path

from gui.style.colors import C

_STYLE_DIR = Path(__file__).resolve().parent
_IMAGE_DIR = _STYLE_DIR.parent / "resources" / "images"
_IMAGE_TOKEN = "@images/"

#: the default text is this much larger than the font sizes of the style files (batch 10)
BASE_TEXT_SCALE = 1.15
#: the text sizes a user can choose, in % of the default text (``settings["text_size"]``)
TEXT_SIZES = (100, 115, 130)
DEFAULT_TEXT_SIZE = 100
_text_size = DEFAULT_TEXT_SIZE

_FONT_SIZE = re.compile(r"(font-size\s*:\s*)(\d+(?:\.\d+)?)(px|pt)", re.IGNORECASE)
_BOX_HEIGHT = re.compile(r"((?:min|max)-height\s*:\s*)(\d+)(px)", re.IGNORECASE)
# heights below this are lines, rules and indicators, not boxes holding text
_BOX_MIN_PX = 20

#: dynamic properties a live text size change reads (gui.style.live)
QSS_FILES = "qssFiles"
QSS_INLINE = "qssInline"
FIT_HEIGHT = "fitHeight"
FIT_WIDTH = "fitWidth"
FIT_SIZE = "fitSize"
# the unscaled application font (scale_app_font)
_BASE_FONT_PT = "baseFontPt"
_BASE_FONT_PX = "baseFontPx"


def normalize_text_size(value) -> int:
    """``value`` as one of :data:`TEXT_SIZES` (the nearest one; the default when it is
    not a number)."""
    try:
        number = float(str(value).strip().rstrip("%").replace(",", "."))
    except (TypeError, ValueError):
        return DEFAULT_TEXT_SIZE
    if number != number:  # NaN
        return DEFAULT_TEXT_SIZE
    return min(TEXT_SIZES, key=lambda size: (abs(size - number), size))


def set_text_size(percent) -> int:
    """Use ``percent`` (of the default text, one of :data:`TEXT_SIZES`) for the styles
    loaded from now on; returns the size used."""
    global _text_size
    _text_size = normalize_text_size(percent)
    return _text_size


def text_size() -> int:
    """The text size in use, in % of the default text."""
    return _text_size


def text_scale() -> float:
    """Factor from the sizes of the style files to the text shown (default and choice)."""
    return BASE_TEXT_SCALE * _text_size / 100.0


def scale_px(px) -> int:
    """A font size in pixels of the style files as shown (:func:`text_scale`)."""
    return max(1, round(float(px) * text_scale()))


def fit_px(px) -> int:
    """A size made for the default text (a fixed button height) at the chosen text size;
    ``px`` itself at 100 %."""
    return max(1, round(float(px) * _text_size / 100.0))


def chart_pt(size) -> float:
    """A chart font size in points (matplotlib) as shown (:func:`text_scale`)."""
    return round(float(size) * text_scale(), 1)


def scale_fonts(sheet: str) -> str:
    """``sheet`` (QSS or an inline style) with its ``font-size`` values scaled
    (:func:`text_scale`) and its text box ``min-height`` / ``max-height`` fitted
    (:func:`fit_px`)."""

    def font(match):
        value = float(match.group(2)) * text_scale()
        if match.group(3).lower() == "px":
            return f"{match.group(1)}{max(1, round(value))}{match.group(3)}"
        return f"{match.group(1)}{round(value, 1):g}{match.group(3)}"

    def box(match):
        value = int(match.group(2))
        if value < _BOX_MIN_PX:
            return match.group(0)
        return f"{match.group(1)}{fit_px(value)}{match.group(3)}"

    return _BOX_HEIGHT.sub(box, _FONT_SIZE.sub(font, sheet))


def scale_app_font(app) -> None:
    """Scale the application font (the text outside the style sheets) like the styles.

    The unscaled size is kept on ``app`` at the first call (properties ``baseFontPt`` /
    ``baseFontPx``) and every call scales from it, so a second call at the same text size
    changes nothing and a call after :func:`set_text_size` gives the font of a fresh start
    at that size."""
    font = app.font()
    base_pt = app.property(_BASE_FONT_PT)
    base_px = app.property(_BASE_FONT_PX)
    if base_pt is None and base_px is None:
        base_pt = float(font.pointSizeF())
        base_px = int(font.pixelSize())
        app.setProperty(_BASE_FONT_PT, base_pt)
        app.setProperty(_BASE_FONT_PX, base_px)
    if base_pt is not None and float(base_pt) > 0:
        font.setPointSizeF(float(base_pt) * text_scale())
    elif base_px is not None and int(base_px) > 0:
        font.setPixelSize(scale_px(int(base_px)))
    app.setFont(font)


def fit_height(widget, px) -> None:
    """Fix ``widget``'s height at ``px`` made for the default text (:func:`fit_px`) and keep
    ``px`` (property ``fitHeight``), so a live text size change fits it again."""
    widget.setProperty(FIT_HEIGHT, px)
    widget.setFixedHeight(fit_px(px))


def fit_width(widget, px) -> None:
    """Fix ``widget``'s width at ``px`` made for the default text (:func:`fit_px`) and keep
    ``px`` (property ``fitWidth``)."""
    widget.setProperty(FIT_WIDTH, px)
    widget.setFixedWidth(fit_px(px))


def fit_size(widget, width, height) -> None:
    """Fix ``widget``'s size at ``width`` × ``height`` made for the default text
    (:func:`fit_px`) and keep both (property ``fitSize``)."""
    widget.setProperty(FIT_SIZE, [width, height])
    widget.setFixedSize(fit_px(width), fit_px(height))


def set_scaled_style(widget, sheet: str) -> None:
    """Give ``widget`` the inline style ``sheet`` with its sizes scaled
    (:func:`scale_fonts`) and keep ``sheet`` (property ``qssInline``), so a live text size
    change scales it again.  It replaces a style set by :func:`apply_style`."""
    widget.setProperty(QSS_FILES, None)
    widget.setProperty(QSS_INLINE, sheet)
    widget.setStyleSheet(scale_fonts(sheet))


def _apply_colors(sheet: str) -> str:
    for name in sorted(C, key=len, reverse=True):
        sheet = re.sub(rf"@{re.escape(name)}(?![A-Za-z0-9_-])", C[name], sheet)
    return sheet


def load_style(*filenames: str) -> str:
    """Read one or more ``.qss`` files from this folder and join them."""
    if not filenames:
        raise ValueError("load_style requires at least one filename")
    parts = []
    for name in filenames:
        path = _STYLE_DIR / name
        if not path.is_file():
            raise FileNotFoundError(f"Style file not found: {path}")
        parts.append(path.read_text(encoding="utf-8"))
    sheet = "\n\n".join(parts)
    sheet = sheet.replace(_IMAGE_TOKEN, _IMAGE_DIR.as_posix() + "/")
    return scale_fonts(_apply_colors(sheet))


def apply_style(widget, *filenames: str) -> None:
    """Apply named QSS files to a widget (or the QApplication).

    ``chrome.qss`` is loaded first so Zurück / details / footer look the same;
    a later screen file may override a rule without changing other screens.  The file
    list is kept in the property ``qssFiles`` (a live text size change loads it again);
    it replaces a style set by :func:`set_scaled_style`.
    """
    names = list(filenames)
    if names and names[0] != "chrome.qss" and "chrome.qss" not in names:
        names.insert(0, "chrome.qss")
    widget.setStyleSheet(load_style(*names))
    widget.setProperty(QSS_INLINE, None)
    widget.setProperty(QSS_FILES, names)
