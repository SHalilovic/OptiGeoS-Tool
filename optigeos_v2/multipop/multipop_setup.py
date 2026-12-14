# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
multipop_setup.py -- construction helpers shared by the two case studies.

Builds a MultiPopCoupledModel from optigeos' own parameter dictionary
(`helpers.load_parameters`), one population per group of identical boreholes.

BOREHOLE RESISTANCES are computed ONCE per BHE type at a FIXED reference
length `L_ref` and then held constant, exactly as production does
(`optimize_only_length.py`: `L=standard_length`).  The weak length
dependence of R^Delta through the Nusselt entrance correction is therefore
outside the model, and the analytic gradients treat R^Delta as
L-independent -- the same convention as the existing coupled-1D gradients.
Re-deriving the resistances at every trial length would make the finite
difference of the forward model disagree with the analytic gradient at the
1e-5 level, which is a property of the test, not of the gradient.

planning tool (T3): `make_bhe_solution` keeps a process-wide memo of its
results, keyed on every input (see there).  The joint length correction builds a
new `ModelBuilder` per tuple of lengths, and a coupled-2D field one population
per borehole; both used to recompute identical 2U multipole solutions.
"""
import collections
import pickle
import threading

import numpy as np

try:                                             # in-repo layout
    from optigeos_v2.src.FLS_classes import (BHE_1U, BHE_2U, BHE_CXA,
                                             BHE_CXC, BHEAnalyticalSolution,
                                             BHEFieldSolver)
except ImportError:                              # flat layout
    from optigeos_v2.src.FLS_classes import (BHE_1U, BHE_2U, BHE_CXA, BHE_CXC,
                                 BHEAnalyticalSolution, BHEFieldSolver)

from optigeos_v2.multipop.multipop_kernel import MultiPopCoupledModel, Population, System

BHE_CLASSES = {"1U": BHE_1U, "2U": BHE_2U, "CXA": BHE_CXA, "CXC": BHE_CXC}

__all__ = ["BHE_CLASSES", "FLOW_CONVENTIONS", "make_bhe_solution",
           "ModelBuilder", "align_histories", "SOLUTION_CACHE_SIZE",
           "clear_solution_cache"]

# planning tool (T3): the memo of `make_bhe_solution` -- at most this many
# solutions (a few kB each), the least recently used dropped first
SOLUTION_CACHE_SIZE = 64
_SOLUTIONS = collections.OrderedDict()
_SOLUTIONS_LOCK = threading.Lock()


def align_histories(loads, ages_h, n_horizon):
    """Place per-system load histories on ONE common hourly axis.

    A system commissioned before the design instant has already warmed the
    ground, and the finite-line-source superposition carries that forward as a
    LOAD HISTORY, not as an initial temperature field -- its Green's function
    is derived under a uniform initial temperature, so there is no propagator
    for an arbitrary u_0(x).  Extending the axis backwards is therefore the
    representation, not a workaround (Lemma 1 of theory_multi_system.tex).

    loads[i]  : hourly load of system i covering [t0_i, T_end]; it must have at
                least ages_h[i] + n_horizon samples and is taken from the END.
    ages_h[i] : hours system i has run BEFORE the design instant (0 = new).
    n_horizon : hours of the common design horizon [0, T_end].

    Returns (aligned, n_pre) with `aligned` of shape (S, n_pre + n_horizon),
    n_pre = max(ages_h).  Index n_pre is the design instant t = 0, and a
    system commissioned later carries leading zeros -- i.e. its boreholes are
    present in the ground operator but idle, which is exact for the field and
    leaves only the zero-net-load redistribution discussed in Sec. 6 of the
    note.
    """
    ages = [int(a) for a in ages_h]
    n_pre, n_h = max(ages), int(n_horizon)
    if min(ages) < 0:
        raise ValueError("ages_h must be non-negative (hours before t=0)")
    out = np.zeros((len(ages), n_pre + n_h))
    for i, (q, a) in enumerate(zip(loads, ages)):
        q = np.asarray(q, float)
        if q.size < a + n_h:
            raise ValueError(f"system {i}: load has {q.size} h, needs "
                             f"{a + n_h} h ({a} h of history + {n_h} h horizon)")
        out[i, n_pre - a:] = q[-(a + n_h):]
    return out, n_pre


FLOW_CONVENTIONS = ("per_borehole", "system", "shared")


def _mean_soil(a, b):
    """(alpha, ks) between two systems without a given cross soil: the common
    soil of two equal own soils, else the arithmetic means of lambda and of
    C = lambda/alpha, with alpha = mean(lambda) / mean(C)."""
    la, lb = a["thermal_conductivity_soil"], b["thermal_conductivity_soil"]
    aa, ab = a["thermal_diffusivity_soil"], b["thermal_diffusivity_soil"]
    if la == lb and aa == ab:
        return aa, la
    lam = 0.5 * (la + lb)
    cap = 0.5 * (la / aa + lb / ab)
    return lam / cap, lam


def make_bhe_solution(FLS_params, kind, L_ref, flow_per_bhe, geom_over=None,
                      solution_flow=None):
    """(BHEAnalyticalSolution, RD1) for one BHE type at the reference length.

    planning tool (2026-11-10): the resistances AND the analytical solution
    use ``flow_per_bhe`` (kg/s), the flow through one borehole -- beta =
    1/(R^Delta m_dot c_p) is a property of one borehole.  ``solution_flow``
    (kg/s) gives the analytical solution another flow; only the legacy flow
    conventions of `ModelBuilder` use it ("system": the system's total flow,
    "shared": ``FLS_params["flow_rate_fluid"]``).

    planning tool (T3): the result is memoised process-wide, keyed on every
    input (``kind``, ``L_ref``, ``flow_per_bhe``, ``solution_flow``,
    ``geom_over`` and the whole ``FLS_params``, pickled); an equal call returns
    the same ``(solution, RD1)`` objects.  `BHEAnalyticalSolution` is assigned
    only in its ``__init__``, so sharing it is safe (one `ModelBuilder` already
    shares it between its builds).  Bit for bit the numbers of a new
    computation.  An input that cannot be pickled computes without the memo; at
    most `SOLUTION_CACHE_SIZE` entries are kept; `clear_solution_cache` empties
    it.  Thread-safe (two threads may compute the same solution once each).
    """
    try:
        key = _solution_key(FLS_params, kind, L_ref, flow_per_bhe, geom_over,
                            solution_flow)
    except Exception:  # noqa: BLE001  (an unpicklable input: no memo for this call)
        key = None
    if key is not None:
        with _SOLUTIONS_LOCK:
            hit = _SOLUTIONS.get(key)
            if hit is not None:
                _SOLUTIONS.move_to_end(key)
                return hit
    out = _new_bhe_solution(FLS_params, kind, L_ref, flow_per_bhe, geom_over,
                            solution_flow)
    if key is not None:
        with _SOLUTIONS_LOCK:
            _SOLUTIONS[key] = out
            _SOLUTIONS.move_to_end(key)
            while len(_SOLUTIONS) > SOLUTION_CACHE_SIZE:
                _SOLUTIONS.popitem(last=False)
    return out


def clear_solution_cache():
    """Empty the memo of `make_bhe_solution` (planning tool, T3; for checks)."""
    with _SOLUTIONS_LOCK:
        _SOLUTIONS.clear()


def _plain(value):
    """`value` with a numpy array as its dtype, shape and nested list (memo key)."""
    if isinstance(value, np.ndarray):
        return ("ndarray", value.dtype.str, value.shape, value.tolist())
    return value


def _solution_key(FLS_params, kind, L_ref, flow_per_bhe, geom_over, solution_flow):
    """The memo key of one `make_bhe_solution` call: its inputs, pickled."""
    return pickle.dumps((
        str(kind), float(L_ref), float(flow_per_bhe),
        None if solution_flow is None else float(solution_flow),
        sorted((str(k), _plain(v)) for k, v in (geom_over or {}).items()),
        sorted((str(k), _plain(v)) for k, v in FLS_params.items())),
        protocol=4)


def _new_bhe_solution(FLS_params, kind, L_ref, flow_per_bhe, geom_over=None,
                      solution_flow=None):
    """`make_bhe_solution` without the memo."""
    fluid = dict(FLS_params); fluid["flow_rate_fluid"] = float(flow_per_bhe)
    geom = dict(FLS_params); geom.update(geom_over or {})
    res = BHE_CLASSES[kind](fluid, geom, L=float(L_ref)).calculate()
    sol_params = (fluid if solution_flow is None
                  else dict(FLS_params, flow_rate_fluid=float(solution_flow)))
    return BHEAnalyticalSolution(sol_params, res), res["analytical"]["RD1"]


class ModelBuilder:
    """
    Rebuilds a MultiPopCoupledModel for a new design without recomputing the
    design-independent parts (BHE solutions, resistances).

    pop_defs : list of dict(members, kind, system, geom=None, L_ref=None)
    sys_defs : list of dict(load, flow_total, params=None)

    planning tool additions:
      * ``flow_convention`` -- which flow the analytical BHE solution and the
        fluid (power) term of system X see.  ``flow_total`` is the system's
        total flow, shared equally by its N_X boreholes:
          - ``"per_borehole"`` (default since 2026-11-10, the app): one
            borehole's flow ``flow_total / N_X`` -- the flow of the resistances
            -- in the analytical solution, and the per-borehole load over the
            per-borehole capacity rate ``C_f / N_X`` in the fluid term.  One
            system alone gives the single-system solvers' fluid temperatures,
            whatever its borehole count.
          - ``"system"`` (legacy, the app before 2026-11-10): the system's
            TOTAL flow in the analytical solution and ``C_f`` in the fluid
            term, so every beta and the fluid term are N_X times too small.
            Kept only to reproduce earlier runs.
          - ``"shared"`` (legacy, the case-study scripts -- the default
            before 2026-11-10): ``FLS_params["flow_rate_fluid"]`` in every
            system's analytical solution and ``C_f`` in the fluid term.
            Pass it to reproduce the case-study numbers.
        The inlet of system X is always ``T_out - load / C_f`` (total load
        over total flow).
      * ``sys_defs[X]["params"]``: FLS overrides of system X (fluid
        properties), used for its resistances, analytical solution and C_f;
      * ``pop_defs[i]["geom"]["borehole_diameter"]``: the population's own
        borehole radius in the ground model (before: one rb for all);
      * ``pop_defs[i]["L_ref"]``: the population's resistance reference length.

    planning tool (the soil and flow batch), per-system soil:
      * ``sys_defs[X]["soil"]``: optional ``{"thermal_conductivity_soil",
        "thermal_diffusivity_soil", "geothermal_gradient"}`` (SI floats), the
        own soil of system X.  It goes into the system's parameters, so its
        resistances (multipole with lambda_X), analytical solution, C_f and the
        population solver (ground term, V normalisation, peak pulse) use it,
        and it is the soil of every population pair within system X;
      * ``cross_soil``: optional ``{(X, Y): {"thermal_conductivity_soil": lam,
        "thermal_diffusivity_soil": alpha}}`` (X < Y; (Y, X) is read too), the
        soil between the populations of two systems.  A pair without an entry
        takes the common soil of two equal own soils, otherwise the arithmetic
        means of lambda and of C = lambda/alpha, alpha = mean(lambda)/mean(C)
        (scripts with flat parameters only; the joint service passes every
        pair).  ``ground["alpha"]`` and ``ground["ks"]`` are then (P, P)
        population-pair matrices (`multipop_kernel`); equal soils everywhere
        give the former model bit for bit.
    """

    def __init__(self, FLS_params, pop_defs, sys_defs, time_sec, L_ref=100.0,
                 knobs=None, flow_convention="per_borehole", cross_soil=None):
        if flow_convention not in FLOW_CONVENTIONS:
            raise ValueError(f"unknown flow_convention {flow_convention!r} "
                             f"(expected one of {FLOW_CONVENTIONS})")
        self.P = dict(FLS_params)
        self.pop_defs = [dict(d) for d in pop_defs]
        self.sys_defs = [dict(d) for d in sys_defs]
        self.time_sec = np.asarray(time_sec, float)
        self.L_ref = float(L_ref)
        self.flow_convention = flow_convention
        self.knobs = dict(n_seg=6, n_times=20, n_fine=220, n_quad_f=160)
        self.knobs.update(knobs or {})
        params = []
        for s in self.sys_defs:
            p = dict(self.P)
            p.update(s.get("params") or {})
            p.update(s.get("soil") or {})      # planning tool: the system's own soil
            params.append(p)
        self.params = params
        self.C_f = [float(s["flow_total"]) * p["specific_heat_capacity_fluid"]
                    for s, p in zip(self.sys_defs, params)]
        nb_of_sys = [sum(len(np.atleast_1d(d["members"]))
                         for d in self.pop_defs if d["system"] == i)
                     for i in range(len(self.sys_defs))]
        self._sol = []
        self._rb = []
        for d in self.pop_defs:
            X = d["system"]
            # equal flow in every borehole of system X, whatever its population
            flow_bhe = self.sys_defs[X]["flow_total"] / nb_of_sys[X]
            sol_flow = {"per_borehole": None,
                        "system": self.sys_defs[X]["flow_total"],
                        "shared": params[X]["flow_rate_fluid"]}[flow_convention]
            self._sol.append(make_bhe_solution(
                params[X], d["kind"], float(d.get("L_ref") or self.L_ref),
                flow_bhe, d.get("geom"), solution_flow=sol_flow))
            diameter = (d.get("geom") or {}).get("borehole_diameter",
                                                params[X]["borehole_diameter"])
            self._rb.append(float(diameter) / 2.0)
        dummy = np.zeros(len(self.time_sec))
        # planning tool (the soil and flow batch): a population's solver gets its
        # system's parameters (own soil, borehole, fluid)
        self._factory = lambda sol, params=None: BHEFieldSolver(
            dummy, self.P if params is None else params, None, sol,
            output_celsius=False)
        self.cross_soil = dict(cross_soil or {})
        alpha, ks = self._pair_soils(params, self.cross_soil)
        self.ground = dict(alpha=alpha, ks=ks,
                           rb=self.P["borehole_diameter"] / 2,
                           advection_vector=self.P["advection_vector"])

    def _pair_soils(self, params, cross):
        """(alpha, ks) as (P, P) population-pair matrices: the own soil of the
        system within a system, the cross soil between two systems."""
        S = len(self.sys_defs)
        a_sys = np.empty((S, S))
        k_sys = np.empty((S, S))
        for X in range(S):
            for Y in range(S):
                if X == Y:
                    src = params[X]
                    a, k = src["thermal_diffusivity_soil"], src["thermal_conductivity_soil"]
                else:
                    c = cross.get((min(X, Y), max(X, Y)))
                    if c is None:
                        c = cross.get((max(X, Y), min(X, Y)))
                    if c is not None:
                        a, k = c["thermal_diffusivity_soil"], c["thermal_conductivity_soil"]
                    else:
                        a, k = _mean_soil(params[X], params[Y])
                a_sys[X, Y], k_sys[X, Y] = a, k
        sys_of = [int(d["system"]) for d in self.pop_defs]
        idx = np.ix_(sys_of, sys_of)
        return a_sys[idx], k_sys[idx]

    def build(self, positions, lengths, march=True, want_grad=True):
        pops = []
        for d, (sol, RD1), rb, L in zip(self.pop_defs, self._sol, self._rb,
                                        lengths):
            pops.append(Population(d["members"], float(L), sol, RD1,
                                   system=d["system"], name=d.get("name"),
                                   rb=rb, params=self.params[d["system"]]))
        per_bhe = self.flow_convention == "per_borehole"
        systems = [System(s["load"], cf, per_borehole_fluid=per_bhe)
                   for s, cf in zip(self.sys_defs, self.C_f)]
        m = MultiPopCoupledModel(np.asarray(positions, float), pops, systems,
                                 self.ground, self._factory,
                                 t_max=1.02 * float(self.time_sec[-1]),
                                 **self.knobs)
        m.build(want_grad=want_grad)
        if march:
            m.march()
        return m
