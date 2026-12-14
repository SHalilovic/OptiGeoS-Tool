# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Command-line entry points. A run is one YAML config plus optional overrides."""
from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

import numpy as np

from optigeos_v2 import io, nlp, pipeline, report
from optigeos_v2.config import load_run_config
from optigeos_v2.src.FLS_classes import BHEFieldSolver


def _parser(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("config", type=Path, help="run config YAML")
    p.add_argument("--years", type=int)
    p.add_argument("--n-seg", type=int, dest="n_seg")
    p.add_argument("--nb", type=int)
    p.add_argument("--bhe-type", dest="bhe_type")
    p.add_argument("--suffix")
    p.add_argument("--resolution", choices=("optimisation", "simulation"))
    p.add_argument("--soil-constraint", dest="soil_constraint",
                   choices=("auto", "on", "off"),
                   help="boundary soil-temperature constraint (needs a geometry)")
    p.add_argument("--geometry", type=Path, help="property boundary geojson")
    p.add_argument("--results", type=Path)
    p.add_argument("--no-plots", action="store_true")
    p.add_argument("--show", action="store_true", help="open the figures")
    return p


def _overrides(args) -> dict:
    keys = ("years", "n_seg", "nb", "bhe_type", "suffix", "resolution",
            "results", "soil_constraint", "geometry")
    over = {k: getattr(args, k) for k in keys}
    if args.no_plots:
        over["plot_soil"] = False
    return over


def simulate_main(argv=None) -> int:
    args = _parser("Simulate a BHE field.").parse_args(argv)
    cfg = load_run_config(args.config, **_overrides(args))
    print(f"[{cfg.model}] {cfg.parameters.name}, {cfg.bhe_type}, {cfg.years} years")

    inp, resistances, solver = pipeline.build_all(cfg)
    report.report_resistances(cfg, resistances, inp.params, inp.params)

    res = pipeline.collect(cfg, inp, resistances, solver)
    report.report_profile(cfg, res, inp.nb)
    report.report_fluid(res)
    report.report_per_borehole(res, inp.positions, cfg.years)
    report.save_results(cfg, res, inp.positions)

    reference = None
    if cfg.compare_with_uniform and cfg.model != "uniform":
        reference = _uniform_reference(cfg, inp, resistances, solver, res)

    if not args.no_plots:
        report.plot_fluid_temperature(
            cfg, inp.time_sec, res["outlet_fluid_temperature"],
            res["inlet_fluid_temperature"], reference=reference, show=args.show)
        if cfg.plot_soil:
            report.plot_soil_map(
                cfg, solver, inp.params, inp.positions, inp.time_sec,
                z_eval=cfg.soil_z_fraction * inp.params["length"], show=args.show,
                delta_t_max=inp.params.get("Delta_T_max_border"))
    print(f"\nresults -> {cfg.results}")
    return 0


def _uniform_reference(cfg, inp, resistances, solver, res):
    """The two-part decomposition: same machinery with a uniform profile, and
    the plain uniform-flux solver. Their difference isolates the closure."""
    from optigeos_v2.src.FLS_classes import (BHEAnalyticalSolution,
                                             per_borehole_params)

    # the analytical solution of ONE borehole: its own flow (inp.params: total)
    bhe_solution = BHEAnalyticalSolution(per_borehole_params(inp.params, inp.nb),
                                         resistances)
    base = BHEFieldSolver(inp.q_sys_full, inp.params, eval_xy=None,
                          bhe_solution=bhe_solution, output_celsius=False)
    flat = pipeline.build_solver(cfg, inp, bhe_solution,
                                 resistances["analytical"]["RD1"], uniform=True)
    L = inp.params["length"]
    t_base, _ = pipeline.fluid_series(base, L, inp.positions, inp.time_sec)
    t_flat, _ = pipeline.fluid_series(flat, L, inp.positions, inp.time_sec)

    print(f"\n   {'':<30}{'peak':>9}{'mean last yr':>15}")
    for nm, T in (("optigeos (impulse conv)", t_base),
                  ("same machinery, UNIFORM", t_flat),
                  (f"same machinery, COUPLED", res["outlet_fluid_temperature"])):
        print(f"   {nm:<30}{T.max():9.2f}{T[-8760:].mean():15.2f}")
    print(f"   implementation drift (max |uniform - optigeos|): "
          f"{np.max(np.abs(t_flat - t_base)):.2e} K")
    return t_base


def optimize_main(argv=None) -> int:
    p = _parser("Optimise a BHE field.")
    p.add_argument("--mode", choices=("length", "joint"), default=None)
    p.add_argument("--maxiter", type=int)
    p.add_argument("--cvt-beta", dest="cvt_beta", metavar="BETA|auto",
                   help="joint mode: sharpness of the flow-biased CVT density "
                        "exp(-beta*x.v_hat) for the initial layout, in 1/m; "
                        "'auto' picks the largest beta that keeps every cell's "
                        "weighted centroid d_min/2 inside its own cell")
    p.add_argument("--solver", choices=nlp.SOLVERS,
                   help="joint mode: the NLP backend. 'scipy' is "
                        "trust-constr, 'ipopt' is COIN-OR Ipopt via cyipopt. "
                        "Each reads its own block of opt.options")
    args = p.parse_args(argv)
    cfg = load_run_config(args.config, **_overrides(args))
    if args.cvt_beta is not None:
        cfg = replace(cfg, opt={**cfg.opt, "cvt_beta": args.cvt_beta})
    if args.solver is not None:
        cfg = replace(cfg, opt={**cfg.opt, "solver": args.solver})
    mode = args.mode or cfg.opt.get("mode", "length")
    from optigeos_v2 import optimize
    return optimize.run(cfg, mode, maxiter=args.maxiter, show=args.show,
                        plots=not args.no_plots)
