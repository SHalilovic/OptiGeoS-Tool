# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
peak_pulse.py -- monthly peak loads as short pulses on a monthly-step run.

planning tool (Batch 13, 2026-11-22).  A monthly load table may carry one peak
per month and load type (heating / cooling): a power held for ``d`` whole hours
(1..729) with its window ending ``p`` hours after the month start.  The run
itself is NOT changed: it keeps the monthly mean loads.  The temperature at the
end of every peak window is added afterwards, as in EED, separately for the
heating and the cooling scenario:

* the month carries ``q + dP`` inside the window and ``q - b`` outside it, with
  ``b = dP d / (730 - d)`` and the pulse amplitude ``a = dP 730 / (730 - d)``,
  so the monthly energy is kept;
* the outlet at the end ``t_e = M_e + p_e`` of event e of kind kappa (``M_e``
  the start of its month, ``p_e`` the window end after it, ``d_e`` its
  duration) is

      T_e = T_run(t^_e)
            - c * SUM_{e' of kind kappa, M_e' < t_e} [ a_e' (S(t_e - t_e' + d_e') - S(t_e - t_e'))
                                                    - b_e' (S(t_e - M_e') - S(t_e - M_e' - 730)) ]
            - R_f * (dP_e + f_e)

  with ``S(x) = int_0^x g_self`` (the uniform finite-line-source SELF response
  ``BHEFieldSolver._g_self(L)``, which every solver class inherits),
  ``c = psi(L) / (L N)`` and ``R_f = (psi - 1) / (m_dot c_p)_total``;
* ``T_run(t^_e)`` is the run's outlet at the read time ``t^_e``.  On a 730-h
  axis ``t^_e = t_e``: at a node the run's value, between nodes the linear
  interpolation of the outlet, corrected for the self term (exact, through
  ``C(x) = sum_i q_i [S(x - t_i + h) - S(x - t_i)]``) and the fluid term
  ``f_e`` of the step load -- the inter-borehole term is interpolated
  linearly, as the tool's hourly run interpolates its 730-h lumped inter term;
* on a finer axis (joint runs, h < 730) the run has values at its nodes only:
  it is read at a node ``t^_e`` next to the window end (``floor``, or ``ceil``
  when the window would start before its month; ``end_h``), while the pulse
  sums keep the true window ends ``t_e`` (``true_end_h``; batch T3: before, the
  pulses moved with the reading, which pulled a start-of-month window away from
  an end-of-month window of the month before -- February in S5 came out
  0.17 K (6 h) and 0.21 K (24 h) too warm).  On 1-h and 730-h axes ``t^_e =
  t_e``, so nothing changes there.  What stays approximate on h < 730: the
  read time (``|t^_e - t_e| < h``) and a step over a month start that is not a
  node (it mixes two months' loads); both matter only right after the month's
  load change, so an event whose window begins at its month start while the
  month start or the window end is not a node is marked ``approximate``
  (measured against 1-h runs: up to 46 / 14 / 113 / 355 mK on 2 / 3 / 6 / 24-h
  steps; the others within 0.04 / 0.62 / 1.06 / 5.15 mK).

The correction ``k_e(L)`` depends on the length only (S does not depend on the
positions), so an event row of an optimizer is ``sum_j w_j J_j + dk_e/dL e_L``.
``S`` and ``dS/dL`` (``_Dg_self_dL``) are integrated by the trapezoid rule on the
quadrature grid of ``step_kernel.fine_grid`` built over the lags themselves, so
every lag (a whole number of hours) is a grid point and read off exactly.

numpy only; no backend import.  See ``DEVELOPER_NOTES.md``, "Monthly peak loads".
"""
import numpy as np

from optigeos_v2.step_kernel import DEFAULT_N_FINE, DEFAULT_T_LO

__all__ = ["MONTH_H", "PulseResponse", "PeakEvents"]

MONTH_H = 730                 # hours per month of a monthly load table
_HOUR_S = 3600.0
_CHUNK = 64                   # events (or C points) per chunk of the history sums
_CACHE = 4                    # pulses whose corrections a PeakEvents keeps


def _num(x):
    """A plain float of a number or a pint quantity."""
    return float(getattr(x, "magnitude", x))


class PulseResponse:
    """Short-time self response of one BHE system at length L (uniform FLS self kernel).

    ``solver`` is any ``BHEFieldSolver`` (the coupled classes subclass it); only
    ``_g_self``, ``_Dg_self_dL``, ``_psi_func`` and ``_Dpsi_func`` are read.
    Attributes: ``psi``, ``Rf = (psi - 1) / mcp_total``, ``coef = psi / (L n_bhe)``
    and their length derivatives ``dpsi``, ``dRf``, ``dcoef`` (0.0 without grad).
    """

    def __init__(self, solver, L: float, n_bhe: int, mcp_total: float, *, grad: bool = False):
        self.solver = solver
        self.L = float(L)
        self.n_bhe = int(n_bhe)
        self.mcp_total = _num(mcp_total)
        self.grad = bool(grad)
        if not (self.L > 0.0 and self.n_bhe > 0 and self.mcp_total > 0.0):
            raise ValueError(f"PulseResponse: L = {self.L}, n_bhe = {self.n_bhe}, "
                             f"mcp_total = {self.mcp_total} (all must be positive)")
        self.psi = float(solver._psi_func(self.L))
        self.Rf = (self.psi - 1.0) / self.mcp_total
        self.coef = self.psi / (self.L * self.n_bhe)
        if self.grad:
            self.dpsi = float(solver._Dpsi_func(self.L))
            self.dRf = self.dpsi / self.mcp_total
            self.dcoef = (self.dpsi * self.L - self.psi) / (self.L ** 2 * self.n_bhe)
        else:
            self.dpsi = self.dRf = self.dcoef = 0.0

    @classmethod
    def of_solver(cls, solver, L, *, grad=False):
        """The response of a single-system solver (its borehole count and total flow)."""
        return cls(solver, L, int(_num(solver.Nb)), _num(solver.m_dot_total_times_cp),
                   grad=grad)

    @classmethod
    def of_multipop(cls, model, X, *, grad=False):
        """The response of system ``X`` of a ``MultiPopCoupledModel``: its populations'
        common length, the solver of its first population, its borehole count and its
        total capacity rate ``C_f``."""
        pops = [p for p in model.pops if int(p.system) == int(X)]
        if not pops:
            raise ValueError(f"PulseResponse.of_multipop: system {X} has no population")
        lengths = np.array([float(p.L) for p in pops])
        if float(np.max(lengths) - np.min(lengths)) > 1e-9:
            raise ValueError(f"PulseResponse.of_multipop: the populations of system {X} "
                             f"have different lengths ({lengths.min()} .. {lengths.max()} m)")
        system = model.systems[int(X)]
        return cls(pops[0].solver, float(lengths[0]), int(system.N), float(system.C_f),
                   grad=grad)

    def S(self, lags_h) -> np.ndarray:
        """S(lag) = int_0^lag g_self [K m / W] at lags in hours; 0 for lag <= 0."""
        return _integrate(self.solver._g_self(self.L), lags_h)

    def dS(self, lags_h) -> np.ndarray:
        """dS/dL [K / W] at lags in hours; 0 for lag <= 0."""
        return _integrate(self.solver._Dg_self_dL(self.L), lags_h)


def _integrate(g, lags_h):
    """int_0^x g at x = lags_h * 3600 s by the trapezoid rule on the grid of
    ``step_kernel.fine_grid`` over the lags (every lag a grid point)."""
    lags = np.asarray(lags_h, float)
    out = np.zeros(lags.shape)
    pos = lags > 0.0
    if not np.any(pos):
        return out
    ux, inv = np.unique(lags[pos], return_inverse=True)
    x = ux * _HOUR_S
    lo = min(float(DEFAULT_T_LO), 0.5 * float(x[0]))
    fine = np.unique(np.concatenate((
        [0.0], np.logspace(np.log10(lo), np.log10(x[-1]), DEFAULT_N_FINE), x)))
    fine = fine[:np.searchsorted(fine, x[-1], side="right")]
    y = np.zeros(fine.size)
    y[1:] = np.asarray(g(fine[1:]), float)       # g(0) = 0
    cum = np.zeros(fine.size)
    cum[1:] = np.cumsum(0.5 * (y[1:] + y[:-1]) * np.diff(fine))
    out[pos] = cum[np.searchsorted(fine, x)][inv.ravel()]
    return out


class PeakEvents:
    """Peak windows of one BHE system on a run axis; event ids in E-space are n + k.

    Built with :meth:`build`.  Public arrays, one entry per event k (sorted by read
    node, heating first on ties): ``kind`` (+1 heating, -1 cooling), ``month`` (index into
    the month arrays given to ``build``), ``calendar_month`` (1..12), ``year`` (1.. of the
    system), ``hours``, ``end_h`` (the node at which the run is read [h]: the window end,
    snapped to a node on an axis finer than 730 h), ``true_end_h`` (the window end as
    entered [h], where the pulse sums are taken; batch T3), ``month_start_h`` (the start
    of the event's month on the axis [h]), ``shift_h = true_end_h - end_h`` (how much
    earlier than the window end the run is read [h]; negative: later), ``approximate``
    (bool: the window begins at its month start and that or the window end is not a
    node of an axis finer than 730 h), ``dp_w`` (change against the monthly mean [W]),
    ``load_w`` (ground load in the window [W]), ``t_years = true_end_h / 8760``.  ``n``
    is the number of run nodes, ``K`` of events.
    """

    def __init__(self, **fields):
        self.__dict__.update(fields)
        self._cache = {}

    # -- construction ----------------------------------------------------------
    @classmethod
    def build(cls, *, step_h: int, n_steps: int, step_load_w, offset_h: int, month_load_w,
              heat_dp, heat_hours, heat_end_h, cool_dp, cool_hours,
              cool_end_h) -> "PeakEvents | None":
        """The events of one system, or None when no month has a peak (dp == 0).

        ``step_load_w`` (n_steps,) is the run's step load [W]; the month arrays hold one
        entry per month from the system's first operating month (month m starts at
        ``offset_h + 730 m`` on the axis): ``month_load_w`` the monthly mean ground load,
        ``*_dp`` the change in the window (dp == 0: no event), ``*_hours`` the duration,
        ``*_end_h`` the window end after the month start [h].
        """
        h = int(step_h)
        if h != step_h or not 1 <= h <= MONTH_H:
            raise ValueError(f"PeakEvents: step of {step_h} h (expected 1 .. {MONTH_H} h)")
        n = int(n_steps)
        if n != n_steps or n < 1:
            raise ValueError(f"PeakEvents: {n_steps} steps")
        q = np.asarray(step_load_w, float).ravel()
        if q.size != n:
            raise ValueError(f"PeakEvents: {q.size} step loads for {n} steps")
        offset = int(offset_h)
        if offset != offset_h:
            raise ValueError(f"PeakEvents: offset of {offset_h} h is not a whole hour")
        mean = np.asarray(month_load_w, float).ravel()
        arrays = [np.asarray(a, float).ravel()
                  for a in (heat_dp, heat_hours, heat_end_h, cool_dp, cool_hours, cool_end_h)]
        if any(a.size != mean.size for a in arrays):
            raise ValueError("PeakEvents: the month arrays have unequal lengths "
                             f"({[mean.size] + [a.size for a in arrays]})")
        axis_end = n * h
        parts = []
        for kind, (dp, hours, end) in ((1, arrays[:3]), (-1, arrays[3:])):
            m = np.flatnonzero(dp != 0.0)
            if m.size == 0:
                continue
            if not np.all(np.isfinite(dp[m])):
                raise ValueError("PeakEvents: a peak change is not finite")
            d, p = hours[m], end[m]
            if np.any(d != np.round(d)) or np.any(d < 1) or np.any(d > MONTH_H - 1):
                raise ValueError("PeakEvents: a peak duration is not a whole number of hours "
                                 f"from 1 to {MONTH_H - 1}")
            if np.any(p != np.round(p)) or np.any(p < d) or np.any(p > MONTH_H):
                raise ValueError("PeakEvents: a window end lies outside [duration, 730] h")
            start = offset + MONTH_H * m
            if np.any(start < 0) or np.any(start + MONTH_H > axis_end):
                raise ValueError(f"PeakEvents: a month with a peak lies outside the run axis "
                                 f"(0 .. {axis_end} h)")
            parts.append((np.full(m.size, kind), m, d.astype(np.int64), p.astype(np.int64),
                          start.astype(np.int64), dp[m]))
        if not parts:
            return None
        kind, month, d, p, start, dp = (np.concatenate(c) for c in zip(*parts))
        t_pos = start + p                                     # the window end as entered
        if h < MONTH_H:                                       # snap to a node
            down = (t_pos // h) * h
            up = -(-t_pos // h) * h
            t_end = np.where(down - d >= start, down, up)
        else:
            t_end = t_pos.copy()
        order = np.lexsort((np.where(kind > 0, 0, 1), t_end))
        kind, month, d, start, dp = kind[order], month[order], d[order], start[order], dp[order]
        t_pos, t_end = t_pos[order], t_end[order]
        # batch T3: the pulses at the true window ends t_pos; the run is read at the
        # node t_end.  Approximate: a window that begins at its month start on an axis
        # finer than a month whose month start or window end is not a node.
        approx = np.zeros(kind.size, bool)
        if h < MONTH_H:
            approx = ((t_pos - d) == start) & ((start % h != 0) | (t_pos % h != 0))

        # the run's nodes around each window end: t_j = (j + 1) h
        j = (t_end + h - 1) // h - 1
        w = (t_end - j * h) / h
        off = w < 1.0                                         # between two nodes
        jm = np.where(off & (j >= 1), j - 1, j)
        w_eff = np.where(off & (j >= 1), w, 1.0)
        fluid = np.zeros(kind.size)                           # (1 - w)(q_j - q_{j-1})
        mid = off & (j >= 1)
        fluid[mid] = (1.0 - w[mid]) * (q[j[mid]] - q[j[mid] - 1])

        ev = cls(n=n, K=int(kind.size), step_h=h,
                 kind=kind.astype(np.int64), month=month.astype(np.int64),
                 calendar_month=(month % 12 + 1).astype(np.int64),
                 year=(month // 12 + 1).astype(np.int64),
                 hours=d.astype(np.int64), end_h=t_end.astype(np.int64),
                 true_end_h=t_pos.astype(np.int64), month_start_h=start.astype(np.int64),
                 approximate=approx,
                 shift_h=(t_pos - t_end).astype(float), dp_w=dp.astype(float),
                 load_w=mean[month] + dp, t_years=t_pos / 8760.0,
                 _q=q, _start=start, _a=dp * MONTH_H / (MONTH_H - d),
                 _b=dp * d / (MONTH_H - d), _j=j.astype(np.int64), _jm=jm.astype(np.int64),
                 _w=w_eff.astype(float), _fluid=fluid)
        ev._setup_c_points(off, j)
        ev._collect_lags()
        return ev

    def _setup_c_points(self, off, j):
        """The times at which the self convolution C is needed (events between nodes:
        730-h axes only, where ``end_h == true_end_h``)."""
        h = self.step_h
        self._off = np.flatnonzero(off)
        if self._off.size == 0:
            self._cpts = np.zeros(0, np.int64)
            self._c_idx = np.zeros((0, 3), np.int64)
            self._c_w = np.zeros((0, 2))
            return
        jo = j[self._off]
        t = self.end_h[self._off]
        lower = np.where(jo >= 1, jo * h, h)                 # t_{j-1}, or t_0 when j = 0
        upper = (jo + 1) * h                                 # t_j
        self._cpts, inv = np.unique(np.concatenate((t, lower, upper)), return_inverse=True)
        k = self._off.size
        inv = inv.ravel()
        self._c_idx = np.stack((inv[:k], inv[k:2 * k], inv[2 * k:]), axis=1)
        wa = np.where(jo >= 1, 1.0 - self._w[self._off], 0.0)
        wb = np.where(jo >= 1, self._w[self._off], 1.0)
        self._c_w = np.stack((wa, wb), axis=1)

    def _history_chunks(self):
        """(rows, earlier) per chunk: up to 64 events of one kind and the events of that
        kind whose month starts before the latest (true) window end of the chunk (an
        event whose month starts after a window end adds nothing there: all its lags
        are <= 0, because a window never starts before its month)."""
        for kind in (1, -1):
            idx = np.flatnonzero(self.kind == kind)
            starts = self._start[idx]
            for c in range(0, idx.size, _CHUNK):
                rows = idx[c:c + _CHUNK]
                yield rows, idx[starts < self.true_end_h[rows].max()]

    def _history_lags(self, rows, earlier):
        """The four lag matrices (rows x earlier) of the window and base terms [h], at
        the true window ends (batch T3; the read node does not move the pulses)."""
        t = self.true_end_h[rows][:, None]
        l_hi = t - self.true_end_h[earlier][None, :] + self.hours[earlier][None, :]
        l_lo = t - self.true_end_h[earlier][None, :]
        m_hi = t - self._start[earlier][None, :]
        return l_hi, l_lo, m_hi, m_hi - MONTH_H

    def _c_lags(self, points):
        return points[:, None] - self.step_h * np.arange(self.n + 1)[None, :]

    def _collect_lags(self):
        """The unique positive lags of every sum (design-independent)."""
        found = []
        for rows, earlier in self._history_chunks():
            for lag in self._history_lags(rows, earlier):
                found.append(np.unique(lag[lag > 0]))
        for c in range(0, self._cpts.size, _CHUNK):
            lag = self._c_lags(self._cpts[c:c + _CHUNK])
            found.append(np.unique(lag[lag > 0]))
        self._lags = np.unique(np.concatenate(found)).astype(np.int64)

    # -- the correction --------------------------------------------------------
    def _sums(self, values):
        """(H, D) of every event for S (or dS) given at the unique lags."""
        table = np.zeros(int(self._lags[-1]) + 1)
        table[self._lags] = values

        def at(lag):
            return table[np.maximum(lag, 0)]

        H = np.zeros(self.K)
        for rows, earlier in self._history_chunks():
            l_hi, l_lo, m_hi, m_lo = self._history_lags(rows, earlier)
            H[rows] = ((at(l_hi) - at(l_lo)) @ self._a[earlier]
                       - (at(m_hi) - at(m_lo)) @ self._b[earlier])
        D = np.zeros(self.K)
        if self._off.size:
            C = np.zeros(self._cpts.size)
            for c in range(0, self._cpts.size, _CHUNK):
                s = at(self._c_lags(self._cpts[c:c + _CHUNK]))
                C[c:c + _CHUNK] = (s[:, :-1] - s[:, 1:]) @ self._q
            ci, cw = self._c_idx, self._c_w
            D[self._off] = C[ci[:, 0]] - cw[:, 0] * C[ci[:, 1]] - cw[:, 1] * C[ci[:, 2]]
        return H, D

    def _entry(self, pulse):
        entry = self._cache.get(id(pulse))
        if entry is None or entry["pulse"] is not pulse:
            entry = {"pulse": pulse}
            while len(self._cache) >= _CACHE:
                del self._cache[next(iter(self._cache))]
            self._cache[id(pulse)] = entry
        return entry

    def correction(self, pulse) -> np.ndarray:
        """k_e(L) [K] of every event (cached per pulse)."""
        entry = self._entry(pulse)
        if "k" not in entry:
            H, D = self._sums(pulse.S(self._lags))
            entry["HD"] = H + D
            entry["k"] = -pulse.coef * (H + D) - pulse.Rf * (self.dp_w + self._fluid)
        return entry["k"]

    def d_correction(self, pulse) -> np.ndarray:
        """dk_e/dL [K/m] of every event (the pulse needs grad=True)."""
        if not pulse.grad:
            raise ValueError("PeakEvents.d_correction needs a PulseResponse with grad=True")
        entry = self._entry(pulse)
        if "dk" not in entry:
            self.correction(pulse)
            dH, dD = self._sums(pulse.dS(self._lags))
            entry["dk"] = (-pulse.dcoef * entry["HD"] - pulse.coef * (dH + dD)
                           - pulse.dRf * (self.dp_w + self._fluid))
        return entry["dk"]

    # -- values and rows -------------------------------------------------------
    def base_rows(self, ids=None) -> np.ndarray:
        """The node indices the events in ``ids`` (E ids; None: all events) are read from."""
        if ids is None:
            k = np.arange(self.K)
        else:
            k = np.array([int(i) - self.n for i in np.atleast_1d(ids) if int(i) >= self.n],
                         np.int64)
            if k.size and k.max() >= self.K:
                raise IndexError(f"PeakEvents: event id {int(k.max()) + self.n} of "
                                 f"{self.n + self.K}")
        if k.size == 0:
            return np.zeros(0, np.int64)
        between = k[self._w[k] < 1.0]
        return np.unique(np.concatenate((self._j[k], self._jm[between])))

    def values(self, T, pulse) -> np.ndarray:
        """The outlet [K] at every event; ``T`` the node outlet [K] (length n)."""
        T = np.asarray(getattr(T, "magnitude", T), float).ravel()
        if T.size != self.n:
            raise ValueError(f"PeakEvents.values: {T.size} node values for {self.n} nodes")
        base = T[self._j].copy()
        mid = self._w < 1.0
        base[mid] = (1.0 - self._w[mid]) * T[self._jm[mid]] + self._w[mid] * T[self._j[mid]]
        return base + self.correction(pulse)

    def extend(self, T, pulse) -> np.ndarray:
        """E = [T, values] (n + K,)."""
        T = np.asarray(getattr(T, "magnitude", T), float).ravel()
        return np.concatenate((T, self.values(T, pulse)))

    def rows(self, ids, node_rows, v_nodes, J_nodes, pulse, l_col) -> tuple:
        """Values and Jacobian rows for the E ids ``ids`` (node ids pass through).

        ``node_rows``: the node index of each row of ``v_nodes`` / ``J_nodes`` (it must
        hold every node of ``ids`` and ``base_rows(ids)``); ``l_col``: the design column
        of the length (None: no length column, e.g. a passive system).
        """
        ids = [int(i) for i in np.atleast_1d(ids)]
        v_nodes = np.asarray(v_nodes, float).ravel()
        J_nodes = np.asarray(J_nodes, float)
        if J_nodes.ndim != 2 or J_nodes.shape[0] != v_nodes.size:
            raise ValueError(f"PeakEvents.rows: {v_nodes.size} values, Jacobian "
                             f"{J_nodes.shape}")
        where = {int(r): i for i, r in enumerate(np.atleast_1d(node_rows))}

        def row(node):
            try:
                return where[node]
            except KeyError:
                raise ValueError(f"PeakEvents.rows: node {node} is not among the node "
                                 "rows") from None

        vals = np.empty(len(ids))
        jac = np.empty((len(ids), J_nodes.shape[1]))
        k = dk = None
        if any(i >= self.n for i in ids):
            k = self.correction(pulse)
            if l_col is not None:
                dk = self.d_correction(pulse)
        for r, i in enumerate(ids):
            if i < 0:
                i += self.n
            if i < self.n:
                vals[r] = v_nodes[row(i)]
                jac[r] = J_nodes[row(i)]
                continue
            e = i - self.n
            if e >= self.K:
                raise IndexError(f"PeakEvents: event id {i} of {self.n + self.K}")
            a, w = row(int(self._j[e])), float(self._w[e])
            if w < 1.0:
                b = row(int(self._jm[e]))
                vals[r] = (1.0 - w) * v_nodes[b] + w * v_nodes[a] + k[e]
                jac[r] = (1.0 - w) * J_nodes[b] + w * J_nodes[a]
            else:
                vals[r] = v_nodes[a] + k[e]
                jac[r] = J_nodes[a]
            if dk is not None:
                jac[r, l_col] += dk[e]
        return vals, jac

    def inlet(self, values, mcp_total) -> np.ndarray:
        """Inlet at the peaks: the outlet minus the window load over the total capacity
        rate (as ``calculate_inlet_fluid``: total load over total flow)."""
        return np.asarray(values, float) - self.load_w / _num(mcp_total)

    def describe(self, k: int) -> dict:
        """kind, calendar month, operating year, duration, read shift and the approximate
        flag of event k."""
        k = int(k)
        return {"kind": "heating" if self.kind[k] > 0 else "cooling",
                "month": int(self.calendar_month[k]), "year": int(self.year[k]),
                "hours": int(self.hours[k]), "shift_h": float(self.shift_h[k]),
                "approximate": bool(self.approximate[k])}
