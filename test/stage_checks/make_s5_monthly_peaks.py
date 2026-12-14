# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Write the stage-check project ``S5_monthly_peaks.optigeos`` (batch 13) from ``S1_simulation``.

    python test/stage_checks/make_s5_monthly_peaks.py           # write the project
    python test/stage_checks/make_s5_monthly_peaks.py --check   # compare with the stored file

S5 is S1 (25 × 120 m in Garching, 10 years, Coupled 1D, simulation) with its hourly
ground load turned into a monthly table with peak loads, as a user would type it:

* ``resolution`` "monthly_1", ``source`` "ground", no file (``profile_path`` "");
* ``profile_heat`` / ``profile_cool`` [W]: per 730-h block of S1's 8760 hourly values the
  mean of the positive (extraction) and of the negative (injection) part; ``profile_values``
  = heating − cooling (18.18 / 193.10 MWh/a; the totals "18.2" / "193.1");
* ``monthly_peaks``: per block the largest value of each part (heating 64.95 … 57.21 kW in
  January–April and October–December, cooling 35.77 … 139.73 kW in every month), 6 h; where
  6 h × peak is more than the month's energy the whole hours that fit (April heating 4 h,
  October heating 5 h); no peak where a part has no energy;
* position "end", except the February heating peak ("start") and the August cooling peak
  ("middle"), so that the check also covers window ends between the monthly steps.

Everything else (field, subsurface, BHE, timeline, limits) is S1's.  The file is written as
``save_project`` writes it (JSON, indent 2, UTF-8, no final line end), with LF line ends.
Only the standard library and numpy are needed; the app is not imported.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "S1_simulation.optigeos")
TARGET = os.path.join(HERE, "S5_monthly_peaks.optigeos")
MONTH_H = 730          # hours of a month block (8760 / 12)
PEAK_HOURS = 6         # default duration of a peak [h]
POSITIONS = {("heat", 2): "start", ("cool", 8): "middle"}   # the rest: "end"


def _duration(peak_w: float, mean_w: float) -> int:
    """6 h, or the whole hours that fit into the month's energy; 0: no peak."""
    if peak_w <= 0.0 or mean_w <= 0.0:
        return 0
    if peak_w * PEAK_HOURS <= mean_w * MONTH_H:
        return PEAK_HOURS
    return int(np.floor(mean_w * MONTH_H / peak_w))


def build(project: dict) -> dict:
    """S5 from the S1 project ``project`` (changed in place and returned)."""
    demand = project["arrays"]["1"]["demand"]
    hourly = np.asarray(demand["profile_values"], dtype=float)[: 12 * MONTH_H]
    blocks = hourly.reshape(12, MONTH_H)
    parts = {"heat": np.clip(blocks, 0.0, None), "cool": np.clip(-blocks, 0.0, None)}
    means = {kind: part.mean(axis=1) for kind, part in parts.items()}
    peaks = {}
    for kind, part in parts.items():
        entries = {}
        for m in range(12):
            peak = float(part[m].max())
            hours = _duration(peak, float(means[kind][m]))
            if hours < 1:
                continue
            entries[str(m + 1)] = {
                "power_w": peak,
                "hours": hours,
                "position": POSITIONS.get((kind, m + 1), "end"),
            }
        peaks[kind] = entries
    heat, cool = means["heat"], means["cool"]
    project["meta"]["name"] = "Stage check – monthly table with peak loads"
    project["meta"]["address"] = (
        "25 BHE à 120 m, 10 Jahre, Coupled 1D, Monatswerte mit Spitzenlasten")
    new_demand = {
        "profile_values": [float(v) for v in heat - cool],
        "profile_path": "",
        "source": "ground",
        "cop": demand.get("cop", "4.5"),
        "eer": demand.get("eer", "5.2"),
        "total_heating": f"{heat.sum() * MONTH_H / 1e6:.1f}",
        "total_cooling": f"{cool.sum() * MONTH_H / 1e6:.1f}",
        "resolution": "monthly_1",
        "profile_heat": [float(v) for v in heat],
        "profile_cool": [float(v) for v in cool],
        "monthly_peaks": peaks,
    }
    project["arrays"]["1"]["demand"] = new_demand
    return project


def _text(project: dict) -> str:
    return json.dumps(project, indent=2, ensure_ascii=False)


def _report(project: dict) -> None:
    demand = project["arrays"]["1"]["demand"]
    heat = np.asarray(demand["profile_heat"]) * MONTH_H / 1e6
    cool = np.asarray(demand["profile_cool"]) * MONTH_H / 1e6
    print(f"energy heating {heat.sum():.2f} MWh/a, cooling {cool.sum():.2f} MWh/a "
          f"(totals {demand['total_heating']} / {demand['total_cooling']})")
    for kind in ("heat", "cool"):
        rows = demand["monthly_peaks"][kind]
        text = ", ".join(
            f"{m}: {e['power_w'] / 1e3:.2f} kW {e['hours']} h {e['position']}"
            for m, e in rows.items())
        print(f"{kind} peaks ({len(rows)} months): {text}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true",
                        help="compare with the stored S5 file instead of writing it")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    with open(SOURCE, "rb") as f:
        source = json.loads(f.read().decode("utf-8"))
    project = build(source)
    _report(project)
    text = _text(project)
    if args.check:
        with open(TARGET, "rb") as f:
            stored = f.read().decode("utf-8").replace("\r\n", "\n")
        same = stored == text
        print("stored file is " + ("identical" if same else "DIFFERENT"))
        return 0 if same else 1
    with open(TARGET, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"written: {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
