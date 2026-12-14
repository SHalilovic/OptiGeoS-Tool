# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Cards of the input forms: a framed box with an optional icon, title and (i) note."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout

from gui.core.i18n import bind
from gui.widgets.icons import icon_pixmap
from gui.widgets.info_tip import InfoTip, with_info


def make_form_card(
    owner,
    title,
    glyph=None,
    *,
    tip=None,
    margins=(16, 14, 16, 16),
    body_spacing=8,
    expanding=False,
):
    """Return ``(frame, body)``: a card with an optional icon and title, and the layout
    for its rows.

    ``tip``: the note of an (i) right after the title (a string or a callable, as
    :class:`~gui.widgets.info_tip.InfoTip` takes it), for a hint about the whole card
    (batch T2); the icon is ``frame.info_tip`` (None without a ``tip``).
    """
    frame = QFrame()
    frame.setObjectName("hpCard")
    frame.info_tip = None
    if expanding:
        frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(*margins)
    outer.setSpacing(12)

    if glyph:
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        mark = QLabel()
        mark.setPixmap(icon_pixmap(glyph, "#3E6313", 18))
        heading = QLabel()
        heading.setObjectName("cardTitle")
        bind(owner, heading, title)
        header.addWidget(mark)
        header.addWidget(heading)
        if tip is not None:
            frame.info_tip = InfoTip(tip)
            header.addWidget(frame.info_tip, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch()
        outer.addLayout(header)
    elif title:
        label = QLabel()
        bind(owner, label, title)
        label.setObjectName("cardTitle")
        if tip is None:
            outer.addWidget(label)
        else:
            frame.info_tip = InfoTip(tip)
            outer.addWidget(with_info(label, frame.info_tip))

    body = QVBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(body_spacing)
    outer.addLayout(body)
    return frame, body


def make_field_label(owner, text, *, wrap=False, min_width=None):
    """Return the field caption used beside a settings input."""
    label = QLabel()
    bind(owner, label, text)
    label.setObjectName("fieldLabel")
    label.setWordWrap(wrap)
    if min_width is not None:
        label.setMinimumWidth(min_width)
    return label
