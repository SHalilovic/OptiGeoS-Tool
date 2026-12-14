# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compact, JSON-ready records of finished results (the results a scenario keeps).

A record holds what the results windows, the project map and the report read
from a :class:`SimulationResult` (also a joint run's ``PlantSimulationResult``),
an :class:`OptimizationResult` and a :class:`SoilField`: plain JSON numbers and
text (:func:`run_store.plain`), and NumPy arrays packed as base64 text of
zlib-compressed little-endian bytes (:func:`pack`).  numpy and json only.

Fluid series.  A series of more than :data:`WHOLE_SERIES_MAX` samples is reduced
to a min/max envelope of the outlet (:func:`envelope_indices`): the samples kept
are real samples (time, inlet and outlet of the same step), about 4,400 per
series whatever the number of years.  Time is kept in float64, inlet and outlet
in float32; the exact float64 minimum and maximum outlet are put back on
decoding, so ``min_/max_mean_fluid_temperature`` come back bit-identical.

Soil maps keep their axes in float64 and ``temp_grid - t_soil_base`` in float32
(error below 1e-6 K for differences below 32 K; NaN, outside the map's region,
stays NaN).

Triangulated soil maps (batch P2, item 4: rings around the boreholes and a grid
between them, ``SoilField.triangles``) keep their points under "xy" ((2, N) float32,
batch P3) and the region the triangles are masked to under "region" (base64 of
zlib-compressed WKB), the change in "dt" as above; "xy" and every "dt" since batch P3
are packed lossless with ``delta`` (:func:`pack`; a record without "codec" unpacks as
before).  No triangles: reading
the record triangulates the points again (``simulation_service.map_triangles``, which
also made the map's triangles from the float32 points, so they are the same).  A record
of batch P2 keeps float64 points and its triangles under "triangles" (int32, row i as
``[a_i - a_(i-1), b_i - a_i, c_i - a_i]``) and decodes with them; such a map is written
that way again.  A meshgrid map has neither and is stored as before, so a record
written before batch P2 decodes as it did, with ``triangles`` None (the format stays 1;
an older version of the app cannot read a triangulated map).

Peak loads (batch 13).  A simulation with peak events (``SimulationResult.peaks``)
gets the key "peaks" (:func:`encode_peaks`: every array packed whole, floats in
float64 and integers in int32, so the events and the KPIs come back exactly);
without peaks the key is left out, and a record without it decodes with
``peaks`` None (records written before batch 13 too; the format stays 1).

Variable flow (the soil and flow batch).  A series with a flow
(``SimulationResult.flow_rate``, 0 where the pump is off) keeps it at the kept samples
under "flow" (float32; 0 stays 0).  Its "outlet_min" / "outlet_max" are then the
extremes of the samples the pump runs, and those samples (and the inlet's extremes
with the pump running) are kept; decoding clips only the samples with flow > 0, so the
pump-off temperatures keep their values.  Without a flow the key is left out and the
record is as before; a record without it decodes with ``flow_rate`` None.

Where the fluid limits apply (batch P1, OW-01).  A series of a result whose limits do
not apply to the outlet (``SimulationResult.fluid_reference`` "inlet" or "mean") gets
"reference" and "checked_min" / "checked_max": ``[position in the kept samples, exact
checked value, exact outlet, exact inlet]`` of the extremes of the checked temperature
(the inlet, or the mean of inlet and outlet; with a flow only the samples the pump runs),
and those samples are always kept.  Decoding puts the exact outlet and inlet back there
and keeps every other sample of the checked temperature within its exact extremes, so
``min/max_checked_series`` come back bit-identical.  For the outlet the keys are left
out and the record is as before; a series without "reference" decodes as the outlet
(:func:`series_reference`).

:data:`FORMAT` is the version of this layout; :func:`check_format` refuses others.
"""
from __future__ import annotations

import base64
import copy
import zlib
from typing import Optional, Sequence

import numpy as np

from ..models import fluid_reference
from ..models.multi import PlantSimulationResult
from ..models.results import OptimizationResult, PeakResult, SimulationResult, SoilField
from .run_store import plain

FORMAT = 1
ENVELOPE_BUCKETS = 1500        # buckets over the whole series (min and max outlet of each)
LAST_YEAR_BUCKETS = 730        # buckets over the last year with values (12 h at 1 h steps)
WHOLE_SERIES_MAX = 4000        # a series up to this length is kept whole (daily, monthly steps)

_DTYPES = {"f8": "<f8", "f4": "<f4", "i4": "<i4"}


# ---------------------------------------------------------------------------
# arrays
# ---------------------------------------------------------------------------
def pack(values, dtype: str = "f8", delta: bool = False) -> dict:
    """``values`` as ``{"dtype", "shape", "data"}``: base64 of zlib-compressed bytes.

    ``delta`` (batch P3, "f4" only, the soil maps): the 32-bit patterns of the values (C
    order) as differences from the one before (modulo 2^32), split into their four byte
    planes, zlib level 9; ``"codec": "delta"`` in the dict.  Lossless (every bit comes
    back, NaN too) and about half the size of plain float32 for a map."""
    arr = np.ascontiguousarray(np.asarray(values, dtype=_DTYPES[dtype]))
    if delta and dtype == "f4":
        bits = arr.ravel().view("<u4")
        steps = np.diff(bits, prepend=np.uint32(0)).astype("<u4")    # wraps modulo 2^32
        planes = np.ascontiguousarray(steps.view(np.uint8).reshape(-1, 4).T)
        data = base64.b64encode(zlib.compress(planes.tobytes(), 9)).decode("ascii")
        return {"dtype": dtype, "codec": "delta", "shape": [int(n) for n in arr.shape],
                "data": data}
    data = base64.b64encode(zlib.compress(arr.tobytes(), 6)).decode("ascii")
    return {"dtype": dtype, "shape": [int(n) for n in arr.shape], "data": data}


def unpack(packed: dict) -> np.ndarray:
    """The array of :func:`pack` (float64, or int64 for "i4"), a writable copy."""
    dtype = _DTYPES[packed["dtype"]]
    raw = zlib.decompress(base64.b64decode(packed["data"]))
    shape = [int(n) for n in packed["shape"]]
    if packed.get("codec") == "delta":
        planes = np.frombuffer(raw, dtype=np.uint8).reshape(4, -1)
        steps = np.ascontiguousarray(planes.T).view("<u4").ravel()
        bits = np.cumsum(steps, dtype=np.uint32)                     # wraps modulo 2^32
        return bits.view("<f4").reshape(shape).astype(np.float64)
    arr = np.frombuffer(raw, dtype=dtype).reshape(shape)
    return arr.astype(np.int64 if packed["dtype"] == "i4" else np.float64)


def check_format(record: dict) -> None:
    """Raise ValueError unless ``record`` has the layout :data:`FORMAT`."""
    found = (record or {}).get("format")
    if found != FORMAT:
        raise ValueError(f"unknown result record format: {found!r} (expected {FORMAT})")


# ---------------------------------------------------------------------------
# fluid series
# ---------------------------------------------------------------------------
def _extremes(y: np.ndarray, lo: int, hi: int, buckets: int) -> list:
    """Indices of the minimum and maximum of ``y`` in each of ``buckets`` slices of
    ``[lo, hi)``; a slice without a finite value keeps its first index (a gap)."""
    if hi <= lo:
        return []
    edges = np.unique(np.linspace(lo, hi, int(buckets) + 1).astype(np.int64))
    out = []
    for a, b in zip(edges[:-1], edges[1:]):
        seg = y[a:b]
        finite = np.isfinite(seg)
        if finite.all():
            out += [int(a + np.argmin(seg)), int(a + np.argmax(seg))]
        elif finite.any():
            out += [int(a + np.nanargmin(seg)), int(a + np.nanargmax(seg))]
        else:
            out.append(int(a))
    return out


def envelope_indices(
    t,
    outlet,
    *,
    buckets: int = ENVELOPE_BUCKETS,
    last_year_buckets: int = LAST_YEAR_BUCKETS,
    whole_max: int = WHOLE_SERIES_MAX,
) -> np.ndarray:
    """Sorted indices of the samples a record keeps of a series (``t`` ascending).

    Up to ``whole_max`` samples: all.  Otherwise the min and max outlet of each
    of ``buckets`` slices of the whole series and of ``last_year_buckets`` slices
    of the last year with values, the first and last sample, the first and last
    finite outlet and the overall minimum and maximum.
    """
    t = np.asarray(t, dtype=float).ravel()
    y = np.asarray(outlet, dtype=float).ravel()
    n = y.size
    if n <= whole_max:
        return np.arange(n, dtype=np.int64)
    keep = [0, n - 1]
    finite = np.flatnonzero(np.isfinite(y))
    keep += _extremes(y, 0, n, buckets)
    if finite.size:
        first, last = int(finite[0]), int(finite[-1])
        values = y[finite]
        keep += [first, last, int(finite[np.argmin(values)]), int(finite[np.argmax(values)])]
        if t.size == n:
            lo = int(np.searchsorted(t, t[last] - 1.0, side="left"))
            keep += _extremes(y, lo, last + 1, last_year_buckets)
    return np.unique(np.asarray(keep, dtype=np.int64))


def _extreme_indices(values: np.ndarray, mask: np.ndarray) -> Optional[tuple]:
    """``(index of the minimum, index of the maximum)`` of the finite ``values`` where
    ``mask``; None without one."""
    sel = np.flatnonzero(np.isfinite(values) & mask)
    if not sel.size:
        return None
    v = values[sel]
    return int(sel[np.argmin(v)]), int(sel[np.argmax(v)])


def encode_series(t, inlet, outlet, flow=None, reference=None) -> dict:
    """``{"n", "t", "inlet", "outlet", "outlet_min", "outlet_max"}`` of a fluid series,
    with ``flow`` (the total mass flow per step, 0 = pump off) also "flow".

    "outlet_min" / "outlet_max" are ``[position in the kept samples, exact value]``
    of the overall minimum / maximum outlet (NaN ignored; with a flow only the samples
    the pump runs count; absent without a finite one).  With a flow those samples and
    the inlet's extremes with the pump running are always kept.

    ``reference`` (batch P1): where the fluid limits apply; "inlet" / "mean" add
    "reference" and "checked_min" / "checked_max" (``[position, exact checked value,
    exact outlet, exact inlet]`` of the extremes of the checked temperature, those samples
    always kept); None / "outlet": as before.
    """
    t = np.asarray(t, dtype=float).ravel()
    inlet = np.asarray(inlet, dtype=float).ravel()
    outlet = np.asarray(outlet, dtype=float).ravel()
    if flow is not None:
        flow = np.asarray(flow, dtype=float).ravel()
        if flow.size != outlet.size:   # not the series' flow: left out
            flow = None
    on = np.ones(outlet.size, dtype=bool) if flow is None else flow > 0.0
    ext = _extreme_indices(outlet, on)
    # where the fluid limits apply (batch P1): the extremes of the checked temperature
    ref = fluid_reference.normalise(reference)
    checked, checked_ext = None, None
    if not fluid_reference.is_default(ref) and inlet.size == outlet.size:
        checked = np.asarray(fluid_reference.checked(outlet, inlet, ref), dtype=float)
        checked_ext = _extreme_indices(checked, on)
    if t.size == inlet.size == outlet.size:
        idx = envelope_indices(t, outlet)
        extra = []
        if flow is not None:
            extra = list(ext or ()) + list(_extreme_indices(inlet, on) or ())
        if checked_ext is not None:
            extra += list(checked_ext)
        if extra:
            idx = np.unique(np.concatenate([idx, np.asarray(extra, dtype=np.int64)]))
        kept_t, kept_in, kept_out = t[idx], inlet[idx], outlet[idx]
    else:  # not one series: each kept whole
        idx = np.arange(outlet.size, dtype=np.int64)
        kept_t, kept_in, kept_out = t, inlet, outlet
    out = {
        "n": int(outlet.size),
        "t": pack(kept_t, "f8"),
        "inlet": pack(kept_in, "f4"),
        "outlet": pack(kept_out, "f4"),
    }
    if flow is not None:
        out["flow"] = pack(flow[idx], "f4")
    if ext is not None:
        lo, hi = ext
        out["outlet_min"] = [int(np.searchsorted(idx, lo)), float(outlet[lo])]
        out["outlet_max"] = [int(np.searchsorted(idx, hi)), float(outlet[hi])]
    if not fluid_reference.is_default(ref):
        out["reference"] = ref
        if checked_ext is not None:
            for key, k in zip(("checked_min", "checked_max"), checked_ext):
                out[key] = [int(np.searchsorted(idx, k)), float(checked[k]), float(outlet[k]),
                            float(inlet[k])]
    return out


def series_reference(enc: Optional[dict]) -> str:
    """Where the fluid limits of a series of :func:`encode_series` apply ("outlet",
    "inlet", "mean"); a series without "reference" (the outlet, or a record written before
    batch P1): "outlet"."""
    return fluid_reference.normalise((enc or {}).get("reference"))


def _keep_checked(outlet, inlet, mask, ref: str, lo: float, hi: float) -> None:
    """Move the inlet of the samples in ``mask`` whose checked temperature lies outside
    ``[lo, hi]`` (float32 rounding) back inside, in place: the inlet clipped for "inlet",
    for "mean" the inlet with the mean at the bound (then stepped by one ulp until it is
    inside)."""
    if ref == "inlet":
        inlet[mask] = np.clip(inlet[mask], lo, hi)
        return
    for _ in range(64):
        c = np.asarray(fluid_reference.checked(outlet, inlet, ref), dtype=float)
        low = mask & (c < lo)
        high = mask & (c > hi)
        if not (low.any() or high.any()):
            return
        if low.any():
            target = 2.0 * lo - outlet[low]
            inlet[low] = np.where(inlet[low] < target, target,
                                  np.nextafter(inlet[low], np.inf))
        if high.any():
            target = 2.0 * hi - outlet[high]
            inlet[high] = np.where(inlet[high] > target, target,
                                   np.nextafter(inlet[high], -np.inf))


def decode_series_flow(enc: dict) -> Optional[np.ndarray]:
    """The flow of the kept samples of :func:`encode_series` (float64, 0 = pump off); None
    when the series has none (a constant flow, or a record written before the soil and
    flow batch)."""
    packed = (enc or {}).get("flow")
    return None if packed is None else unpack(packed)


def decode_series(enc: dict):
    """``(t, inlet, outlet)`` float64 arrays of :func:`encode_series`, exact extremes put back
    (with a flow only the samples with flow > 0 are clipped to them).  With "reference"
    (batch P1) also the exact outlet and inlet at the extremes of the checked temperature,
    and every other sample's checked temperature kept within them."""
    t = unpack(enc["t"])
    inlet = unpack(enc["inlet"])
    outlet = unpack(enc["outlet"])
    lo, hi = enc.get("outlet_min"), enc.get("outlet_max")
    if lo and hi:
        vmin, vmax = float(lo[1]), float(hi[1])
        # float32 rounding never takes another sample past the exact extremes
        flow = decode_series_flow(enc)
        if flow is None or flow.size != outlet.size:
            outlet = np.clip(outlet, vmin, vmax)
        else:
            on = flow > 0.0
            outlet[on] = np.clip(outlet[on], vmin, vmax)
        outlet[int(lo[0])] = vmin
        outlet[int(hi[0])] = vmax
    ref = series_reference(enc)
    c_lo, c_hi = enc.get("checked_min"), enc.get("checked_max")
    if not fluid_reference.is_default(ref) and c_lo and c_hi and inlet.size == outlet.size:
        flow = decode_series_flow(enc)
        mask = np.isfinite(outlet) & np.isfinite(inlet)
        if flow is not None and flow.size == outlet.size:
            mask &= flow > 0.0
        for entry in (c_lo, c_hi):
            k = int(entry[0])
            outlet[k], inlet[k] = float(entry[2]), float(entry[3])
            mask[k] = False
        _keep_checked(outlet, inlet, mask, ref, float(c_lo[1]), float(c_hi[1]))
    return t, inlet, outlet


# ---------------------------------------------------------------------------
# peak events
# ---------------------------------------------------------------------------
_PEAK_FLOATS = ("time_years", "load_w", "outlet", "inlet", "shift_h")
_PEAK_INTS = ("kind", "month", "year", "hours")


def encode_peaks(peaks: PeakResult) -> dict:
    """The arrays of a :class:`PeakResult`, each packed whole (:func:`pack`): floats as
    "f8", integers (kind, month, year, hours) as "i4"."""
    out = {name: pack(getattr(peaks, name), "f8") for name in _PEAK_FLOATS}
    out.update({name: pack(getattr(peaks, name), "i4") for name in _PEAK_INTS})
    return out


def decode_peaks(enc: Optional[dict]) -> Optional[PeakResult]:
    """The :class:`PeakResult` of :func:`encode_peaks` (None for None)."""
    if not enc:
        return None
    return PeakResult(**{name: unpack(enc[name]) for name in _PEAK_FLOATS + _PEAK_INTS})


# ---------------------------------------------------------------------------
# soil map
# ---------------------------------------------------------------------------
def _triangle_steps(triangles) -> np.ndarray:
    """``triangles`` (M, 3) as rows ``[a_i - a_(i-1), b_i - a_i, c_i - a_i]`` (a_(-1) = 0)."""
    tri = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    first = tri[:, 0]
    return np.column_stack([np.diff(first, prepend=0), tri[:, 1] - first, tri[:, 2] - first])


def _triangles_of(steps) -> np.ndarray:
    """The triangles (M, 3) of :func:`_triangle_steps`."""
    steps = np.asarray(steps, dtype=np.int64).reshape(-1, 3)
    first = np.cumsum(steps[:, 0])
    return np.column_stack([first, steps[:, 1] + first, steps[:, 2] + first])


def _pack_region(region) -> Optional[str]:
    """A shapely region as base64 of its zlib-compressed WKB (None: none)."""
    if region is None:
        return None
    import shapely  # pylint: disable=import-outside-toplevel

    return base64.b64encode(zlib.compress(shapely.to_wkb(region), 9)).decode("ascii")


def _unpack_region(text):
    """The shapely region of :func:`_pack_region` (None: none)."""
    if not text:
        return None
    import shapely  # pylint: disable=import-outside-toplevel

    return shapely.from_wkb(zlib.decompress(base64.b64decode(text)))


def encode_soil_field(sf: SoilField) -> dict:
    """A soil map: regular axes in float64 (else the meshes in float32), the change of
    temperature against ``t_soil_base`` in float32 (NaN where the map is not evaluated).
    A triangulated map (batch P3): its points in float32 and its region, no triangles
    (see the module's text)."""
    xv = np.asarray(sf.xv, dtype=float)
    yv = np.asarray(sf.yv, dtype=float)
    grid = np.asarray(sf.temp_grid, dtype=float)
    base = float(sf.t_soil_base)
    out = {
        "positions": plain(np.asarray(sf.positions, dtype=float).reshape(-1, 2)),
        "t_soil_base": plain(sf.t_soil_base),
        "eval_time_index": plain(sf.eval_time_index),
        "depth_model": plain(dict(sf.depth_model or {})),
        "dt": pack(grid - base, "f4", delta=True),
    }
    triangles = getattr(sf, "triangles", None)
    region = _pack_region(getattr(sf, "region", None))
    if triangles is not None and region is None:
        # a map read from a record of batch P2 (no region): its points and triangles as then
        out["points"] = pack(np.column_stack([xv.ravel(), yv.ravel()]), "f8")
        out["triangles"] = pack(_triangle_steps(triangles), "i4")
        return out
    if triangles is not None:
        # batch P3: the points in float32 ((2, N): all x, then all y) and the region;
        # triangulated again when read
        out["xy"] = pack(np.vstack([xv.ravel(), yv.ravel()]), "f4", delta=True)
        out["region"] = region
        return out
    regular = (
        xv.ndim == 2
        and xv.shape == yv.shape == grid.shape
        and xv.size > 0
        and np.array_equal(xv, np.broadcast_to(xv[:1, :], xv.shape))
        and np.array_equal(yv, np.broadcast_to(yv[:, :1], yv.shape))
    )
    if regular:
        out["x"] = pack(xv[0, :], "f8")
        out["y"] = pack(yv[:, 0], "f8")
    else:
        out["xv"] = pack(xv, "f4")
        out["yv"] = pack(yv, "f4")
    return out


def decode_soil_field(enc: dict) -> SoilField:
    """The :class:`SoilField` of :func:`encode_soil_field` (``triangles`` None for a
    meshgrid map, also every record written before batch P2).  A map of points is
    triangulated again (``simulation_service.map_triangles``: the triangles of the map
    when it was made); a record of batch P2 brings its own triangles."""
    triangles = region = None
    if "triangles" in enc:
        points = unpack(enc["points"]).reshape(-1, 2)
        xv, yv = points[:, 0].copy(), points[:, 1].copy()
        triangles = _triangles_of(unpack(enc["triangles"]))
    elif "xy" in enc:
        from ..services.simulation_service import map_triangles  # pylint: disable=import-outside-toplevel

        xy = unpack(enc["xy"]).reshape(2, -1)
        xv, yv = xy[0].copy(), xy[1].copy()
        region = _unpack_region(enc.get("region"))
        triangles = map_triangles(np.column_stack([xv, yv]), region)
    elif "x" in enc:
        xv, yv = np.meshgrid(unpack(enc["x"]), unpack(enc["y"]))
    else:
        xv, yv = unpack(enc["xv"]), unpack(enc["yv"])
    base = enc["t_soil_base"]
    grid = unpack(enc["dt"]) + float(base if base is not None else np.nan)
    return SoilField(
        xv=xv,
        yv=yv,
        temp_grid=grid,
        positions=np.asarray(enc.get("positions") or [], dtype=float).reshape(-1, 2),
        t_soil_base=base,
        eval_time_index=enc.get("eval_time_index", -1),
        depth_model=copy.deepcopy(enc.get("depth_model") or {}),
        triangles=triangles,
        region=region,
    )


# ---------------------------------------------------------------------------
# results
# ---------------------------------------------------------------------------
def encode_simulation(result: SimulationResult, soil_field: Optional[int] = None) -> dict:
    """A simulation result; ``soil_field`` is the index of its map in the record's
    ``soil_fields`` (None: no map).  ``PlantSimulationResult`` keeps its class.  The
    peak events (``result.peaks``) go to "peaks" only when there are some; a variable
    flow (``result.flow_rate``) goes into the series ("flow")."""
    out = {
        "class": "plant" if isinstance(result, PlantSimulationResult) else "single",
        "positions": plain(np.asarray(result.positions, dtype=float).reshape(-1, 2)),
        "length": plain(result.length),
        "years": plain(result.years),
        "n_boreholes": plain(result.n_boreholes),
        "step_hours": plain(result.step_hours),
        "runtime_seconds": plain(result.runtime_seconds),
        "run_dir": plain(result.run_dir),
        "metadata": plain(dict(result.metadata or {})),
        "series": encode_series(
            result.time_years, result.inlet_temperature, result.outlet_temperature,
            getattr(result, "flow_rate", None),
            # where the limits apply (batch P1; nothing added for the outlet)
            reference=getattr(result, "fluid_reference", None),
        ),
        "soil_field": soil_field,
    }
    peaks = getattr(result, "peaks", None)
    if peaks is not None:
        out["peaks"] = encode_peaks(peaks)
    return out


def decode_simulation(
    enc: Optional[dict], soil_fields: Sequence = ()
) -> Optional[SimulationResult]:
    """The result of :func:`encode_simulation` (None for None); ``soil_fields``: the
    record's decoded maps.  A record without "peaks" gives ``peaks`` None, a series
    without "flow" ``flow_rate`` None, a series without "reference" ``fluid_reference``
    "outlet" (batch P1)."""
    if enc is None:
        return None
    cls = PlantSimulationResult if enc.get("class") == "plant" else SimulationResult
    t, inlet, outlet = decode_series(enc["series"])
    flow = decode_series_flow(enc["series"])
    index = enc.get("soil_field")
    return cls(
        time_years=t,
        inlet_temperature=inlet,
        outlet_temperature=outlet,
        positions=np.asarray(enc.get("positions") or [], dtype=float).reshape(-1, 2),
        length=enc.get("length"),
        years=enc.get("years"),
        n_boreholes=enc.get("n_boreholes"),
        soil_field=soil_fields[index] if index is not None else None,
        run_dir=enc.get("run_dir"),
        runtime_seconds=enc.get("runtime_seconds"),
        metadata=copy.deepcopy(enc.get("metadata") or {}),
        step_hours=enc.get("step_hours", 1.0),
        peaks=decode_peaks(enc.get("peaks")),
        flow_rate=flow,
        fluid_reference=series_reference(enc["series"]),
    )


def encode_optimization(result: OptimizationResult, soil_field: Optional[int] = None) -> dict:
    """An optimization result without its simulation (``metadata["simulation"]``: the
    record keeps that one as the run's simulation), raw solver result and objective
    history (nothing shows them)."""
    meta = {k: v for k, v in (result.metadata or {}).items() if k != "simulation"}
    return {
        "optimal_length": plain(result.optimal_length),
        "optimal_positions": plain(
            np.asarray(result.optimal_positions, dtype=float).reshape(-1, 2)
        ),
        "success": bool(result.success),
        "message": plain(result.message),
        "n_iterations": plain(result.n_iterations),
        "n_boreholes": plain(result.n_boreholes),
        "length_history": plain(np.asarray(result.length_history, dtype=float).ravel()),
        "runtime_seconds": plain(result.runtime_seconds),
        "run_dir": plain(result.run_dir),
        "metadata": plain(meta),
        "final_soil_field": soil_field,
    }


def decode_optimization(
    enc: Optional[dict], soil_fields: Sequence = (), simulation=None
) -> Optional[OptimizationResult]:
    """The result of :func:`encode_optimization` (None for None).

    ``metadata["simulation"]`` (when the result has a ``simulation_status``) is
    ``simulation`` when that status is "done", else None.
    """
    if enc is None:
        return None
    meta = copy.deepcopy(enc.get("metadata") or {})
    if "simulation_status" in meta:
        meta["simulation"] = simulation if meta.get("simulation_status") == "done" else None
    index = enc.get("final_soil_field")
    history = enc.get("length_history") or []
    return OptimizationResult(
        optimal_length=enc.get("optimal_length"),
        optimal_positions=np.asarray(
            enc.get("optimal_positions") or [], dtype=float
        ).reshape(-1, 2),
        success=bool(enc.get("success")),
        message=enc.get("message"),
        n_iterations=enc.get("n_iterations"),
        n_boreholes=enc.get("n_boreholes"),
        length_history=np.asarray(history, dtype=float),
        final_soil_field=soil_fields[index] if index is not None else None,
        run_dir=enc.get("run_dir"),
        runtime_seconds=enc.get("runtime_seconds"),
        metadata=meta,
    )


class SoilFieldTable:
    """The soil maps of one record, each stored once (the plants of a joint run share one)."""

    def __init__(self):
        self.encoded = []
        self._index = {}

    def index_of(self, sf: Optional[SoilField]) -> Optional[int]:
        """The index of ``sf`` in :attr:`encoded` (added on first use); None for None."""
        if sf is None:
            return None
        key = id(sf)
        if key not in self._index:
            self._index[key] = len(self.encoded)
            self.encoded.append(encode_soil_field(sf))
        return self._index[key]


def decode_soil_fields(encoded: Sequence) -> list:
    """The decoded maps of a record's ``soil_fields``."""
    return [decode_soil_field(e) for e in encoded or ()]
