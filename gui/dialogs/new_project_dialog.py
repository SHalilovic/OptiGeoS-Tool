# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""New-project dialog — captures project metadata at creation.

The project name (and customer/address/number/location/description) belong to
the *project*, not to the global Einstellungen.  This is where they are defined
for a new project; they are shown in the dashboard header and saved in the
project file.

The project location is typed (latitude / longitude) or chosen on a map in the
Project location window (:class:`gui.dialogs.location_dialog.LocationDialog`,
"Choose on map…").  With a map context of the project (``context``, from
``ProjectWindow.map_context``) a line says when the BHE systems' areas lie more than
:data:`gui.core.geo.FAR_KM` from the location.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QCoreApplication, QLocale, QSize, Qt
from PySide6.QtGui import QDoubleValidator
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from gui.core import geo, settings
from gui.core.i18n import bind
from gui.style import C, fit_px
from gui.widgets.controls import form_input, form_section, make_vscroll
from gui.widgets.dialog_card import CardDialog
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip


class DegreeValidator(QDoubleValidator):
    """Latitude or longitude in decimal degrees (±``limit``, at most ``decimals``
    decimals): a point is the decimal separator in every language, a typed comma becomes
    a point (the values are shown as ``f"{value:.6f}"``)."""

    def __init__(self, limit: float, parent=None, decimals: int = 6):
        super().__init__(-float(limit), float(limit), int(decimals), parent)
        self.setNotation(QDoubleValidator.Notation.StandardNotation)
        self.setLocale(QLocale.c())

    def validate(self, text, pos):  # pylint: disable=invalid-name
        """Validate with a point for a typed comma."""
        fixed = str(text).replace(",", ".")
        state = super().validate(fixed, pos)[0]
        return state, fixed, pos


def parse_degrees(text, limit: float):
    """The number of a latitude (``limit`` 90) or longitude (180) field, or None."""
    try:
        value = float(str(text).strip().replace(",", "."))
    except ValueError:
        return None
    if not math.isfinite(value) or abs(value) > limit:
        return None
    return value


class NewProjectDialog(CardDialog):
    def __init__(self, parent=None, title="New project", meta=None, context=None):
        editing = meta is not None
        super().__init__(
            parent, title="", glyph="pencil" if editing else "folder_plus", window_title=""
        )
        self._title_source = title
        self._editing = editing
        # the project's map context (ProjectWindow.map_context): the other BHE systems
        self._context = context if isinstance(context, dict) else None
        self._far_km = None
        self.meta = None

        self.set_body(self._build_body())
        self.set_footer(
            self.build_footer(
                "", "", self._accept, primary_glyph="save" if editing else "folder_plus"
            )
        )

        if editing:
            self._fill(meta)

        self.retranslateUi()
        self.fit()
        self.inp_name.setFocus()

    def retranslateUi(self):
        """Update the new-project or project-details title."""
        if self._title_source == "Project details":
            title = self.tr("Project details")
        else:
            title = self.tr("New project")
        self._heading.setText(title)
        self.setWindowTitle(self.tr("OptiGeoS - %1").replace("%1", title))
        self.btn_cancel.setText(self.tr("Cancel"))
        self.btn_primary.setText(self.tr("Save") if self._editing else self.tr("Create project"))
        lat, lon = settings.project_ref_latlon()
        if hasattr(self, "inp_lat"):
            self.inp_lat.setPlaceholderText(self.tr("e.g. %1").replace("%1", str(lat)))
            self.inp_lon.setPlaceholderText(self.tr("e.g. %1").replace("%1", str(lon)))
        if hasattr(self, "lbl_far"):
            self._update_far()

    def _build_body(self):
        body = QWidget()
        body.setObjectName("dialogBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 18, 24, 14)
        layout.setSpacing(14)

        info = form_section(" ", " ")
        bind(self, info.title_label, "Project information")
        bind(self, info.hint_label, "Enter the basic data for your new project.")
        info_grid = QGridLayout()
        info_grid.setHorizontalSpacing(16)
        info_grid.setVerticalSpacing(12)
        info_grid.setColumnStretch(0, 1)
        info_grid.setColumnStretch(1, 1)
        self.inp_name = self._field(
            info_grid, 0, 0, "Project name", "Enter the project name", required=True
        )
        self.inp_number = self._field(
            info_grid, 0, 1, "Project number", "Enter the project number (optional)"
        )
        self.inp_customer = self._field(info_grid, 2, 0, "Customer", "Enter the customer name")
        self.inp_address = self._field(info_grid, 2, 1, "Address", "Enter the project address")
        info.layout().addLayout(info_grid)
        layout.addWidget(info)

        lat, lon = settings.project_ref_latlon()
        place = form_section(" ", " ")
        bind(self, place.title_label, "Project location")
        bind(self, place.hint_label, "Set the geographic location of the project.")
        place_grid = QGridLayout()
        place_grid.setHorizontalSpacing(16)
        place_grid.setVerticalSpacing(12)
        place_grid.setColumnStretch(0, 1)
        place_grid.setColumnStretch(1, 1)
        self.inp_lat = self._field(place_grid, 0, 0, "Latitude", "", required=True)
        self.inp_lon = self._field(place_grid, 0, 1, "Longitude", "", required=True)
        self.inp_lat.setText(str(lat))
        self.inp_lon.setText(str(lon))
        self.inp_lat.setValidator(DegreeValidator(90.0, self))
        self.inp_lon.setValidator(DegreeValidator(180.0, self))
        self.inp_lat.editingFinished.connect(self._update_far)
        self.inp_lon.editingFinished.connect(self._update_far)
        place.layout().addLayout(place_grid)
        place.layout().addWidget(self._build_map_row())
        layout.addWidget(place)

        note = form_section(" ")
        bind(self, note.title_label, "Project description (optional)")
        self.inp_description = QTextEdit()
        self.inp_description.setObjectName("formArea")
        bind(
            self,
            self.inp_description,
            "Enter a short description of the project…",
            how="placeholder",
        )
        self.inp_description.setFixedHeight(fit_px(78))
        note.layout().addWidget(self.inp_description)
        layout.addWidget(note)
        layout.addStretch()

        scroll = make_vscroll()
        scroll.setObjectName("dialogScroll")
        scroll.setWidget(body)
        return scroll

    def _build_map_row(self):
        """The row under latitude / longitude: the map button, the far-location line and
        the (i) of the location section."""
        row = QWidget()
        row.setStyleSheet("background: transparent;")
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(10)
        self.btn_map = QPushButton()
        self.btn_map.setObjectName("dialogCancel")
        self.btn_map.setIcon(icon("pin", C["brand"], 16))
        self.btn_map.setIconSize(QSize(16, 16))
        self.btn_map.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_map.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        bind(self, self.btn_map, "Choose on map…")
        self.btn_map.clicked.connect(self._choose_on_map)
        self.lbl_far = QLabel()
        self.lbl_far.setObjectName("sectionHint")
        self.lbl_far.setWordWrap(True)
        self.lbl_far.setStyleSheet(f"color: {C['warn-text']}; background: transparent;")
        self.lbl_far.hide()
        self.location_tip = InfoTip(lambda: QCoreApplication.translate("NewProjectDialog", "The project location is where the maps of the BHE systems open, and the X / Y coordinates of the System configuration are measured from it. Choose it on the map (search for a place, then set the pin) or type latitude and longitude (WGS 84, decimal degrees). Moving it does not move any area or BHE."))
        line.addWidget(self.btn_map)
        line.addWidget(self.lbl_far, 1)
        line.addStretch(1)  # index 2: takes the room while the far line is hidden
        line.addWidget(self.location_tip, 0, Qt.AlignmentFlag.AlignVCenter)
        self._map_row = line
        return row

    def _typed_pin(self):
        """``[lat, lon]`` of the two fields, or None when one is not a valid number."""
        lat = parse_degrees(self.inp_lat.text(), 90.0)
        lon = parse_degrees(self.inp_lon.text(), 180.0)
        return None if lat is None or lon is None else [lat, lon]

    def _update_far(self):
        """Show the far-location line when the BHE systems' areas are more than
        ``geo.FAR_KM`` from the typed location (only with a map context)."""
        km = None
        pin = self._typed_pin()
        if self._context is not None and pin is not None:
            km = geo.distance_to_points_km(pin, geo.context_points(self._context))
        far = km is not None and km > geo.FAR_KM
        self._far_km = km if far else None
        if far:
            self.lbl_far.setText(self.tr("The BHE systems' areas are %1 km from this location.").replace("%1", f"{km:.0f}"))
        self.lbl_far.setVisible(far)
        self._map_row.setStretch(2, 0 if far else 1)

    def _choose_on_map(self):
        """Open the Project location window at the typed location; take its pin."""
        # the start-up pre-warm may still import the map's packages (folium) in its thread:
        # wait for those only (the window keeps painting) instead of stalling on their
        # import locks; its other packages go on importing meanwhile
        window = self.parentWidget().window() if self.parentWidget() is not None else None
        wait_for_prewarm = getattr(window, "wait_for_prewarm", None)
        if callable(wait_for_prewarm):
            wait_for_prewarm(map_only=True)
        # imported here: the window loads QtWebEngine, needed only when it opens
        # pylint: disable-next=import-outside-toplevel
        from gui.dialogs.location_dialog import LocationDialog

        pin = self._typed_pin()
        if pin is None:
            ref_lat, ref_lon = settings.project_ref_latlon()
            lat = parse_degrees(self.inp_lat.text(), 90.0)
            lon = parse_degrees(self.inp_lon.text(), 180.0)
            pin = [ref_lat if lat is None else lat, ref_lon if lon is None else lon]
        dlg = LocationDialog(
            self,
            pin[0],
            pin[1],
            search_text=self.inp_address.text().strip(),
            context=self._context,
        )
        try:
            chosen = dlg.result_latlon if dlg.exec() else None
        finally:
            # the closed window still holds its web page (a renderer process): delete it
            # now rather than keep it hidden under this dialog until the dialog goes
            dlg.deleteLater()
        if chosen is not None:
            lat, lon = chosen
            self.inp_lat.setText(f"{lat:.6f}")
            self.inp_lon.setText(f"{lon:.6f}")
        self._update_far()

    def _field(self, grid, row, column, label, placeholder, *, required=False):
        edit = form_input("")
        caption = QLabel()
        caption.setObjectName("fieldLabel")
        bind(self, caption, label)
        if placeholder:
            bind(self, edit, placeholder, how="placeholder")

        if required:
            wrap = QWidget()
            wrap.setStyleSheet("background: transparent;")
            row_l = QHBoxLayout(wrap)
            row_l.setContentsMargins(0, 0, 0, 0)
            row_l.setSpacing(4)
            star = QLabel("*")
            star.setStyleSheet("color:#DC2626; background: transparent;")
            row_l.addWidget(caption)
            row_l.addWidget(star)
            row_l.addStretch()
            grid.addWidget(wrap, row, column)
        else:
            grid.addWidget(caption, row, column)

        grid.addWidget(edit, row + 1, column)
        return edit

    def _fill(self, meta):
        """Show an existing project in the same inputs used at creation."""
        self.inp_name.setText(str(meta.get("name") or ""))
        self.inp_number.setText(str(meta.get("project_number") or ""))
        self.inp_customer.setText(str(meta.get("customer") or ""))
        self.inp_address.setText(str(meta.get("address") or ""))
        if meta.get("lat") is not None:
            self.inp_lat.setText(str(meta.get("lat")))
        if meta.get("lon") is not None:
            self.inp_lon.setText(str(meta.get("lon")))
        self.inp_description.setPlainText(str(meta.get("description") or ""))

    # -- result ----------------------------------------------------------
    def _accept(self):
        name = self.inp_name.text().strip()
        if not name:
            QMessageBox.warning(
                self, self.tr("Project name is missing"), self.tr("Please enter a project name.")
            )
            return

        def _f(t, d):
            try:
                return round(float(str(t).replace(",", ".")), 6)
            except ValueError:
                return d

        lat0, lon0 = settings.project_ref_latlon()
        self.meta = {
            "name": name,
            "customer": self.inp_customer.text().strip(),
            "address": self.inp_address.text().strip(),
            "project_number": self.inp_number.text().strip(),
            "lat": _f(self.inp_lat.text(), lat0),
            "lon": _f(self.inp_lon.text(), lon0),
            "description": self.inp_description.toPlainText().strip(),
        }
        self.accept()
