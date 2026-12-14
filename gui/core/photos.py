# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Photos and plans of each BHE system (image documentation; in the code: plant / array).

A project keeps them inside its file, so nothing gets lost when the file is mailed::

    project["photos"] = {"1": [photo, ...], "2": [...]}

Each photo is a dict:

* ``id``: a unique id (hex); ``caption``: the caption the report shows;
* ``name``: the file it was imported from (without folder), ``source``: "image" or "pdf"
  and, for a PDF plan, ``page`` (1, 2, ...);
* ``format``: "jpeg" or "png", ``width`` / ``height``: its pixels as stored;
* ``data``: the stored image file, base64; ``added_utc``: when it was added (ISO, UTC).

Images are reduced on import to :data:`MAX_SIDE` pixels on their longest side and stored as
JPEG (quality :data:`JPEG_QUALITY`); a PNG or a page of a PDF plan stays PNG when that is
not larger (line drawings, screenshots).  A PDF plan is imported one page at a time,
rendered with QtPdf (:func:`pdf_supported`).

Like the system colours (:mod:`gui.core.system_colors`) the photos sit at the top level of
the project, outside ``arrays``, ``site`` and ``timeline``: they are no calculation input
(:func:`gui.core.run_cache.inputs_key` does not see them), a scenario does not
store them (loading one keeps the photos) and a run's inputs do not hold them.  A project
without photos has no ``photos`` key and loads as it is.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import uuid
from datetime import datetime, timezone

from PySide6.QtCore import QBuffer, QByteArray, QCoreApplication, QIODevice, QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter

#: where a project stores its photos (``{"1": [photo, ...], ...}``)
PROJECT_KEY = "photos"
#: the longest side [px] of an imported image (a larger one is reduced)
MAX_SIDE = 1600
#: the JPEG quality of an imported image (0-100)
JPEG_QUALITY = 85
#: the file types the photo manager imports (a PDF plan only with :func:`pdf_supported`)
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")
PDF_SUFFIX = ".pdf"
#: the formats a stored photo may have (``format``)
FORMATS = ("jpeg", "png")


def _tr_photo(text: str) -> str:
    """``text`` in the app language (context "Photos")."""
    return QCoreApplication.translate("Photos", text)


class PhotoError(ValueError):
    """An image or plan could not be imported; the message says why (app language)."""


def _read_error(name: str, why: str) -> PhotoError:
    """The error "``name`` could not be read: ``why``"."""
    return PhotoError(_tr_photo("%1 could not be read: %2").replace("%2", why).replace("%1", name))


# --------------------------------------------------------------------------- storage
def _number(index) -> str:
    """The system number of ``index`` as a key ("2" for 2 or "2"); "1" when it is none."""
    try:
        number = int(str(index).strip())
    except (TypeError, ValueError):
        return "1"
    return str(number if number >= 1 else 1)


def is_photo(entry) -> bool:
    """``entry`` is a stored photo with image data (a hand-edited file may hold others)."""
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("data"), str)
        and bool(entry.get("data"))
        and entry.get("format") in FORMATS
    )


def photos_of(project, index) -> list:
    """The photos of system ``index`` in ``project``, in report order ([] when none)."""
    stored = (project or {}).get(PROJECT_KEY) if isinstance(project, dict) else None
    if not isinstance(stored, dict):
        return []
    entries = stored.get(_number(index))
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if is_photo(entry)]


def systems_with_photos(project) -> list:
    """The numbers (int) of the systems of ``project`` that have photos, in order."""
    stored = (project or {}).get(PROJECT_KEY) if isinstance(project, dict) else None
    if not isinstance(stored, dict):
        return []
    numbers = []
    for key in stored:
        try:
            number = int(str(key))
        except ValueError:
            continue
        if number >= 1 and photos_of(project, number):
            numbers.append(number)
    return sorted(numbers)


def set_photos(project: dict, index, entries) -> bool:
    """Store ``entries`` as the photos of system ``index`` in ``project``; True when they
    changed.  No photos: the system's key is removed, and the ``photos`` key too when no
    system has any (a project without photos stays as it was)."""
    stored = project.get(PROJECT_KEY)
    if not isinstance(stored, dict):
        stored = {}
    key = _number(index)
    clean = [dict(entry) for entry in entries or [] if is_photo(entry)]
    changed = photos_of(project, index) != clean
    if clean:
        stored[key] = clean
    else:
        stored.pop(key, None)
    if stored:
        project[PROJECT_KEY] = stored
    else:
        project.pop(PROJECT_KEY, None)
    return changed


def stored_bytes(entries) -> int:
    """About the bytes ``entries`` (photos) take in a project file (UTF-8 JSON)."""
    entries = [entry for entry in entries or [] if is_photo(entry)]
    if not entries:
        return 0
    return len(json.dumps(entries, ensure_ascii=False).encode("utf-8"))


def project_bytes(project) -> int:
    """About the bytes all photos of ``project`` take in its file."""
    return sum(stored_bytes(photos_of(project, n)) for n in systems_with_photos(project))


def size_text(n_bytes) -> str:
    """``n_bytes`` as "820 KB" or "2.4 MB"."""
    n = max(0, int(n_bytes or 0))
    if n < 1024 * 1024:
        return f"{max(1, round(n / 1024)) if n else 0} KB"
    return f"{n / (1024 * 1024):.1f} MB"


# --------------------------------------------------------------------------- images
def image_bytes(entry) -> bytes:
    """The stored image file of ``entry`` (b"" when its data cannot be read)."""
    try:
        return base64.b64decode(str(entry.get("data") or ""), validate=True)
    except (binascii.Error, ValueError, AttributeError):
        return b""


def image_of(entry) -> QImage:
    """The stored image of ``entry`` (a null image when it cannot be read)."""
    image = QImage()
    data = image_bytes(entry)
    if data:
        image.loadFromData(QByteArray(data))
    return image


def thumbnail(entry, width: int, height: int) -> QImage:
    """The image of ``entry`` reduced to fit ``width`` × ``height`` (null when unreadable)."""
    image = image_of(entry)
    if image.isNull():
        return image
    return image.scaled(
        QSize(max(1, int(width)), max(1, int(height))),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def data_uri(entry) -> str:
    """``entry`` as a data URI for an HTML ``<img>`` ("" when it is no photo)."""
    if not is_photo(entry):
        return ""
    return f"data:image/{entry['format']};base64,{entry['data']}"


def _reduced(image: QImage) -> QImage:
    """``image`` with its longest side at most :data:`MAX_SIDE` pixels."""
    if max(image.width(), image.height()) <= MAX_SIDE:
        return image
    return image.scaled(
        QSize(MAX_SIDE, MAX_SIDE),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def _on_white(image: QImage) -> QImage:
    """``image`` on a white background (JPEG has no transparency)."""
    if not image.hasAlphaChannel():
        return image.convertToFormat(QImage.Format.Format_RGB32)
    flat = QImage(image.size(), QImage.Format.Format_RGB32)
    flat.fill(QColor("white"))
    painter = QPainter(flat)
    painter.drawImage(0, 0, image)
    painter.end()
    return flat


def _encode(image: QImage, fmt: str, quality: int = -1) -> bytes:
    """``image`` as a file of ``fmt`` ("JPG" / "PNG"); raises :class:`PhotoError`."""
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, fmt, quality):
        raise PhotoError(_tr_photo("The image could not be stored."))
    return bytes(buffer.data())


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def entry_from_image(image: QImage, name: str, *, source="image", page=None, keep_png=False):
    """A photo (dict, see the module doc) of ``image``: reduced to :data:`MAX_SIDE`, stored
    as JPEG, or as PNG when ``keep_png`` and that is not larger."""
    if image.isNull():
        raise PhotoError(_tr_photo("%1 is not an image that can be read.").replace("%1", name))
    image = _reduced(image)
    data, fmt = _encode(_on_white(image), "JPG", JPEG_QUALITY), "jpeg"
    if keep_png:
        png = _encode(image, "PNG")
        if len(png) <= len(data):
            data, fmt = png, "png"
    entry = {
        "id": uuid.uuid4().hex,
        "caption": "",
        "name": str(name),
        "source": source,
        "format": fmt,
        "width": int(image.width()),
        "height": int(image.height()),
        "data": base64.b64encode(data).decode("ascii"),
        "added_utc": _now_iso(),
    }
    if page is not None:
        entry["page"] = int(page)
    return entry


def import_image(path: str) -> dict:
    """A photo (dict) of the PNG / JPEG file ``path`` (turned as its EXIF data says);
    raises :class:`PhotoError` when it cannot be read."""
    name = os.path.basename(str(path))
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise _read_error(name, reader.errorString())
    keep_png = os.path.splitext(name)[1].lower() == ".png"
    return entry_from_image(image, name, keep_png=keep_png)


# --------------------------------------------------------------------------- PDF plans
def pdf_supported() -> bool:
    """A page of a PDF plan can be imported (QtPdf is installed)."""
    try:
        from PySide6.QtPdf import QPdfDocument  # noqa: F401  (optional Qt module)
    except ImportError:
        return False
    return True


def _pdf_document(path: str):
    """The loaded QPdfDocument of ``path``; raises :class:`PhotoError`."""
    from PySide6.QtPdf import QPdfDocument  # optional Qt module (pdf_supported)

    name = os.path.basename(str(path))
    document = QPdfDocument(None)
    error = document.load(str(path))
    if error != QPdfDocument.Error.None_ or document.pageCount() < 1:
        if error == QPdfDocument.Error.IncorrectPassword:
            why = _tr_photo("the PDF is protected by a password")
        else:
            why = _tr_photo("the PDF cannot be read")
        raise _read_error(name, why)
    return document


def pdf_page_count(path: str) -> int:
    """The number of pages of the PDF ``path``; raises :class:`PhotoError`."""
    document = _pdf_document(path)
    try:
        return int(document.pageCount())
    finally:
        document.close()


def import_pdf_page(path: str, page: int = 1) -> dict:
    """A photo (dict) of page ``page`` (1, 2, ...) of the PDF plan ``path``, rendered with
    its longest side at :data:`MAX_SIDE` pixels on white; raises :class:`PhotoError`."""
    name = os.path.basename(str(path))
    document = _pdf_document(path)
    try:
        index = int(page) - 1
        if not 0 <= index < document.pageCount():
            raise PhotoError(
                _tr_photo("%1 has no page %2.").replace("%2", str(page)).replace("%1", name)
            )
        size = document.pagePointSize(index)
        longest = max(size.width(), size.height())
        if longest <= 0:
            raise _read_error(name, _tr_photo("the page is empty"))
        scale = MAX_SIDE / longest
        target = QSize(max(1, round(size.width() * scale)), max(1, round(size.height() * scale)))
        image = document.render(index, target)
    finally:
        document.close()
    return entry_from_image(_on_white(image), name, source="pdf", page=page, keep_png=True)
