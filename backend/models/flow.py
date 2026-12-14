# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The flow control of a BHE system: fixed-spread flow, constant or variable (the soil and flow batch).

With a fixed temperature spread the tool sizes the design flow at the largest ground load:
``m_d = max(Q_h / (c_p dT_h), Q_c / (c_p dT_c))`` (heating and cooling have separate
spreads).  Without the variable flow that one constant flow runs every hour.  With the
variable flow (:attr:`FlowControl.variable`) the pump holds the spread every hour between
``min_fraction * m_d`` and ``m_d``; hours without a ground load count as pump off.  The
variable flow is used by simulations and by the final check of an optimization, for hourly
profiles on a 1-h step only (:meth:`FlowControl.applies`); the optimizer keeps the constant
design flow.  The computation is in :mod:`backend.services.flow_control`.

Plain data (no numpy), so it travels with a configuration and into a run folder
(:meth:`FlowControl.to_dict`).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

#: the default minimum flow of the variable flow [% of the design flow]
DEFAULT_MIN_FLOW_PERCENT = 10.0


def _positive(value, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"FlowControl: {name} must be a number, got {value!r}") from None
    if not (math.isfinite(number) and number > 0.0):
        raise ValueError(f"FlowControl: {name} must be > 0, got {value!r}")
    return number


@dataclass(frozen=True)
class FlowControl:
    """The fixed temperature spreads of a BHE system and whether its flow is variable.

    ``spread_heat_k`` / ``spread_cool_k``: the spread between the borehole outlet and inlet
    in heating (ground load > 0) and in cooling (ground load < 0) [K], both > 0.
    ``variable``: the pump holds the spread every hour (else one constant design flow).
    ``min_fraction``: the lowest pump flow as a share of the design flow, in (0, 1]
    (default :data:`DEFAULT_MIN_FLOW_PERCENT` / 100).
    """

    spread_heat_k: float
    spread_cool_k: float
    variable: bool = False
    min_fraction: float = DEFAULT_MIN_FLOW_PERCENT / 100.0

    def __post_init__(self):
        object.__setattr__(self, "spread_heat_k", _positive(self.spread_heat_k, "spread_heat_k"))
        object.__setattr__(self, "spread_cool_k", _positive(self.spread_cool_k, "spread_cool_k"))
        object.__setattr__(self, "variable", bool(self.variable))
        try:
            fraction = float(self.min_fraction)
        except (TypeError, ValueError):
            raise ValueError(f"FlowControl: min_fraction must be a number, got "
                             f"{self.min_fraction!r}") from None
        if not (math.isfinite(fraction) and 0.0 < fraction <= 1.0):
            raise ValueError(f"FlowControl: min_fraction must lie in (0, 1], got "
                             f"{self.min_fraction!r}")
        object.__setattr__(self, "min_fraction", fraction)

    def to_dict(self) -> dict:
        """``{"variable", "spread_heat_k", "spread_cool_k", "min_fraction"}`` (plain JSON)."""
        return {"variable": self.variable, "spread_heat_k": self.spread_heat_k,
                "spread_cool_k": self.spread_cool_k, "min_fraction": self.min_fraction}

    @classmethod
    def from_dict(cls, d) -> Optional["FlowControl"]:
        """The flow control of :meth:`to_dict` (a FlowControl is returned as it is); None for
        None or ``{}``.  A missing cooling spread is the heating spread, a missing
        ``min_fraction`` the default."""
        if d is None or isinstance(d, cls):
            return d
        if not d:
            return None
        heat = d["spread_heat_k"]
        cool = d.get("spread_cool_k")
        return cls(spread_heat_k=heat, spread_cool_k=heat if cool is None else cool,
                   variable=bool(d.get("variable", False)),
                   min_fraction=d.get("min_fraction", DEFAULT_MIN_FLOW_PERCENT / 100.0))

    def applies(self, step_h, profile_h) -> bool:
        """The variable flow is used: it is on and the run has an hourly profile on a 1-h step."""
        try:
            return bool(self.variable) and float(step_h) == 1.0 == float(profile_h)
        except (TypeError, ValueError):
            return False


def flow_control_of(value) -> Optional[FlowControl]:
    """``value`` as a :class:`FlowControl`: a FlowControl, its :meth:`FlowControl.to_dict`, or
    None / ``{}`` (None)."""
    if value is None or isinstance(value, FlowControl):
        return value
    if isinstance(value, dict):
        return FlowControl.from_dict(value)
    raise TypeError(f"flow_control must be a FlowControl, a dict or None, got "
                    f"{type(value).__name__}")


__all__ = ["DEFAULT_MIN_FLOW_PERCENT", "FlowControl", "flow_control_of"]
