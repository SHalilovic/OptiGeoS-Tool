# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Monte Carlo uncertainty propagation for a fixed-length, fixed-position
single-system simulation.

Runs the same forward model `pipeline.run_model` exercises, repeatedly, under
randomized soil parameters and demand, and returns the cloud of outlet/inlet fluid
temperature time series it produces. This is deliberately not an optimization
feature: length and borehole positions are held fixed at whatever `cfg.parameters`
and `cfg.positions` state -- see `optigeos_v2/optimize.py` for the design-variable
side. Only the single-system pipeline (`RunConfig.model in {uniform, coupled1d,
coupled2d}`) is covered, not `multipop` (multi-system).

Example
-------
    import scipy.stats as st
    from optigeos_v2.config import load_run_config
    from optigeos_v2 import uncertainty, report

    cfg = load_run_config("configs/uniform.yaml", years=5)
    res = uncertainty.simulate_with_uncertainty(
        cfg,
        soil_distributions={
            "thermal_conductivity_soil": st.norm(loc=1.9, scale=0.15),
            "volumetric_heat_capacity_soil": st.norm(loc=2.052e6, scale=1.5e5),
        },
        demand_std=500.0,           # W, flat; or an (8760,) array for a seasonal profile
        n_samples=200, seed=0,
    )
    report.plot_fluid_temperature_uncertainty(cfg, res)
"""
from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from optigeos_v2 import pipeline
from optigeos_v2.config import HOURS_IN_YEAR, RunConfig
from optigeos_v2.src.FLS_classes import BHEAnalyticalSolution

# length/positions are what this feature holds fixed -- perturbing them here would
# silently turn a UQ run into an ad hoc, ungoverned design search
_FIXED_KEYS = {"length", "positions", "number_of_boreholes"}

# one worker's constant context, set once by `_init_worker` -- avoids re-pickling
# `params`/`positions`/`time_sec` to every draw, only the per-draw seed is submitted
_CTX: dict = {}


@dataclass
class UncertaintyResult:
    """One Monte Carlo run's outlet/inlet fluid temperature cloud, degC."""
    time_sec: np.ndarray
    outlet_samples: np.ndarray          # (n_samples, Nt)
    inlet_samples: np.ndarray           # (n_samples, Nt)
    soil_draws: dict[str, np.ndarray] = field(default_factory=dict)  # {param: (n_samples,)}


def _init_worker(cfg, params, positions, nb, time_sec, demand_mean_1yr,
                 demand_std, soil_distributions) -> None:
    _CTX.update(cfg=cfg, params=params, positions=positions, nb=nb,
               time_sec=time_sec, demand_mean_1yr=demand_mean_1yr,
               demand_std=demand_std, soil_distributions=soil_distributions)


def _run_one_draw(seed_seq: np.random.SeedSequence):
    """One forward solve at a randomized soil/demand draw. Runs in a worker
    process; everything it needs but the seed lives in `_CTX` (see `_init_worker`)."""
    cfg, params, positions, nb, time_sec, demand_mean_1yr, demand_std, soil_distributions = (
        _CTX["cfg"], _CTX["params"], _CTX["positions"], _CTX["nb"], _CTX["time_sec"],
        _CTX["demand_mean_1yr"], _CTX["demand_std"], _CTX["soil_distributions"])
    rng = np.random.default_rng(seed_seq)

    sampled = dict(params)
    draws = {}
    for key, dist in soil_distributions.items():
        v = float(dist.rvs(random_state=rng))
        sampled[key] = v
        draws[key] = v

    demand_1yr = demand_mean_1yr + rng.normal(0.0, demand_std)
    q_sys_full = np.tile(demand_1yr, cfg.years)

    resistances, fluid = pipeline.build_resistances(cfg, sampled, nb)
    bhe_solution = BHEAnalyticalSolution(fluid, resistances)   # one borehole's flow
    rd1 = resistances["analytical"]["RD1"]
    inp = pipeline.Inputs(params=sampled, positions=positions, nb=nb,
                          q_sys_full=q_sys_full, time_sec=time_sec)
    solver = pipeline.build_solver(cfg, inp, bhe_solution, rd1)
    outlet, inlet = pipeline.fluid_series(solver, sampled["length"], positions, time_sec)
    return outlet, inlet, draws


def simulate_with_uncertainty(
    cfg: RunConfig, *,
    soil_distributions: dict | None = None,
    demand_std: float | np.ndarray = 0.0,
    n_samples: int = 200,
    seed: int | None = None,
    n_workers: int | None = None,
) -> UncertaintyResult:
    """Run `n_samples` forward solves at the fixed (length, positions) `cfg`
    states, perturbing soil parameters and demand, and collect the outlet/inlet
    fluid temperature cloud.

    `soil_distributions` maps a `load_parameters` key (e.g.
    "thermal_conductivity_soil") to a frozen `scipy.stats` distribution; every
    parameter not named there is held at the value the YAML file states.
    `demand_std` is the per-hour standard deviation added to the `demand.csv`
    mean -- a scalar (constant over the year) or an `(HOURS_IN_YEAR,)` array (e.g.
    wider in winter) -- with hours drawn independently, no cross-hour correlation.
    Draws are independent forward solves, run across `n_workers` processes
    (default: one per CPU, capped at `n_samples`).
    """
    soil_distributions = dict(soil_distributions or {})
    bad = _FIXED_KEYS & soil_distributions.keys()
    if bad:
        raise ValueError(
            f"soil_distributions must not perturb {sorted(bad)} -- length and "
            f"positions are held fixed by design in simulate_with_uncertainty; "
            f"vary them through optimize.py instead.")

    inp = pipeline.load_inputs(cfg)
    missing = soil_distributions.keys() - inp.params.keys()
    if missing:
        raise KeyError(f"soil_distributions names {sorted(missing)}, not present "
                       f"in {cfg.parameters.name}'s parameters")

    demand_mean_1yr = np.asarray(inp.q_sys_full[:HOURS_IN_YEAR], float)
    demand_std = np.asarray(demand_std, float)
    if demand_std.ndim == 0:
        demand_std = np.full(HOURS_IN_YEAR, float(demand_std))
    elif demand_std.shape != (HOURS_IN_YEAR,):
        raise ValueError(f"demand_std must be a scalar or shape "
                         f"({HOURS_IN_YEAR},), got {demand_std.shape}")

    seed_seqs = np.random.SeedSequence(seed).spawn(n_samples)
    n_workers = n_workers or min(n_samples, os.cpu_count() or 1)

    init_args = (cfg, inp.params, inp.positions, inp.nb, inp.time_sec,
                demand_mean_1yr, demand_std, soil_distributions)
    with ProcessPoolExecutor(max_workers=n_workers, initializer=_init_worker,
                             initargs=init_args) as ex:
        results = list(ex.map(_run_one_draw, seed_seqs))

    outlet_samples = np.stack([r[0] for r in results])
    inlet_samples = np.stack([r[1] for r in results])
    soil_draws = {k: np.array([r[2][k] for r in results]) for k in soil_distributions}
    return UncertaintyResult(time_sec=inp.time_sec, outlet_samples=outlet_samples,
                             inlet_samples=inlet_samples, soil_draws=soil_draws)


