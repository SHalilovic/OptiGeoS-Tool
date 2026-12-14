# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Backend-agnostic NLP driver: one problem, two solvers.

The joint (L + positions) problem is built once -- a linear objective, simple
bounds on L, a `LinearConstraint` for the minimum separation and one or two
`NonlinearConstraint`s carrying the analytic Jacobians -- and handed to either

* ``scipy``  -- `scipy.optimize.minimize(method="trust-constr")`, the original
  backend; or
* ``ipopt``  -- COIN-OR Ipopt through `cyipopt.minimize_ipopt`, which consumes
  the very same scipy constraint objects.

Only the driver changes, so a solver swap is never a reformulation.

**The two backends do not share an option namespace.**  trust-constr speaks
`gtol` / `xtol` / `barrier_tol` / `maxiter` / `verbose`; Ipopt speaks `tol` /
`max_iter` / `print_level` / `mu_strategy` / ... .  A run config therefore keys
`opt.options` by solver::

    opt:
      solver: ipopt
      options:
        scipy: {verbose: 2, gtol: 1.0e-4, xtol: 1.0e-4, maxiter: 150}
        ipopt: {print_level: 5, tol: 1.0e-4, max_iter: 150}

Each block is merged over `DEFAULT_OPTIONS[solver]`, so a config only states
what it changes.  A flat `options:` mapping (no solver keys) is still read as
the options of whichever solver is selected -- that is what the pre-Ipopt
configs meant, and it keeps them running unchanged.

Neither manager supplies a Lagrangian Hessian: the objective is linear and the
constraint Hessians would have to come from a second-order adjoint that does
not exist here.  trust-constr therefore gets a zero objective Hessian and
builds its own constraint curvature; Ipopt runs `hessian_approximation:
limited-memory` (L-BFGS), which is the direct analogue.

**Ipopt's linear solver: MUMPS by default, HSL if you bring your own licence.**
`opt.options.ipopt.linear_solver` defaults to `mumps`, which every free Ipopt
build ships -- nothing below matters unless a config asks for an HSL solver
(`ma27`, `ma57`, `ma77`, `ma86`, `ma97`). HSL is not bundled here: its licence
forbids redistributing the compiled library, so each user builds their own
from https://www.hsl.rl.ac.uk/ipopt/ (an academic licence is free) and points
`resolve_hsllib` at it with the `OPTIGEOS_HSL_LIB` env var -- never a repo
path, since the library itself can't be committed::

    meson setup builddir --buildtype=release --prefix=$HOME/opt/hsl
    meson compile -C builddir && meson install -C builddir
    export OPTIGEOS_HSL_LIB=$HOME/opt/hsl/lib/x86_64-linux-gnu/libcoinhsl.so

    opt:
      solver: ipopt
      options:
        ipopt: {linear_solver: ma27}

A config may instead set `opt.options.ipopt.hsllib` directly (e.g. for a
machine-specific override committed nowhere); that wins over the env var.
Asking for an HSL solver with neither raises before Ipopt gets the chance to
fail with a bare dlopen error.
"""
from __future__ import annotations

import os
import sys

import numpy as np
from scipy.optimize import (Bounds, LinearConstraint, NonlinearConstraint,
                            minimize)

SOLVERS = ("scipy", "ipopt")

#: Ipopt's linear solvers that come from HSL rather than being built in.
#: Every one of them needs a `libhsl.so`/`libcoinhsl.so` the user compiled
#: themselves from their own academic licence -- see `resolve_hsllib`.
HSL_LINEAR_SOLVERS = frozenset({"ma27", "ma57", "ma77", "ma86", "ma97"})

#: Env var pointing at that library. Never a repo path: the licence forbids
#: redistributing the compiled library, so it lives wherever the user built
#: it and is named here rather than in a committed config.
HSL_LIB_ENV_VAR = "OPTIGEOS_HSL_LIB"

#: Per-backend defaults. A config's `options:` block is merged over these.
DEFAULT_OPTIONS = {
    "scipy": {
        "verbose": 2,
        "gtol": 1e-4,
        "xtol": 1e-4,
        "barrier_tol": 1e-8,
        "maxiter": 150,
    },
    "ipopt": {
        "print_level": 5,
        "tol": 1e-4,
        "max_iter": 150,
        "constr_viol_tol": 1e-6,
        "acceptable_tol": 1e-3,
        "mu_strategy": "adaptive",
        # L-BFGS on the Lagrangian: no second-order adjoint exists here.
        "hessian_approximation": "limited-memory",
        "limited_memory_max_history": 10,
        # MUMPS is the linear solver every free Ipopt build ships. An Ipopt
        # built against HSL can override this from the config.
        "linear_solver": "mumps",
    },
}

#: Where each backend keeps its iteration cap, for the `--maxiter` override.
MAXITER_KEY = {"scipy": "maxiter", "ipopt": "max_iter"}


# ---------------------------------------------------------------------------
def resolve_solver(opt: dict, override: str | None = None) -> str:
    """`opt.solver` from a run config, with an optional CLI override."""
    name = override if override is not None else opt.get("solver", "scipy")
    name = str(name).strip().lower()
    if name not in SOLVERS:
        raise ValueError(f"solver must be one of {SOLVERS}, got {name!r}")
    return name


def resolve_options(opt: dict, solver: str, *, maxiter: int | None = None) -> dict:
    """The option dict for `solver`: defaults, then the config, then --maxiter.

    `opt.options` is either keyed by solver name or a flat dict meant for the
    selected solver (the pre-Ipopt form).
    """
    block = opt.get("options") or {}
    if not isinstance(block, dict):
        raise ValueError(f"opt.options must be a mapping, got {type(block).__name__}")
    if block and set(block) <= set(SOLVERS):
        # keyed by solver: pick this backend's block, ignore the other's
        block = block.get(solver) or {}
        if not isinstance(block, dict):
            raise ValueError(f"opt.options.{solver} must be a mapping")
    options = {**DEFAULT_OPTIONS[solver], **block}
    if maxiter is not None:
        options[MAXITER_KEY[solver]] = int(maxiter)
    if solver == "ipopt":
        resolve_hsllib(options)
    return options


def resolve_hsllib(options: dict) -> dict:
    """Fill in `options["hsllib"]` when `linear_solver` needs HSL.

    A config's own `hsllib` always wins. Otherwise, if `linear_solver` names
    an HSL solver, the `OPTIGEOS_HSL_LIB` env var supplies the path to the
    user's own compiled library -- HSL's licence forbids shipping it in the
    repo, so there is no default to fall back to. Mutates and returns
    `options`; a no-op for `mumps` (the default) or any non-HSL solver.
    """
    if options.get("linear_solver") not in HSL_LINEAR_SOLVERS:
        return options
    if "hsllib" in options:
        return options
    path = os.environ.get(HSL_LIB_ENV_VAR)
    if not path:
        raise ValueError(
            f"opt.options.ipopt.linear_solver: {options['linear_solver']!r} needs "
            "an HSL library, which cannot be shipped here (academic licence). "
            f"Build your own from https://www.hsl.rl.ac.uk/ipopt/ and either set "
            f"the {HSL_LIB_ENV_VAR} env var to the compiled "
            "libcoinhsl.so/libhsl.so, or set opt.options.ipopt.hsllib to that "
            "path directly. Leave linear_solver at the default 'mumps' to use "
            "the solver every free Ipopt build ships instead.")
    options["hsllib"] = path
    return options


# ---------------------------------------------------------------------------
def constraint_violation(constraints, x) -> float:
    """max_i max(lb_i - c_i(x), c_i(x) - ub_i, 0) over every constraint.

    trust-constr reports this itself; Ipopt does not, so it is recomputed here
    for both backends and the two numbers mean the same thing.
    """
    x = np.asarray(x, float)
    worst = 0.0
    for con in constraints:
        if isinstance(con, LinearConstraint):
            A = con.A
            val = np.asarray(A @ x if not hasattr(A, "toarray") else A.dot(x), float)
        elif isinstance(con, NonlinearConstraint):
            val = np.atleast_1d(np.asarray(con.fun(x), float))
        else:                                   # old-style dict constraint
            f = np.atleast_1d(np.asarray(con["fun"](x), float))
            val = f if con.get("type") == "eq" else np.minimum(f, 0.0)
            worst = max(worst, float(np.max(np.abs(val))) if len(val) else 0.0)
            continue
        lo = np.broadcast_to(np.asarray(con.lb, float), val.shape)
        hi = np.broadcast_to(np.asarray(con.ub, float), val.shape)
        gap = np.maximum(np.maximum(lo - val, val - hi), 0.0)
        if gap.size:
            worst = max(worst, float(np.max(gap)))
    return worst


def _import_minimize_ipopt():
    try:
        from cyipopt import minimize_ipopt
    except ImportError as exc:                  # pragma: no cover - env dependent
        raise ImportError(
            "solver: ipopt needs cyipopt, the Python binding for COIN-OR Ipopt.\n"
            "  conda install -c conda-forge cyipopt   (ships Ipopt + MUMPS)\n"
            "  pip install cyipopt                    (builds against an Ipopt\n"
            "                                          that pkg-config can find)\n"
            "Or select the always-available backend with --solver scipy."
        ) from exc
    return minimize_ipopt


def have_solver(solver: str) -> bool:
    """Is this backend usable here? scipy always is; ipopt needs cyipopt."""
    if solver == "scipy":
        return True
    if solver == "ipopt":
        try:
            _import_minimize_ipopt()
        except ImportError:
            return False
        return True
    raise ValueError(f"solver must be one of {SOLVERS}, got {solver!r}")


def _as_text(msg) -> str:
    return msg.decode() if isinstance(msg, bytes) else str(msg)


# ---------------------------------------------------------------------------
def solve(solver: str, *, fun, jac, x0, bounds: Bounds, constraints,
          hess=None, options=None, callback=None):
    """Run one backend on a problem both understand.

    Returns a `scipy.optimize.OptimizeResult` with `x`, `success`, `message`
    and `constr_violation` populated whichever backend ran.
    """
    constraints = list(constraints)
    x0 = np.asarray(x0, float)

    if solver == "scipy":
        res = minimize(fun=fun, jac=jac, hess=hess, x0=x0,
                       method="trust-constr", bounds=bounds,
                       constraints=constraints, callback=callback,
                       options=options)
        res.message = _as_text(res.message)
        return res

    if solver == "ipopt":
        minimize_ipopt = _import_minimize_ipopt()
        if callback is not None:
            # cyipopt's scipy shim has no per-iteration hook for Ipopt itself.
            print("  note: ipopt ignores the per-iteration callback")
        sys.stdout.flush()          # Ipopt writes its log from C, not Python
        try:
            res = minimize_ipopt(fun=fun, x0=x0, jac=jac, bounds=bounds,
                                 constraints=constraints, options=dict(options or {}))
        except TypeError as exc:
            raise TypeError(
                f"{exc}\nIpopt rejected an option. `linear_solver` is the usual "
                "culprit: an Ipopt built without MUMPS only accepts the HSL "
                "solvers. Set opt.options.ipopt.linear_solver to one your build "
                "has, or rebuild Ipopt --with-mumps.") from exc
        res.message = _as_text(res.message)
        # Ipopt status 0 = Solve_Succeeded, 1 = Solved_To_Acceptable_Level.
        # cyipopt only calls 0 a success; a design that met `acceptable_tol`
        # is still a usable answer, so both count and the message says which.
        res.success = int(res.status) in (0, 1)
        res.constr_violation = constraint_violation(constraints, res.x)
        return res

    raise ValueError(f"solver must be one of {SOLVERS}, got {solver!r}")
