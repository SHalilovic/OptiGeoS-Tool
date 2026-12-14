# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Load figures of a BHE system for the results pages (batch P1, WF-06b).

The results pages showed one summed "Ground energy (extraction + injection)" and the largest
ground load of either direction.  Here the two directions are kept apart, and the values per
drilled metre are added (the figures geologists use for a plausibility check in the style
of VDI 4640):

* extraction / injection energy of a year [MWh/a];
* peak extraction / injection [kW] (the largest ground load of each direction, with the
  peak loads of a monthly table: :func:`backend.models.peaks.design_loads_w`);
* specific values per drilled metre: the peak [W/m] and the energy [kWh/(m a)] of the
  direction with the larger energy (heating -> extraction, cooling-dominated -> injection).

Ground load convention of the app: > 0 extraction (heating), < 0 injection (cooling).  The
energies come from the load series alone (as the summed figure before); the peaks of a
monthly table only raise the peak powers.  Qt-free (numpy and ``backend.models.peaks``):
the windows read the load as the run did and pass it in.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

#: the directions of :attr:`LoadFigures.dominant`
EXTRACTION = "extraction"
INJECTION = "injection"


@dataclass(frozen=True)
class LoadFigures:
    """The load figures of one system (see the module text).

    ``extraction_mwh`` / ``injection_mwh``: the energy of the year read [MWh/a], both >= 0;
    ``peak_extraction_kw`` / ``peak_injection_kw``: the largest ground load of each
    direction [kW], both >= 0; ``drilled_m``: the drilled length (boreholes x length) [m],
    None when not known.
    """

    extraction_mwh: float
    injection_mwh: float
    peak_extraction_kw: float
    peak_injection_kw: float
    drilled_m: Optional[float] = None

    @property
    def total_mwh(self) -> float:
        """Extraction and injection together [MWh/a] (the figure of before batch P1)."""
        return self.extraction_mwh + self.injection_mwh

    @property
    def peak_kw(self) -> float:
        """The largest ground load of either direction [kW] (the figure of before)."""
        return max(self.peak_extraction_kw, self.peak_injection_kw)

    @property
    def dominant(self) -> str:
        """:data:`EXTRACTION` when the extraction energy is at least the injection energy,
        else :data:`INJECTION` (a system without any load: extraction)."""
        return EXTRACTION if self.extraction_mwh >= self.injection_mwh else INJECTION

    def specific(self, direction: Optional[str] = None) -> Optional[tuple]:
        """``(peak [W/m], energy [kWh/(m a)])`` per drilled metre of ``direction``
        (None: :attr:`dominant`); None without a drilled length."""
        if not self.drilled_m or not np.isfinite(self.drilled_m) or self.drilled_m <= 0.0:
            return None
        direction = direction or self.dominant
        if direction == INJECTION:
            peak_kw, energy_mwh = self.peak_injection_kw, self.injection_mwh
        else:
            peak_kw, energy_mwh = self.peak_extraction_kw, self.extraction_mwh
        metres = float(self.drilled_m)
        return peak_kw * 1e3 / metres, energy_mwh * 1e3 / metres


def annual_energies_mwh(year_w, hours_per_value) -> tuple:
    """``(extraction, injection)`` [MWh] of the ground load ``year_w`` [W, one value per
    ``hours_per_value`` h]: the sums of its positive and of its negative values (as positive
    numbers); NaN values are left out."""
    load = np.asarray(year_w, dtype=float).ravel()
    load = load[np.isfinite(load)]
    hours = float(hours_per_value)
    extraction = float(np.sum(load[load > 0.0])) * hours / 1e6
    injection = float(-np.sum(load[load < 0.0])) * hours / 1e6
    return extraction, injection


def peak_loads_kw(year_w, peaks=None) -> tuple:
    """``(extraction, injection)`` [kW]: the largest ground load of each direction of
    ``year_w`` [W] and, with ``peaks`` (a ``PeakLoads`` of the same months), of every peak
    load (:func:`backend.models.peaks.design_loads_w`); both >= 0."""
    from backend.models.peaks import design_loads_w  # pylint: disable=import-outside-toplevel  # loads backend.models on use

    load = np.asarray(year_w, dtype=float).ravel()
    heat_w, cool_w = design_loads_w(load[np.isfinite(load)], peaks)
    return float(heat_w) / 1e3, float(cool_w) / 1e3


def drilled_length(n_boreholes, length_m) -> Optional[float]:
    """Boreholes x length [m]; None when one of them is not known (or not positive)."""
    try:
        n, length = int(n_boreholes or 0), float(length_m or 0.0)
    except (TypeError, ValueError):
        return None
    if n <= 0 or not np.isfinite(length) or length <= 0.0:
        return None
    return n * length


def figures(year_w, hours_per_value, *, peaks=None, drilled_m=None) -> LoadFigures:
    """The :class:`LoadFigures` of one year of ground load ``year_w`` [W, one value per
    ``hours_per_value`` h], the peak loads ``peaks`` of its months (None: none) and the
    drilled length ``drilled_m`` [m] (None: not known)."""
    extraction, injection = annual_energies_mwh(year_w, hours_per_value)
    peak_extraction, peak_injection = peak_loads_kw(year_w, peaks)
    return LoadFigures(
        extraction_mwh=extraction,
        injection_mwh=injection,
        peak_extraction_kw=peak_extraction,
        peak_injection_kw=peak_injection,
        drilled_m=None if drilled_m is None else float(drilled_m),
    )


__all__ = [
    "EXTRACTION",
    "INJECTION",
    "LoadFigures",
    "annual_energies_mwh",
    "drilled_length",
    "figures",
    "peak_loads_kw",
]
