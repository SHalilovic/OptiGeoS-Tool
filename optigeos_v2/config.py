# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run configuration: one YAML file describes one run."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml

MODELS = ("uniform", "coupled1d", "coupled2d")
SOIL_CONSTRAINT = ("auto", "on", "off")
GROUND_LOAD_CONSTRAINT = ("auto", "on", "off")
BHE_TYPES = ("1U", "2U", "CXA", "CXC")
FLOW_CONFIGS_2U = ("adjacent", "diagonal")
# "uniform": N_s uniform arc-length boundary points x n_soil_z uniform
#   absolute depths in (0, L) -- n_soil_z=1 is IDENTICAL to today's single
#   shared depth (soil_z_fraction * L), the default; n_soil_z>1 is new,
#   opt-in behaviour (more constraint rows, no depth root-finding).
# "adaptive": boundary points equidistributed by the local tangential
#   gradient of the boundary profile, each evaluated at its own exact
#   argmax depth -- see src/sensor_placement.py and
#   case_studies/max_deltaT_depth/theory_sensor_placement.tex.
SENSOR_PLACEMENT = ("uniform", "adaptive")

# (n_times, n_fine). There is no depth-quadrature knob: those integrals are
# closed form -- see optigeos_v2/closed_form_depth_integrals.tex.
RESOLUTIONS = {"optimisation": (40, 600), "simulation": (60, 2000)}

HOURS_IN_YEAR = 8760
DT = 3600.0


@dataclass(frozen=True)
class RunConfig:
    root: Path
    demand: Path
    parameters: Path
    results: Path
    positions: Path | None = None
    geometry: Path | None = None
    # optional second demand series for the ground-load fluid-temperature
    # constraint (a copy of the peak-load one, typically with tighter bounds
    # and a coarser, e.g. monthly, discretization) -- see GROUND_LOAD_CONSTRAINT
    ground_demand: Path | None = None
    suffix: str = ""
    model: str = "uniform"
    bhe_type: str = "1U"
    flow_configuration_2U: str | None = "adjacent"
    years: int = 20
    n_seg: int = 8
    nb: int | None = None
    resolution: str = "simulation"
    n_times: int = 60
    n_fine: int = 2000
    plot_soil: bool = True
    plot_pad: float = 50.0
    plot_coarsity: float = 0.2
    soil_z_fraction: float = 0.5
    sensor_spacing: float = 10.0
    sensor_placement: str = "uniform"   # uniform | adaptive -- see SENSOR_PLACEMENT
    n_soil_z: int = 1                   # "uniform" mode only; 1 = today's behaviour
    n_soil_sensors: int = 16            # "adaptive" mode only: sensor budget
    soil_constraint: str = "auto"   # auto | on | off
    # peak-load fluid-temperature constraint (T_min/T_max) is always on;
    # ground-load is its optional sibling -- see GROUND_LOAD_CONSTRAINT
    ground_load_constraint: str = "auto"   # auto | on | off
    compare_with_uniform: bool = True
    opt: dict = field(default_factory=dict)

    @property
    def nt(self) -> int:
        return self.years * HOURS_IN_YEAR

    @property
    def t_max(self) -> float:
        return self.nt * DT

    def out(self, name: str, ext: str) -> Path:
        return self.results / f"{name}{self.suffix}.{ext}"


_FLAT = {"paths": ("demand", "parameters", "positions", "geometry",
                   "ground_demand", "results")}


def _flatten(raw: dict) -> dict:
    out = {}
    for key, val in raw.items():
        if key in ("paths", "bhe", "run", "plot", "constraints"):
            out.update(val or {})
        elif key == "resolution" and isinstance(val, dict):
            out.update(val)
        else:
            out[key] = val
    if "type" in out:
        out.setdefault("bhe_type", out.pop("type"))
        out.pop("type", None)
    return out


def load_run_config(path: str | Path, **overrides) -> RunConfig:
    """Read a run config. Relative paths resolve against the config's own folder."""
    path = Path(path).resolve()
    raw = _flatten(yaml.safe_load(path.read_text()) or {})
    raw.update({k: v for k, v in overrides.items() if v is not None})

    root = Path(raw.pop("root", path.parent))
    if not root.is_absolute():
        root = (path.parent / root).resolve()

    known = RunConfig.__dataclass_fields__
    unknown = set(raw) - set(known)
    if unknown:
        raise ValueError(f"{path.name}: unknown config keys {sorted(unknown)}")

    for name in _FLAT["paths"]:
        if raw.get(name) is not None:
            p = Path(raw[name])
            raw[name] = p if p.is_absolute() else (root / p).resolve()

    cfg = RunConfig(root=root, **raw)

    if cfg.model not in MODELS:
        raise ValueError(f"model must be one of {MODELS}, got {cfg.model!r}")
    if cfg.bhe_type not in BHE_TYPES:
        raise ValueError(f"bhe_type must be one of {BHE_TYPES}, got {cfg.bhe_type!r}")
    if cfg.soil_constraint not in SOIL_CONSTRAINT:
        raise ValueError(f"soil_constraint must be one of {SOIL_CONSTRAINT}, "
                         f"got {cfg.soil_constraint!r}")
    if cfg.soil_constraint == "on" and cfg.geometry is None:
        raise ValueError("soil_constraint: on requires a `geometry` "
                         "(a property boundary the sensors sit on)")
    if cfg.sensor_placement not in SENSOR_PLACEMENT:
        raise ValueError(f"sensor_placement must be one of {SENSOR_PLACEMENT}, "
                         f"got {cfg.sensor_placement!r}")
    if cfg.n_soil_z < 1:
        raise ValueError(f"n_soil_z must be >= 1, got {cfg.n_soil_z}")
    if cfg.n_soil_sensors < 1:
        raise ValueError(f"n_soil_sensors must be >= 1, got {cfg.n_soil_sensors}")
    if cfg.geometry is not None and not cfg.geometry.exists():
        raise FileNotFoundError(f"geometry: {cfg.geometry}")
    if cfg.ground_load_constraint not in GROUND_LOAD_CONSTRAINT:
        raise ValueError(f"ground_load_constraint must be one of "
                         f"{GROUND_LOAD_CONSTRAINT}, got {cfg.ground_load_constraint!r}")
    if cfg.ground_load_constraint == "on" and cfg.ground_demand is None:
        raise ValueError("ground_load_constraint: on requires a `ground_demand` "
                         "(the ground-load demand csv)")
    if cfg.ground_demand is not None and not cfg.ground_demand.exists():
        raise FileNotFoundError(f"ground_demand: {cfg.ground_demand}")
    if cfg.flow_configuration_2U not in FLOW_CONFIGS_2U + (None,):
        raise ValueError(f"flow_configuration_2U must be one of {FLOW_CONFIGS_2U}, "
                         f"got {cfg.flow_configuration_2U!r}")
    if cfg.years < 1:
        raise ValueError(f"years must be >= 1, got {cfg.years}")
    if cfg.n_seg < 1:
        raise ValueError(f"n_seg must be >= 1, got {cfg.n_seg}")
    for name in ("demand", "parameters"):
        if not getattr(cfg, name).exists():
            raise FileNotFoundError(f"{name}: {getattr(cfg, name)}")

    if "resolution" not in raw or cfg.resolution not in RESOLUTIONS:
        if cfg.resolution not in RESOLUTIONS:
            raise ValueError(f"resolution must be one of {sorted(RESOLUTIONS)}, "
                             f"got {cfg.resolution!r}")
    explicit = {k for k in ("n_times", "n_fine") if k in raw}
    if not explicit:
        n_times, n_fine = RESOLUTIONS[cfg.resolution]
        cfg = replace(cfg, n_times=n_times, n_fine=n_fine)
    return cfg
