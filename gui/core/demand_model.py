# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Building load -> ground load: the conversion model of the demand window (batch T2).

Qt-free apart from the translations (``QCoreApplication.translate`` / ``QT_TRANSLATE_NOOP``,
context "DemandModel"); it never imports ``gui_adapter`` (the adapter delegates to it).

Data (``array_states["demand"]``).  ``profile_values`` [W, the mean power of each value] is
the load as imported, on the side ``source`` says: "building" (the building's heating
positive, cooling negative) or anything else, a ground load (extraction positive,
injection negative).  ``profile_heat`` / ``profile_cool`` (both >= 0) keep heating and
cooling apart when a value holds both (:func:`profile_split`).

Conversion of a building load, per value i in the 730-h month block m (:func:`month_index`)::

    heating    g_h[m] = 1 - 1/COP_m                      (12 monthly values or the single COP)
    cooling    passive g_c = 1 | active g_c[m] = 1 + 1/EER_m | mixed g_c[m] = 1 + (1 - s)/EER_m
               none g_c = 0 (batch P1, V-10: "No cooling"; the data's cooling is kept, not used)
    hot water  g_w = 1 - 1/COP_DHW;  D_i = profile_dhw[i] (dhw_source "profile")
                                     or total * 10^6 / 8760 h (the annual total, as before)
    building   q_i = g_h[m] * H_i - g_c[m] * C_i + g_w * D_i     (H, C: the split or the sign parts)
    ground     q_i = net_i + g_w * D_i

Peaks of the monthly table (batch P1, V-05b, :data:`PEAK_DHW_KEY`): absent or False, a
heating peak P is the building's heating load without hot water and the hot water is added
during the peak (as before); True, P is the heat pump's capacity including the hot water
(the EED convention): the heating part is P - D (D: the hot water on the side of the load
type in that month, :func:`peak_dhw_source_w`), so a ground load sees exactly P.

The keys (:data:`COOLING_MODE_KEY`, :data:`FREE_SHARE_KEY`, :data:`COP_MODE_KEY`,
:data:`COP_MONTHLY_KEY`, :data:`EER_MONTHLY_KEY`, :data:`DHW_SOURCE_KEY`,
:data:`DHW_PROFILE_KEY`) are optional: a demand without them is converted exactly as before
T2 (cooling with the EER, one COP, the hot water's annual total), and factors that are the
same in every month are applied as scalars in the old order of operations, so
:func:`ground_load` is bit-identical to the old ``gui_adapter.ground_load_profile`` for such
a demand.  A blank or unreadable COP / EER falls back to 4.0 / 5.0 and a COP or EER of 0 or
less leaves its part unconverted, as before; the demand window refuses a COP below 1, an
EER of 0 or less and a share outside 0-100 % (:func:`conversion_problem`).
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import NamedTuple, Optional

import numpy as np
from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

from backend.models import timestep
from gui.core import monthly_table, table_import

KIND_BUILDING, KIND_GROUND = "building", "ground"

#: the cooling type of a building load: no cooling (batch P1: the data's cooling is not
#: passed to the ground), free cooling (only a pump runs), a chiller or reversible heat pump
#: (the ground also takes the compressor heat), or both
COOLING_MODE_KEY = "cooling_mode"
COOLING_MODES = ("none", "passive", "active", "mixed")
#: the cooling type "No cooling" (written only when chosen, or after load data without cooling)
NO_COOLING = "none"
#: the cooling type of a demand without the key (saved before T2): the chiller
LEGACY_COOLING_MODE = "active"
#: the cooling type a new building demand starts with (the demand window writes it)
DEFAULT_COOLING_MODE = "passive"
#: the share of the cooling energy covered by free cooling [%] ("mixed" only; absent: 0)
FREE_SHARE_KEY = "free_cooling_share"
#: the share a new "mixed" choice starts with (text, %)
DEFAULT_FREE_SHARE = "50"
#: one COP / EER ("single", also when absent) or twelve monthly values ("monthly")
COP_MODE_KEY = "cop_mode"
COP_MODES = ("single", "monthly")
#: twelve texts each, January to December; a blank month uses the single value
COP_MONTHLY_KEY = "cop_monthly"
EER_MONTHLY_KEY = "eer_monthly"
#: where the hot water comes from: the annual total ("total", also when absent) or a column
#: of the imported file ("profile", :data:`DHW_PROFILE_KEY`, W per value, building side)
DHW_SOURCE_KEY = "dhw_source"
DHW_SOURCES = ("total", "profile")
DHW_PROFILE_KEY = "profile_dhw"
#: the heating peaks of the monthly table include the hot water (batch P1, V-05b; a bool,
#: absent = False: the peak is the building's heating load and the hot water is added)
PEAK_DHW_KEY = "peak_dhw_included"
#: what the demand window ticks for a NEW demand (owner decision 3, 5 Dec 2026: ticked, the
#: EED convention); a stored demand without the key always keeps False
PEAK_DHW_INCLUDED_DEFAULT = True
#: a load part below this [W] counts as zero (:func:`load_is_zero`)
ZERO_LOAD_W = 1e-9
#: the record of the last import, template or table edit (display only, not a run input)
IMPORT_KEY = "import"
#: the record's origins; "saved" (a profile saved before T2) and "none" (no profile) are
#: only derived (:func:`summary`)
ORIGINS = ("file", "template", "table", "saved", "none")

#: the resolutions of the demand window's view: hours per value
VIEW_RESOLUTIONS = {"hourly": 1, "daily": 24, "monthly": 730, "annual": 8760}
#: hours per value -> resolution name
RESOLUTION_OF_HOURS = {hours: name for name, hours in VIEW_RESOLUTIONS.items()}

#: the run's COP and EER for a blank or unreadable field (as before T2)
FALLBACK_COP = 4.0
FALLBACK_EER = 5.0
#: the codes of :func:`conversion_problem`, in the order they are checked
PROBLEM_CODES = ("cop", "eer", "share", "dhw_profile")

MONTH_HOURS = timestep.MONTH_HOURS
HOURS_PER_YEAR = timestep.HOURS_PER_YEAR


@dataclass(frozen=True)
class Conversion:
    """The factors that turn a demand's load into the ground load (:func:`conversion`).

    ``kind`` "building" or "ground"; ``g_heat`` / ``g_cool``: 12 factors, one per 730-h month
    block (all 1 for a ground load); ``g_dhw``: the hot water's factor 1 - 1/COP_DHW, None
    while hot water is off or its COP is not valid (1 or more); ``cooling_mode``: the
    cooling type used ("active" when the key is absent; None for a ground load); ``cop`` /
    ``eer``: the single values used (fallbacks 4.0 / 5.0; None for a ground load);
    ``share``: the free-cooling share [%] of "mixed" (0-100, else None); ``monthly``: monthly
    COP / EER values are on; ``cop_monthly`` / ``eer_monthly``: their 12 values (a blank
    month: the single value), None without them."""

    kind: str
    g_heat: np.ndarray
    g_cool: np.ndarray
    g_dhw: Optional[float]
    cooling_mode: Optional[str]
    cop: Optional[float]
    eer: Optional[float]
    share: Optional[float]
    monthly: bool
    cop_monthly: Optional[tuple] = None
    eer_monthly: Optional[tuple] = None


class LoadParts(NamedTuple):
    """The parts of a load [W per value] on the side of the data (:func:`building_parts`):
    heating / extraction and cooling / injection (both >= 0) and the building's hot water
    (zeros while it is off or not valid)."""

    heat_w: np.ndarray
    cool_w: np.ndarray
    dhw_w: np.ndarray


@dataclass(frozen=True)
class DemandSummary:
    """What a demand is and what it gives, year 1 (:func:`summary`).

    ``kind`` "building" / "ground"; ``origin`` one of :data:`ORIGINS`; ``source_name`` the
    file name or the template name (None otherwise); ``hours_per_value`` 1 / 24 / 730 (None
    without a profile of a known length) and ``resolution`` its name; ``stored_years`` the
    years the stored values cover (0 without); ``n_values`` the stored values.  Conversion
    as :class:`Conversion` (``cooling_mode``, ``cop``, ``eer``, ``free_share`` [%],
    ``cop_monthly`` / ``eer_monthly``: None for a ground load); ``dhw_on``,
    ``dhw_source`` ("total" / "profile", None while off), ``dhw_cop``.

    Energies of year 1 as the run uses it (29 February dropped) in 730-h month blocks
    [MWh]: ``building_mwh`` {"heat", "cool", "dhw"} (12 values each; heat / cool None for
    a ground load, dhw None while hot water is off or not valid), ``ground_mwh``
    {"extraction", "injection"} (the sums of the positive and of the negative steps of the
    net ground load, both >= 0), ``annual`` the year sums of these five.  ``peak_w``
    {"extraction", "injection"}: the largest ground load of a step in year 1 [W, both
    >= 0], and {"heat", "cool"}: the building's largest heating / cooling (None for a ground
    load).  A monthly mean is no peak: monthly data has a peak of a kind only from the
    monthly table (its peak loads, at least the largest monthly mean), else None; a heating
    peak of the monthly table includes the hot water while it is on (batch P1, V-05b: P as
    entered when :data:`PEAK_DHW_KEY` is True, else P + D), "No cooling" has no cooling peak;
    the heating full-load hours of such a peak count the hot water's energy too.
    ``full_load_hours`` {"heat", "cool", "extraction", "injection"}: annual MWh * 1000 /
    peak kW [h], None without a peak.  Every energy, peak and hour is None when the demand
    has no profile of a known length or values that are not finite."""

    kind: str
    origin: str
    source_name: Optional[str]
    hours_per_value: Optional[int]
    stored_years: int
    cooling_mode: Optional[str]
    cop: Optional[float]
    eer: Optional[float]
    free_share: Optional[float]
    cop_monthly: Optional[tuple]
    eer_monthly: Optional[tuple]
    dhw_on: bool
    dhw_source: Optional[str]
    dhw_cop: Optional[float]
    building_mwh: dict
    ground_mwh: dict
    annual: dict
    peak_w: dict
    full_load_hours: dict
    n_values: int = 0
    resolution: Optional[str] = None


# ---------------------------------------------------------------------------
# reading the keys
# ---------------------------------------------------------------------------
def _number(value) -> Optional[float]:
    """A float from GUI text (decimal comma too); None for blank or not a number (the rule
    of ``gui_adapter.safe_float``: NaN and infinite pass)."""
    if value is None:
        return None
    try:
        text = str(value).strip().replace(",", ".")
        return float(text) if text else None
    except ValueError:
        return None


def _finite(value) -> Optional[float]:
    """:func:`_number` when it is finite, else None."""
    number = _number(value)
    return number if number is not None and math.isfinite(number) else None


def _blank(value) -> bool:
    return value is None or str(value).strip() == ""


def kind_of(demand) -> str:
    """"building" when ``demand["source"]`` is "building", else "ground" (as the run reads it)."""
    return KIND_BUILDING if (demand or {}).get("source") == KIND_BUILDING else KIND_GROUND


def cooling_mode_of(demand) -> str:
    """The cooling type of ``demand``: its :data:`COOLING_MODE_KEY` when it is one of
    :data:`COOLING_MODES`, else :data:`LEGACY_COOLING_MODE` (saved before T2)."""
    mode = (demand or {}).get(COOLING_MODE_KEY)
    return mode if mode in COOLING_MODES else LEGACY_COOLING_MODE


def free_share_of(demand) -> float:
    """The free-cooling share [%] of ``demand`` (:data:`FREE_SHARE_KEY`), limited to 0-100;
    0 when it is absent, blank or not a finite number."""
    share = _finite((demand or {}).get(FREE_SHARE_KEY))
    if share is None:
        return 0.0
    return min(max(share, 0.0), 100.0)


def cop_mode_of(demand) -> str:
    """"monthly" when monthly COP / EER values are on, else "single"."""
    return "monthly" if (demand or {}).get(COP_MODE_KEY) == "monthly" else "single"


def dhw_source_of(demand) -> str:
    """"profile" when the hot water comes from a file column, else "total"."""
    return "profile" if (demand or {}).get(DHW_SOURCE_KEY) == "profile" else "total"


def dhw_on(demand) -> bool:
    """Hot water is switched on (``demand["dhw"]``; off by default)."""
    return bool((demand or {}).get("dhw"))


def profile_split(demand, size: int):
    """``(heat_w, cool_w)`` of ``profile_heat`` / ``profile_cool`` when both have ``size``
    values (as ``gui_adapter.profile_split``), else None."""
    demand = demand or {}
    heat, cool = demand.get("profile_heat"), demand.get("profile_cool")
    if heat is None or cool is None:
        return None
    heat = np.asarray(heat, dtype=float).ravel()
    cool = np.asarray(cool, dtype=float).ravel()
    if heat.size != int(size) or cool.size != int(size):
        return None
    return heat, cool


def _profile(demand) -> Optional[np.ndarray]:
    """``demand["profile_values"]`` as a float array; None without values."""
    values = (demand or {}).get("profile_values")
    if values is None:
        return None
    try:
        arr = np.asarray(values, dtype=float).ravel()
    except (TypeError, ValueError):
        return None
    return arr if arr.size else None


def _monthly_values(raw, single: float) -> tuple:
    """Twelve numbers of the monthly texts ``raw``; a blank, unreadable or 0 month gives
    ``single`` (the rule of the single field: ``number or fallback``)."""
    items = list(raw) if isinstance(raw, (list, tuple)) else []
    out = []
    for month in range(12):
        value = _number(items[month]) if month < len(items) else None
        out.append(value or single)
    return tuple(out)


# ---------------------------------------------------------------------------
# conversion
# ---------------------------------------------------------------------------
def _heat_factor(cop: float) -> float:
    """1 - 1/COP; 1 (unconverted) for a COP of 0 or less or not a number (as before T2)."""
    return 1.0 - 1.0 / cop if cop and cop > 0 else 1.0


def _cool_factor(eer: float, mode: str, share: Optional[float]) -> float:
    """The cooling factor of the cooling type ``mode`` (an EER of 0 or less or not a number
    leaves the cooling unconverted, as before T2; "none": 0, the cooling is not used)."""
    if mode == NO_COOLING:
        return 0.0
    if mode == "passive":
        return 1.0
    if not (eer and eer > 0):
        return 1.0
    if mode == "mixed":
        return 1.0 + (1.0 - (share or 0.0) / 100.0) / eer
    return 1.0 + 1.0 / eer


def _dhw_cop(demand) -> Optional[float]:
    """The hot water's COP while hot water is on and it is valid (finite, 1 or more)."""
    if not dhw_on(demand):
        return None
    cop = _finite((demand or {}).get("dhw_cop"))
    return cop if cop is not None and cop >= 1 else None


def conversion(demand) -> Conversion:
    """The factors of ``demand`` (:class:`Conversion`)."""
    demand = demand or {}
    dhw_cop = _dhw_cop(demand)
    g_dhw = None if dhw_cop is None else 1.0 - 1.0 / dhw_cop
    if kind_of(demand) != KIND_BUILDING:
        return Conversion(KIND_GROUND, np.ones(12), np.ones(12), g_dhw, None, None, None, None,
                          False)
    cop = _number(demand.get("cop")) or FALLBACK_COP
    eer = _number(demand.get("eer")) or FALLBACK_EER
    mode = cooling_mode_of(demand)
    share = free_share_of(demand) if mode == "mixed" else None
    monthly = cop_mode_of(demand) == "monthly"
    if monthly:
        cops = _monthly_values(demand.get(COP_MONTHLY_KEY), cop)
        eers = _monthly_values(demand.get(EER_MONTHLY_KEY), eer)
    else:
        cops, eers = (cop,) * 12, (eer,) * 12
    g_heat = np.array([_heat_factor(c) for c in cops], dtype=float)
    g_cool = np.array([_cool_factor(e, mode, share) for e in eers], dtype=float)
    return Conversion(KIND_BUILDING, g_heat, g_cool, g_dhw, mode, cop, eer, share, monthly,
                      cops if monthly else None, eers if monthly else None)


def month_index(n_values: int, years=None) -> np.ndarray:
    """The 730-h month block (0..11) of each of ``n_values`` values: ``floor(12 * (i mod P)
    / P)`` with P the values per year as ``timestep.guess_resolution`` reads the length
    (with the operating ``years`` when given; 8784 / 366 for a leap year; an unknown length
    counts as one year)."""
    n = int(n_values)
    if n <= 0:
        return np.zeros(0, dtype=int)
    found = timestep.guess_resolution(n, years)
    per_year = n
    if found is not None and int(found[1]) >= 1 and n % int(found[1]) == 0:
        per_year = n // int(found[1])
    i = np.arange(n) % per_year
    return np.minimum((12 * i) // per_year, 11)


def _dhw_profile(demand, n_values) -> Optional[np.ndarray]:
    """``profile_dhw`` [W] when it is valid: present, ``n_values`` values (any length when
    None), every value finite and 0 or more; else None."""
    raw = (demand or {}).get(DHW_PROFILE_KEY)
    if raw is None:
        return None
    try:
        arr = np.asarray(raw, dtype=float).ravel()
    except (TypeError, ValueError):
        return None
    if not arr.size or (n_values is not None and arr.size != int(n_values)):
        return None
    if not np.all(np.isfinite(arr)) or np.any(arr < 0):
        return None
    return arr


def dhw_total_values(demand) -> Optional[tuple]:
    """``(total [MWh/a], COP)`` of the hot water's annual total while hot water is on and both
    are valid (total finite and 0 or more, COP finite and 1 or more), else None (the rule of
    ``gui_adapter.dhw_problem``)."""
    if not dhw_on(demand):
        return None
    total = _finite((demand or {}).get("dhw_total"))
    cop = _finite((demand or {}).get("dhw_cop"))
    if total is None or total < 0 or cop is None or cop < 1:
        return None
    return total, cop


def dhw_building_w(demand, n_values=None):
    """The building's hot water [W]: an array of ``n_values`` values for a valid file column
    (``dhw_source`` "profile"), a number for a valid annual total (spread over 8760 h),
    None while hot water is off or its inputs are not valid."""
    if not dhw_on(demand):
        return None
    if dhw_source_of(demand) == "profile":
        if _dhw_cop(demand) is None:
            return None
        return _dhw_profile(demand, n_values)
    found = dhw_total_values(demand)
    if found is None:
        return None
    return found[0] * 1e6 / HOURS_PER_YEAR


def dhw_ground_w(demand, n_values=None):
    """The hot water's ground load [W] added to every value: :func:`dhw_building_w` × (1 -
    1/COP_DHW) (the annual total in the order of ``gui_adapter.dhw_load``); None while it is
    off or not valid."""
    building = dhw_building_w(demand, n_values)
    if building is None:
        return None
    if dhw_source_of(demand) == "profile":
        cop = _dhw_cop(demand)
        return building * (1.0 - 1.0 / cop)
    _total, cop = dhw_total_values(demand)
    return building * (1.0 - 1.0 / cop)


def _as_split(split):
    return (np.array(split[0], dtype=float).ravel(), np.array(split[1], dtype=float).ravel())


def cooling_off(demand) -> bool:
    """A building load whose cooling type is "No cooling": its cooling is not used."""
    return kind_of(demand) == KIND_BUILDING and cooling_mode_of(demand) == NO_COOLING


def _data_parts(demand, values=None, split=None) -> tuple:
    """``(heat, cool)`` [W per value] of the data as stored (``split`` or the sign parts),
    whatever the cooling type."""
    demand = demand or {}
    arr = np.asarray(demand.get("profile_values") if values is None else values, dtype=float)
    arr = arr.ravel()
    if split is not None:
        return _as_split(split)
    return np.where(arr > 0, arr, 0.0), np.where(arr < 0, -arr, 0.0)


def building_parts(demand, values=None, split=None) -> LoadParts:
    """:class:`LoadParts` of ``values`` (default ``demand["profile_values"]``): ``split``
    ``(heat, cool)`` as :func:`profile_split` gives it, else the sign parts of the values;
    for a ground load the same on the ground side (extraction / injection).  The hot water
    is the building's (:func:`dhw_building_w`), one value per value.  A building load with
    "No cooling" (:func:`cooling_off`) has no cooling part (the data keeps it)."""
    demand = demand or {}
    heat, cool = _data_parts(demand, values, split)
    if cooling_off(demand):
        cool = np.zeros(heat.size)
    dhw = dhw_building_w(demand, heat.size)
    if dhw is None:
        dhw = np.zeros(heat.size)
    else:
        dhw = np.broadcast_to(np.asarray(dhw, dtype=float), heat.shape).copy()
    return LoadParts(heat, cool, dhw)


def ground_load(demand, values=None, split=None, *, years=None) -> np.ndarray:
    """The ground load [W per value] the run uses for ``values`` (default
    ``demand["profile_values"]``; no leap day dropped, no year repeated): a building load
    converted (:func:`conversion`; ``split`` ``(heat, cool)`` each part on its own, else the
    sign parts), a ground load as it is (``heat - cool`` with a split), plus the hot water's
    ground load (:func:`dhw_ground_w`).  ``years``: the operating years, so the month blocks
    of monthly COP / EER follow the run's reading of the length (:func:`month_index`; 732
    values of a 2-year system are 2 leap years of daily values, not 61 years of monthly
    ones).  Equal to the old ``gui_adapter.ground_load_profile`` for a demand without the T2
    keys (same order of operations)."""
    demand = demand or {}
    arr = np.asarray(demand.get("profile_values") if values is None else values, dtype=float)
    arr = arr.ravel()
    conv = conversion(demand)
    if conv.kind == KIND_BUILDING:
        if split is not None:
            heat, cool = _as_split(split)
            if conv.monthly:
                m = month_index(heat.size, years)
                out = heat * conv.g_heat[m] - cool * conv.g_cool[m]
            else:
                out = heat * float(conv.g_heat[0]) - cool * float(conv.g_cool[0])
        else:
            out = np.array(arr, dtype=float)
            heating = out > 0
            cooling = out < 0
            if conv.cooling_mode == NO_COOLING:
                out[cooling] = 0.0  # "No cooling": exactly 0 (not -0.0)
                cooling = np.zeros(out.size, dtype=bool)
            if conv.monthly:
                m = month_index(out.size, years)
                out[heating] = out[heating] * conv.g_heat[m][heating]
                out[cooling] = out[cooling] * conv.g_cool[m][cooling]
            else:
                out[heating] = out[heating] * float(conv.g_heat[0])
                out[cooling] = out[cooling] * float(conv.g_cool[0])
    elif split is not None:
        out = np.asarray(split[0], dtype=float).ravel() - np.asarray(split[1], dtype=float).ravel()
    else:
        out = np.array(arr, dtype=float)
    add = dhw_ground_w(demand, out.size)
    if add is None:
        return out
    return np.asarray(out, dtype=float) + add


def peak_factors(demand, n_values: int) -> tuple:
    """``(g_heat[12], g_cool[12], dhw_ground_w)`` for ``monthly_table.peak_loads(...,
    factors=(g_heat, g_cool), dhw_w=dhw_ground_w)`` on the run's monthly load of
    ``n_values`` values (12 per operating year).

    The factors per month block are those of :func:`conversion` (all 1 for a ground load;
    "mixed" uses its mean factor for the peaks too).  ``dhw_ground_w`` [W]: 12 values (the
    annual total: the same constant in every month; a file column of one stored year: its
    monthly values; hourly or daily data: the means of year 1's month blocks), or
    ``n_values`` values when a monthly file column differs between its stored years (the
    years after the stored ones repeat the last, as the energies do); zeros while hot water
    is off or not valid."""
    conv = conversion(demand)
    values = _profile(demand)
    size = values.size if values is not None else 0
    dhw = _monthly_w(dhw_ground_w(demand, size if size else None), n_values)
    return conv.g_heat.copy(), conv.g_cool.copy(), dhw


def _monthly_w(add, n_values) -> np.ndarray:
    """The hot water ``add`` [W per value, a number or an array; None: off] per month of the
    run's monthly load of ``n_values`` values: 12 values (a number: the same in every month;
    a column of one stored monthly year: its months; hourly or daily data: the means of
    year 1's month blocks), or ``n_values`` values when a monthly column differs between its
    stored years (the years after the stored ones repeat the last); zeros for None."""
    n = int(n_values)
    if add is None:
        return np.zeros(12)
    if np.ndim(add) == 0:
        return np.full(12, float(add))
    add = np.asarray(add, dtype=float)
    found = timestep.guess_resolution(add.size)
    if found is not None and int(found[0]) == MONTH_HOURS and add.size % 12 == 0:
        rows = add.reshape(-1, 12)
        if rows.shape[0] == 1 or np.all(rows == rows[0]):
            return rows[0].copy()
        if n > 0 and n % 12 == 0:
            return np.concatenate([rows[min(y, rows.shape[0] - 1)] for y in range(n // 12)])
        return rows[0].copy()
    if found is not None:
        hours = int(found[0])
        year = timestep.guess_drop_leap_day(add)[0][: HOURS_PER_YEAR // hours]
        return _block_sum_w(year, hours) / MONTH_HOURS
    return np.zeros(12)


def peak_dhw_included(demand) -> bool:
    """The heating peaks of the monthly table include the hot water (:data:`PEAK_DHW_KEY`
    True; absent or False: the hot water is added during the peak, as before)."""
    return (demand or {}).get(PEAK_DHW_KEY) is True


def dhw_source_months(demand, n_values) -> np.ndarray:
    """The hot water D [W] on the side of the load type per month of the run's monthly load
    of ``n_values`` values (:func:`_monthly_w`: 12 values, or ``n_values``): the building's
    hot water (:func:`dhw_building_w`) for a building load, its ground load
    (:func:`dhw_ground_w`) for a ground load; zeros while hot water is off or not valid."""
    values = _profile(demand)
    size = values.size if values is not None else None
    if kind_of(demand) == KIND_BUILDING:
        add = dhw_building_w(demand, size)
    else:
        add = dhw_ground_w(demand, size)
    return _monthly_w(add, n_values)


def peak_dhw_source_w(demand, n_values) -> np.ndarray:
    """The hot water D [W] a heating peak includes (V-05b option a), per month as
    :func:`dhw_source_months`: zeros (12) unless :func:`peak_dhw_included` and hot water is
    on.  :mod:`gui.core.monthly_table` subtracts it from the heating peaks (rules, base load,
    ground side), so the ground sees g_h·(P - D) + q_DHW during the peak (a ground load: P)."""
    if not peak_dhw_included(demand) or not dhw_on(demand):
        return np.zeros(12)
    return dhw_source_months(demand, n_values)


# ---------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------
def _target_hours(to) -> int:
    if isinstance(to, str):
        if to not in VIEW_RESOLUTIONS:
            raise ValueError(f"unknown resolution {to!r}")
        return VIEW_RESOLUTIONS[to]
    return int(to)


def _hourly_buckets(values_w, hours_per_value: int, to) -> np.ndarray:
    """``values_w`` held over each value's hours, as rows of one bucket of ``to`` each."""
    target = _target_hours(to)
    hours = int(hours_per_value)
    v = np.asarray(values_w, dtype=float).ravel()
    hourly = np.repeat(v, hours) if hours > 1 else v
    if hourly.size % target:
        raise ValueError(
            f"{v.size} values of {hours} h do not fill whole buckets of {target} h "
            "(drop 29 February first: timestep.guess_drop_leap_day)"
        )
    return hourly.reshape(-1, target)


def aggregate(values_w, hours_per_value: int, to) -> np.ndarray:
    """The mean power [W] of each bucket of ``to`` (a name of :data:`VIEW_RESOLUTIONS` or
    hours): ``values_w`` [W, ``hours_per_value`` h each] averaged over every bucket (power:
    the energy is kept); a finer ``to`` holds each value.  The series must fill whole
    buckets (a leap year loses 29 February first); ValueError otherwise."""
    target = _target_hours(to)
    hours = int(hours_per_value)
    v = np.asarray(values_w, dtype=float).ravel()
    if target == hours:
        return v.copy()
    if target < hours:
        if hours % target:
            raise ValueError(f"values of {hours} h cannot be shown in steps of {target} h")
        return np.repeat(v, hours // target)
    if target % hours == 0:
        k = target // hours
        if v.size % k:
            raise ValueError(
                f"{v.size} values of {hours} h do not fill whole buckets of {target} h"
            )
        return v.reshape(-1, k).mean(axis=1)
    return _hourly_buckets(v, hours, target).mean(axis=1)


def energies(values_w, hours_per_value: int, to) -> tuple:
    """``(positive, negative)`` [MWh] of each bucket of ``to``: the sums of the positive and
    of the negative values' energies (the negative as amounts, >= 0), step by step, so a
    bucket with extraction and injection counts both (the project partner's monthly chart)."""
    target = _target_hours(to)
    hours = int(hours_per_value)
    v = np.asarray(values_w, dtype=float).ravel()
    if target < hours:
        v = aggregate(v, hours, target)
        hours = target
    pos = np.where(v > 0, v, 0.0)
    neg = np.where(v < 0, -v, 0.0)
    if target % hours == 0:
        k = target // hours
        if v.size % k:
            raise ValueError(
                f"{v.size} values of {hours} h do not fill whole buckets of {target} h"
            )
        return (pos.reshape(-1, k).sum(axis=1) * hours / 1e6,
                neg.reshape(-1, k).sum(axis=1) * hours / 1e6)
    return (_hourly_buckets(pos, hours, target).sum(axis=1) / 1e6,
            _hourly_buckets(neg, hours, target).sum(axis=1) / 1e6)


def bucket_peaks(values_w, hours_per_value: int, to) -> tuple:
    """``(largest positive, largest negative as an amount)`` [W] of the values in each bucket
    of ``to`` (0 where a bucket has none of that sign)."""
    v = np.asarray(values_w, dtype=float).ravel()
    buckets = _hourly_buckets(v, hours_per_value, to)
    return (np.maximum(buckets.max(axis=1), 0.0), np.maximum(-buckets.min(axis=1), 0.0))


def _block_sum_w(year_w, hours: int) -> np.ndarray:
    """The 12 month-block sums [W·h] of one year of values ``year_w`` of ``hours`` h each."""
    v = np.asarray(year_w, dtype=float).ravel()
    if int(hours) == MONTH_HOURS:
        return v * MONTH_HOURS
    hourly = np.repeat(v, int(hours)) if int(hours) > 1 else v
    return hourly.reshape(12, MONTH_HOURS).sum(axis=1)


def _block_mwh(year_w, hours: int) -> np.ndarray:
    """The 12 month-block energies [MWh] of one year of values (730 h per block)."""
    return _block_sum_w(year_w, hours) / 1e6


# ---------------------------------------------------------------------------
# summary
# ---------------------------------------------------------------------------
def _origin(demand, n_values: int) -> tuple:
    """``(origin, source name)`` of the demand (:data:`ORIGINS`)."""
    demand = demand or {}
    record = demand.get(IMPORT_KEY)
    record = record if isinstance(record, dict) else {}
    origin = record.get("origin") if record.get("origin") in ("file", "template", "table") else None
    template = demand.get("template_name") or None
    path = demand.get("profile_path") or None
    if origin is None:
        if template:
            origin = "template"
        elif not n_values and not path:
            origin = "none"
        elif path:
            origin = "file"
        elif n_values == 12:
            origin = "table"
        else:
            origin = "saved"
    if origin == "file":
        name = record.get("file") or (os.path.basename(str(path)) if path else None)
    elif origin == "template":
        name = record.get("template") or template
    else:
        name = None
    return origin, name


def _hours(energy_mwh, peak_w) -> Optional[float]:
    if energy_mwh is None or peak_w is None or not peak_w > 0:
        return None
    return float(energy_mwh) * 1e6 / float(peak_w)


def _monthly_peak_loads(demand, conv, stored_years: int):
    """``(heat_load_w[12], cool_load_w[12], heat power max, cool power max)`` of the monthly
    table's peaks in year 1 (ground side P* and the source-side powers, a power None
    without a peak of its kind), or None.  The heating power includes the hot water while it
    is on (batch P1, V-05b): P as entered when the peaks include it, else P + D (D: the hot
    water of that month on the side of the load type, the hot water is added during the
    peak); the cooling peaks of "No cooling" are not used."""
    if not monthly_table.has_peaks(demand):
        return None
    n = 12 * max(int(stored_years), 1)
    try:
        g_heat, g_cool, dhw = peak_factors(demand, n)
        found = monthly_table.peak_loads(demand, n, cop=conv.cop or FALLBACK_COP,
                                         eer=conv.eer or FALLBACK_EER, dhw_w=dhw,
                                         factors=(g_heat, g_cool))
    except ValueError:
        return None
    if found is None:
        return None
    peaks = monthly_table.read_peaks(demand)
    added = None
    if not peak_dhw_included(demand) and dhw_on(demand):
        added = dhw_source_months(demand, 12)
    heat_power = None
    for month, peak in peaks["heat"].items():
        power = float(peak.power_w)
        if added is not None:
            power += float(added[(int(month) - 1) % added.size])
        heat_power = power if heat_power is None else max(heat_power, power)
    cool_power = None
    if not cooling_off(demand):
        cool_power = max((p.power_w for p in peaks["cool"].values()), default=None)
    return found.heat_load_w[:12], found.cool_load_w[:12], heat_power, cool_power


def summary(demand, years=None, *, values=None) -> DemandSummary:
    """What ``demand`` is and its year-1 energies and peaks (:class:`DemandSummary`), for the
    project summary, the report and the demand window.  ``years``: the operating years
    (to read the profile's length as the run does); ``values``: a profile to use instead of
    ``demand["profile_values"]`` (the same length as the stored split, if any)."""
    demand = demand or {}
    conv = conversion(demand)
    arr = _profile(demand) if values is None else np.asarray(values, dtype=float).ravel()
    n = 0 if arr is None else int(arr.size)
    origin, name = _origin(demand, n)
    found = timestep.guess_resolution(n, years) if n else None
    hours = int(found[0]) if found is not None else None
    stored = int(found[1]) if found is not None else 0
    on = dhw_on(demand)
    building = {"heat": None, "cool": None, "dhw": None}
    ground = {"extraction": None, "injection": None}
    annual = {"heat": None, "cool": None, "dhw": None, "extraction": None, "injection": None}
    peak = {"extraction": None, "injection": None, "heat": None, "cool": None}
    full = {"heat": None, "cool": None, "extraction": None, "injection": None}
    heat_energy = None  # [MWh] for the heating full-load hours when they differ (V-05b)
    split = profile_split(demand, n) if n else None
    finite = arr is not None and bool(np.all(np.isfinite(arr)))
    if split is not None:
        finite = finite and bool(np.all(np.isfinite(split[0])) and np.all(np.isfinite(split[1])))
    if found is not None and finite:
        parts = building_parts(demand, arr, split)
        net = ground_load(demand, arr, split, years=years)
        per_year = HOURS_PER_YEAR // hours

        def year1(series):
            return timestep.guess_drop_leap_day(series, years)[0][:per_year]

        heat1, cool1, dhw1, net1 = (
            year1(s) for s in (parts.heat_w, parts.cool_w, parts.dhw_w, net)
        )
        if net1.size == per_year:
            building_side = conv.kind == KIND_BUILDING
            if building_side:
                building["heat"] = _block_mwh(heat1, hours)
                building["cool"] = _block_mwh(cool1, hours)
            if dhw_building_w(demand, n) is not None:
                building["dhw"] = _block_mwh(dhw1, hours)
            ground["extraction"] = _block_mwh(np.where(net1 > 0, net1, 0.0), hours)
            ground["injection"] = _block_mwh(np.where(net1 < 0, -net1, 0.0), hours)
            for key, value in (*building.items(), *ground.items()):
                annual[key] = None if value is None else float(np.sum(value))
            peak["extraction"] = float(max(net1.max(), 0.0))
            peak["injection"] = float(max(-net1.min(), 0.0))
            if building_side:
                peak["heat"] = float(heat1.max())
                peak["cool"] = float(cool1.max())
            if hours == MONTH_HOURS:
                # a monthly mean is no peak: monthly data has one only from the monthly table
                means, peak = peak, dict.fromkeys(peak)
                pulses = _monthly_peak_loads(demand, conv, stored) if values is None else None
                if pulses is not None:
                    heat_load, cool_load, heat_power, cool_power = pulses
                    if np.any(np.isfinite(heat_load)):
                        peak["extraction"] = max(means["extraction"], float(np.nanmax(heat_load)))
                    if np.any(np.isfinite(cool_load)):
                        peak["injection"] = max(means["injection"], float(-np.nanmin(cool_load)))
                    if building_side and heat_power is not None:
                        peak["heat"] = max(means["heat"], float(heat_power))
                        # the peak includes the hot water while it is on (batch P1,
                        # V-05b): its full-load hours count the hot water's energy too
                        heat_energy = annual["heat"] + (annual["dhw"] or 0.0)
                    if building_side and cool_power is not None:
                        peak["cool"] = max(means["cool"], float(cool_power))
            for key in full:
                full[key] = _hours(annual[key], peak[key])
            if heat_energy is not None:
                full["heat"] = _hours(heat_energy, peak["heat"])
    building_side = conv.kind == KIND_BUILDING
    return DemandSummary(
        kind=conv.kind,
        origin=origin,
        source_name=name,
        hours_per_value=hours,
        stored_years=stored,
        cooling_mode=conv.cooling_mode,
        cop=conv.cop,
        eer=conv.eer,
        free_share=conv.share,
        cop_monthly=conv.cop_monthly if building_side else None,
        eer_monthly=conv.eer_monthly if building_side else None,
        dhw_on=on,
        dhw_source=dhw_source_of(demand) if on else None,
        dhw_cop=_finite(demand.get("dhw_cop")) if on else None,
        building_mwh=building,
        ground_mwh=ground,
        annual=annual,
        peak_w=peak,
        full_load_hours=full,
        n_values=n,
        resolution=RESOLUTION_OF_HOURS.get(hours) if hours is not None else None,
    )


# ---------------------------------------------------------------------------
# what the data holds (batch P1)
# ---------------------------------------------------------------------------
def _split_or_none(demand, size: int):
    try:
        return profile_split(demand, size)
    except (TypeError, ValueError):
        return None


def load_is_zero(demand, values=None) -> bool:
    """True when the demand's load profile (``values``, default ``profile_values``) is there
    and finite, but heating, cooling and hot water are all zero (|x| < :data:`ZERO_LOAD_W`,
    the parts of :func:`building_parts`: the cooling of "No cooling" does not count) and the
    monthly table has no peak (:func:`gui.core.monthly_table.has_peaks`).  Hot water alone is
    a load; a missing profile is not "zero" (ROB-08; the meaning of
    ``input_rules.load_is_zero``)."""
    demand = demand or {}
    raw = demand.get("profile_values") if values is None else values
    if raw is None:
        return False
    try:
        arr = np.asarray(raw, dtype=float).ravel()
    except (TypeError, ValueError):
        return False
    if not arr.size or not np.all(np.isfinite(arr)):
        return False
    split = _split_or_none(demand, arr.size) if values is None else None
    try:
        parts = building_parts(demand, arr, split)
    except (TypeError, ValueError, IndexError, KeyError):
        return False
    for part in parts:
        part = np.asarray(part, dtype=float)
        if not np.all(np.isfinite(part)) or np.any(np.abs(part) >= ZERO_LOAD_W):
            return False
    return not monthly_table.has_peaks(demand)


def data_cooling_mwh(demand, years=None) -> Optional[float]:
    """The cooling (injection) energy of year 1 [MWh] of the data as stored, whatever the
    cooling type (29 February dropped; ``years``: the operating years, to read the length);
    None without a profile of a known length or with values that are not finite."""
    arr = _profile(demand)
    if arr is None or not np.all(np.isfinite(arr)):
        return None
    found = timestep.guess_resolution(arr.size, years)
    if found is None:
        return None
    try:
        _heat, cool = _data_parts(demand, arr, _split_or_none(demand, arr.size))
    except (TypeError, ValueError):
        return None
    if not np.all(np.isfinite(cool)):
        return None
    hours = int(found[0])
    year = timestep.guess_drop_leap_day(cool, years)[0][: HOURS_PER_YEAR // hours]
    return float(np.sum(year)) * hours / 1e6


def no_cooling_in_data(demand) -> bool:
    """A building load whose stored profile (finite) has no cooling value and whose monthly
    table has no cooling peak, whatever the cooling type (V-10b: the texts then say "no
    cooling (no cooling in the load data)")."""
    demand = demand or {}
    if kind_of(demand) != KIND_BUILDING:
        return False
    arr = _profile(demand)
    if arr is None or not np.all(np.isfinite(arr)):
        return False
    try:
        _heat, cool = _data_parts(demand, arr, _split_or_none(demand, arr.size))
    except (TypeError, ValueError):
        return False
    if not np.all(np.isfinite(cool)) or np.any(cool >= ZERO_LOAD_W):
        return False
    return not monthly_table.read_peaks(demand)["cool"]


# ---------------------------------------------------------------------------
# validation and texts
# ---------------------------------------------------------------------------
def _typed_bad(value, ok) -> bool:
    """True when ``value`` is typed (not blank) and is not a finite number that passes ``ok``."""
    if _blank(value):
        return False
    number = _finite(value)
    return number is None or not ok(number)


def conversion_problem(demand, n_values=None) -> str:
    """"" when the conversion inputs of ``demand`` are valid, else the first problem's code
    (:data:`PROBLEM_CODES`): "cop" (a typed COP below 1, single or monthly), "eer" (a typed
    EER of 0 or less while the chiller is used), "share" (a typed free-cooling share outside
    0-100 % in "mixed"), "dhw_profile" (hot water from the file is on, but ``profile_dhw`` is
    missing, does not have ``n_values`` values (default: as many as ``profile_values``), or
    has a value that is not finite or below 0).  A blank field is no problem here (the run
    uses its fallback; the demand window marks it).  The callers show their own texts."""
    demand = demand or {}
    if kind_of(demand) == KIND_BUILDING:
        monthly = cop_mode_of(demand) == "monthly"
        cops = [demand.get("cop")]
        if monthly and isinstance(demand.get(COP_MONTHLY_KEY), (list, tuple)):
            cops += list(demand.get(COP_MONTHLY_KEY))
        if any(_typed_bad(value, lambda v: v >= 1) for value in cops):
            return "cop"
        mode = cooling_mode_of(demand)
        if mode in ("active", "mixed"):
            eers = [demand.get("eer")]
            if monthly and isinstance(demand.get(EER_MONTHLY_KEY), (list, tuple)):
                eers += list(demand.get(EER_MONTHLY_KEY))
            if any(_typed_bad(value, lambda v: v > 0) for value in eers):
                return "eer"
        if mode == "mixed" and _typed_bad(demand.get(FREE_SHARE_KEY), lambda v: 0 <= v <= 100):
            return "share"
    if dhw_on(demand) and dhw_source_of(demand) == "profile":
        if n_values is None:
            values = _profile(demand)
            n_values = values.size if values is not None else None
        if _dhw_profile(demand, n_values) is None:
            return "dhw_profile"
    return ""


def _fmt(value, german: bool) -> str:
    text = f"{float(value):g}"
    return text.replace(".", ",") if german else text


def _span(values, german: bool) -> str:
    low, high = min(values), max(values)
    if low == high:
        return _fmt(low, german)
    return f"{_fmt(low, german)}–{_fmt(high, german)}"


#: the German report's texts (whatever the app language; an English report writes the
#: sources of :data:`_TEXTS` with a decimal point)
REPORT_DE = {
    "COP %1": "COP %1",
    "monthly COP %1": "Monats-COP %1",
    "free cooling": "freie Kühlung",
    "chiller EER %1": "Kältemaschine EER %1",
    "chiller, monthly EER %1": "Kältemaschine, Monats-EER %1",
    "%1 % free cooling + chiller EER %2": "%1 % freie Kühlung + Kältemaschine EER %2",
    "%1 % free cooling + chiller, monthly EER %2":
        "%1 % freie Kühlung + Kältemaschine, Monats-EER %2",
    "free cooling (passive)": "freie Kühlung (passiv)",
    "chiller / reversible heat pump": "Kältemaschine / reversible Wärmepumpe",
    "free cooling (%1 %) and chiller": "freie Kühlung (%1 %) und Kältemaschine",
    "no cooling": "keine Kühlung",
    "no cooling (no cooling in the load data)": "keine Kühlung (keine Kühlung in den Lastdaten)",
}

_TEXTS = (
    QT_TRANSLATE_NOOP("DemandModel", "no cooling"),
    QT_TRANSLATE_NOOP("DemandModel", "no cooling (no cooling in the load data)"),
    QT_TRANSLATE_NOOP("DemandModel", "COP %1"),
    QT_TRANSLATE_NOOP("DemandModel", "monthly COP %1"),
    QT_TRANSLATE_NOOP("DemandModel", "free cooling"),
    QT_TRANSLATE_NOOP("DemandModel", "chiller EER %1"),
    QT_TRANSLATE_NOOP("DemandModel", "chiller, monthly EER %1"),
    QT_TRANSLATE_NOOP("DemandModel", "%1 % free cooling + chiller EER %2"),
    QT_TRANSLATE_NOOP("DemandModel", "%1 % free cooling + chiller, monthly EER %2"),
    QT_TRANSLATE_NOOP("DemandModel", "free cooling (passive)"),
    QT_TRANSLATE_NOOP("DemandModel", "chiller / reversible heat pump"),
    QT_TRANSLATE_NOOP("DemandModel", "free cooling (%1 %) and chiller"),
)


def _mode(german: bool, lang) -> str | None:
    """The language of a text: "de" (the German report), "en" (the English report: the
    English sources, untranslated) or None (the app language).  ``lang`` ("de" / "en")
    wins over ``german``."""
    if lang is not None:
        return "en" if str(lang).lower().startswith("en") else "de"
    return "de" if german else None


def _text(source: str, mode, *values) -> str:
    """``source`` (one of :data:`_TEXTS`) in the app language (``mode`` None or False),
    German ("de" or True: the German report) or as it is ("en": the English report), with
    ``values`` in its %1, %2, ... (one pass, ``table_import.fill``)."""
    if mode is True or mode == "de":
        template = REPORT_DE[source]
    elif mode == "en":
        template = source
    else:
        template = QCoreApplication.translate("DemandModel", source)
    return table_import.fill(template, *values)


def conversion_text(demand, *, german: bool = False, lang=None) -> str:
    """How a building load is converted, for notes and the report: "COP 4.5, free cooling",
    "COP 4.5, chiller EER 5.2", "COP 4.5, 50 % free cooling + chiller EER 5.2", "monthly COP
    3.9–5.2, …", "COP 4.5, no cooling" ("No cooling"; batch P1: "no cooling (no cooling in
    the load data)" for data without cooling, :func:`no_cooling_in_data`, whatever the
    cooling type); "" for a ground load.  App language, or German with a decimal comma
    (``german``: the German report), or the report language ``lang`` ("de": as ``german``;
    "en": the English texts with a decimal point)."""
    conv = conversion(demand)
    if conv.kind != KIND_BUILDING:
        return ""
    mode = _mode(german, lang)
    comma = mode == "de"
    if conv.monthly:
        heating = _text("monthly COP %1", mode, _span(conv.cop_monthly, comma))
        eer = _span(conv.eer_monthly, comma)
        chiller, mixed = "chiller, monthly EER %1", "%1 % free cooling + chiller, monthly EER %2"
    else:
        heating = _text("COP %1", mode, _fmt(conv.cop, comma))
        eer = _fmt(conv.eer, comma)
        chiller, mixed = "chiller EER %1", "%1 % free cooling + chiller EER %2"
    if conv.cooling_mode == NO_COOLING:
        cooling = _text("no cooling", mode)
    elif no_cooling_in_data(demand):
        cooling = _text("no cooling (no cooling in the load data)", mode)
    elif conv.cooling_mode == "passive":
        cooling = _text("free cooling", mode)
    elif conv.cooling_mode == "mixed":
        cooling = _text(mixed, mode, _fmt(conv.share or 0.0, comma), eer)
    else:
        cooling = _text(chiller, mode, eer)
    return f"{heating}, {cooling}"


def cooling_text(demand, *, german: bool = False, lang=None) -> str:
    """The cooling type of a building load ("free cooling (passive)", "chiller / reversible
    heat pump", "free cooling (50 %) and chiller", "no cooling"; "no cooling (no cooling in
    the load data)" for data without cooling, as :func:`conversion_text`); "" for a ground
    load.  App language,
    German (``german``) or the report language ``lang`` ("de" / "en"), as
    :func:`conversion_text`."""
    conv = conversion(demand)
    if conv.kind != KIND_BUILDING:
        return ""
    mode = _mode(german, lang)
    if conv.cooling_mode == NO_COOLING:
        return _text("no cooling", mode)
    if no_cooling_in_data(demand):
        return _text("no cooling (no cooling in the load data)", mode)
    if conv.cooling_mode == "passive":
        return _text("free cooling (passive)", mode)
    if conv.cooling_mode == "mixed":
        share = _fmt(conv.share or 0.0, mode == "de")
        return _text("free cooling (%1 %) and chiller", mode, share)
    return _text("chiller / reversible heat pump", mode)


__all__ = [
    "KIND_BUILDING",
    "KIND_GROUND",
    "COOLING_MODE_KEY",
    "COOLING_MODES",
    "NO_COOLING",
    "PEAK_DHW_KEY",
    "PEAK_DHW_INCLUDED_DEFAULT",
    "ZERO_LOAD_W",
    "LEGACY_COOLING_MODE",
    "DEFAULT_COOLING_MODE",
    "FREE_SHARE_KEY",
    "DEFAULT_FREE_SHARE",
    "COP_MODE_KEY",
    "COP_MODES",
    "COP_MONTHLY_KEY",
    "EER_MONTHLY_KEY",
    "DHW_SOURCE_KEY",
    "DHW_SOURCES",
    "DHW_PROFILE_KEY",
    "IMPORT_KEY",
    "ORIGINS",
    "VIEW_RESOLUTIONS",
    "RESOLUTION_OF_HOURS",
    "FALLBACK_COP",
    "FALLBACK_EER",
    "PROBLEM_CODES",
    "REPORT_DE",
    "Conversion",
    "LoadParts",
    "DemandSummary",
    "kind_of",
    "cooling_mode_of",
    "free_share_of",
    "cop_mode_of",
    "dhw_source_of",
    "dhw_on",
    "profile_split",
    "conversion",
    "month_index",
    "dhw_total_values",
    "dhw_building_w",
    "dhw_ground_w",
    "cooling_off",
    "building_parts",
    "ground_load",
    "peak_factors",
    "peak_dhw_included",
    "dhw_source_months",
    "peak_dhw_source_w",
    "load_is_zero",
    "data_cooling_mwh",
    "no_cooling_in_data",
    "aggregate",
    "energies",
    "bucket_peaks",
    "summary",
    "conversion_problem",
    "conversion_text",
    "cooling_text",
]
