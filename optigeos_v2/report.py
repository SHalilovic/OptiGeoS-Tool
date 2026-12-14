# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Presentation: resistance summaries, plots, result files."""
from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from shapely.geometry import MultiPoint

from optigeos_v2 import io
from optigeos_v2.config import HOURS_IN_YEAR, RunConfig
from optigeos_v2.ground_profile import ground_temperature
from optigeos_v2.pipeline import BHE_CLASSES, as_celsius, rb_ra
from optigeos_v2.src.helpers import create_meshgrid_from_geometry, to_celsius


# ---------------------------------------------------------------------------
def summarise_resistances(bhe_type, resistances):
    """
    Print R^Delta_1 / R^Delta_2 / R^Delta_12 and, for the U-tube types, the
    borehole resistance Rb and internal resistance Ra they correspond to.

    For a symmetric delta network:
        Rb       = R^Delta_1 / 2
        Ra_delta = R^Delta_12 in parallel with 2*R^Delta_1

    Ra is reported in the Claesson & Javed convention (unit flux on EACH pipe),
    which is what the multipole literature tabulates: a 1U channel is one pipe,
    a 2U channel is two, so Ra = pipes_per_channel * Ra_delta.
    """
    a = resistances["analytical"]
    RD1, RD12 = a["RD1"], a["RD12"]
    RD2 = a.get("RD2", np.inf)

    print("-" * 68)
    print(f" Borehole thermal resistances  --  {bhe_type}")
    print("-" * 68)
    print(f"   R^D_1  = {RD1:12.5f} m.K/W")
    print(f"   R^D_2  = {RD2:12.5f} m.K/W")
    print(f"   R^D_12 = {RD12:12.5f} m.K/W")

    if bhe_type in ("1U", "2U"):
        Rb, Ra = rb_ra(bhe_type, resistances)
        print(f"   -> Rb    = {Rb:12.5f} m.K/W   (borehole resistance)")
        print(f"   -> Ra    = {Ra:12.5f} m.K/W   (internal resistance)")
        if RD12 < 0:
            print("      note: R^D_12 < 0 because Ra > 4*Rb. This is the correct")
            print("            delta representation for widely spaced pipes in a")
            print("            poorly conducting grout, not an error. See CLAUDE.md.")
    else:
        print("   (coaxial: one channel is decoupled from the grout, R^D = inf,")
        print("    so Rb / Ra of the U-tube kind do not apply)")


def legacy_resistances(bhe_type, params, r_pipe):
    """
    R^Delta_1 / R^Delta_12 as the PREVIOUS optigeos version would have computed
    them: Bauer/Diersch shape-factor correlations, plus the two transcription
    errors that were in the 2U branch (missing /2 on R^Delta_1, missing square
    on u2). Reference only -- printed for comparison, never used to simulate.

    `r_pipe` is the advective film + pipe wall resistance of one leg, taken from
    the live code so only the grout treatment differs.
    """
    D = params['borehole_diameter']
    d_o = params['outer_diameter_pipe_in']
    lam_g = params['conductivity_grout']
    w = params['pipe_distance']

    if bhe_type == "1U":
        xi = np.log(np.sqrt(D**2 + 2*d_o**2) / (2*d_o)) / np.log(D / (np.sqrt(2)*d_o))
        Rg = np.arccosh((D**2 + d_o**2 - w**2)/(2*D*d_o)) / (2*np.pi*lam_g) \
             * (1.601 - 0.888*(w/D))
        R_fig, R_gs = r_pipe + xi*Rg, (1 - xi)*Rg
        R_ar = np.arccosh((2*w**2 - d_o**2)/d_o**2) / (2*np.pi*lam_g)
        R_gg = 2*R_gs*(R_ar - 2*xi*Rg) / (2*R_gs - R_ar + 2*xi*Rg)
        u1 = 1/R_fig + 1/R_gs + 1/R_gg
        return R_fig + R_gs, ((u1*R_fig*R_gg)**2 - R_fig**2)/R_gg

    if bhe_type == "2U":
        s = w*np.sqrt(2)
        xi = np.log(np.sqrt(D**2 + 4*d_o**2) / (2*np.sqrt(2)*d_o)) / np.log(D/(2*d_o))
        Rg = np.arccosh((D**2 + d_o**2 - s**2)/(2*D*d_o)) / (2*np.pi*lam_g) \
             * (3.098 - 4.432*(s/D) + 2.364*(s/D)**2)
        R_fig, R_gs = r_pipe + xi*Rg, (1 - xi)*Rg
        R_ar1 = np.arccosh((s**2 - d_o**2)/d_o**2) / (2*np.pi*lam_g)
        R_ar2 = np.arccosh((2*s**2 - d_o**2)/d_o**2) / (2*np.pi*lam_g)
        R_gg1 = 2*R_gs*(R_ar1 - 2*xi*Rg) / (2*R_gs - R_ar1 + 2*xi*Rg)
        R_gg2 = 2*R_gs*(R_ar2 - 2*xi*Rg) / (2*R_gs - R_ar2 + 2*xi*Rg)
        v = (R_gg1*R_gg2) / (2*(R_gg1 + R_gg2))
        u2 = 2/R_fig + 2/R_gs + 1/v
        return R_fig + R_gs, (R_fig**2/4)*(u2*v - 1/v)

    return None, None


def compare_with_legacy(bhe_type, resistances, fluid_params, params, length=None):
    """Print the old-vs-new delta resistances so a re-baselining run is obvious."""
    if bhe_type not in ("1U", "2U"):
        print("\n   (no legacy comparison: the coaxial branch was not usable before")
        print("    -- it omitted every advective film resistance and crashed on")
        print("    the missing R^D_2, so there is no meaningful baseline)")
        return

    cls = BHE_CLASSES[bhe_type]
    bhe = cls(fluid_params, params, length if length is not None else params["length"])
    d_o = params['outer_diameter_pipe_in']
    d_i = d_o - 2*params['pipe_wall_thickness_in']
    q = bhe.Q if bhe_type == "1U" else bhe.Q/2
    r_pipe = bhe.calc_r_adv(q/(np.pi*(d_i/2)**2), d_i) + bhe.calc_r_con_a(d_o/2, d_i/2)

    old_RD1, old_RD12 = legacy_resistances(bhe_type, params, r_pipe)
    new_RD1 = resistances["analytical"]["RD1"]
    new_RD12 = resistances["analytical"]["RD12"]

    print("\n   previous optigeos version (Bauer/Diersch correlations), for reference:")
    print(f"     R^D_1 : {old_RD1:10.5f}  ->  {new_RD1:10.5f}   "
          f"({100*(new_RD1/old_RD1 - 1):+.1f} %)")


def report_resistances(cfg: RunConfig, resistances, fluid_params, params, length=None) -> None:
    summarise_resistances(cfg.bhe_type, resistances)
    if cfg.bhe_type == "2U":
        print(f"   flow configuration: {params.get('flow_configuration_2U')} inlets")
    compare_with_legacy(cfg.bhe_type, resistances, fluid_params, params, length)


def report_profile(cfg: RunConfig, res: dict, nb: int) -> None:
    if "profiles" not in res:
        return
    times_p, profiles, H = res["times_p"], res["profiles"], res["H_seg"]
    one_yr = int(np.argmin(np.abs(times_p - HOURS_IN_YEAR * 3600.0)))
    print("   depth profile, load fraction per level (top -> bottom):")
    for lbl, idx in ((" 1 yr", one_yr), (f"{cfg.years:2d} yr", len(times_p) - 1)):
        print(f"     {lbl}   " + " ".join(f"{v:6.3f}" for v in profiles[idx]))
    print("     unif.   " + " ".join(f"{v:6.3f}" for v in H / H.sum()))


def report_per_borehole(res: dict, positions: np.ndarray, years: int) -> None:
    if "per_bh" not in res:
        return
    per_bh = res["per_bh"]
    rad = np.linalg.norm(positions - positions.mean(axis=0), axis=1)
    print(f"   per-borehole load fraction at {years} yr "
          f"(uniform would be {1.0 / len(positions):.4f} each):")
    print(f"     centre-most {per_bh[np.argmin(rad)]:.4f}   "
          f"edge-most {per_bh[np.argmax(rad)]:.4f}   "
          f"spread/mean {(per_bh.max() - per_bh.min()) / per_bh.mean():.3f}")


def report_fluid(res: dict) -> None:
    for name in ("outlet", "inlet"):
        v = res[f"{name}_fluid_temperature"]
        print(f"   {name:6s} fluid temperature: min {np.min(v):.2f} max {np.max(v):.2f} degC")


def plot_fluid_temperature(cfg: RunConfig, time_sec, outlet, inlet, *,
                           title="", limits=None, reference=None, show=False):
    """Full period plus a zoom on the last year -- the idiom four scripts pasted."""
    yrs = time_sec / (3600 * HOURS_IN_YEAR)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6), constrained_layout=True)
    fig.suptitle(title or f"Fluid temperature ({cfg.years} years) -- {cfg.bhe_type}, {cfg.model}",
                 fontsize=16, fontweight="bold")

    ax1.plot(yrs, inlet, color="#be9734", lw=1, label="Inlet")
    ax1.plot(yrs, outlet, color="#0d75de", lw=1, label="Outlet")
    if reference is not None:
        ax1.plot(yrs, reference, color="grey", lw=0.8, ls="--", label="uniform flux")
    for key, colour in (("T_min", "#2b7"), ("T_max", "#d33")):
        if limits and key in limits:
            ax1.axhline(to_celsius(limits[key]).magnitude, color=colour, ls=":", lw=1.2,
                        label=key)
    ax1.set(title="Long-term thermal evolution", xlabel="Time [years]",
            ylabel="Temperature [°C]")
    ax1.grid(True, ls="--", alpha=0.6)
    ax1.legend()

    ax2.plot(yrs[-HOURS_IN_YEAR:], outlet[-HOURS_IN_YEAR:],
             color="#0d75de", lw=1.5, label="Outlet")
    ax2.set(title=f"Zoom: year {cfg.years}", xlabel="Time [years]",
            ylabel="Temperature [°C]", facecolor="#f7f9f9")
    ax2.grid(True, ls="--", alpha=0.6)
    ax2.legend(loc="upper right")

    path = cfg.out("fluid_temperature", "png")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(path))
    plt.show() if show else plt.close(fig)
    return path


def summarise_uncertainty(res, percentiles=(5, 25, 50, 75, 95)) -> dict:
    """Percentile bands and the mean of an `uncertainty.UncertaintyResult`'s outlet
    cloud, at every timestep. Split out from the plot so the numbers can be tested
    without rendering -- same rationale as `soil_field` vs `plot_soil_map`."""
    percentiles = np.asarray(percentiles, float)
    return {"percentiles": percentiles,
           "outlet": np.percentile(res.outlet_samples, percentiles, axis=0),
           "outlet_mean": res.outlet_samples.mean(axis=0)}


def plot_fluid_temperature_uncertainty(cfg: RunConfig, res, *,
                                       bands=((5, 95), (25, 75)),
                                       title="", show=False):
    """Outlet fluid temperature prediction intervals for the final year."""
    yrs = res.time_sec / (3600 * HOURS_IN_YEAR)
    mean = res.outlet_samples.mean(axis=0)
    n = res.outlet_samples.shape[0]

    # Single subplot focused exclusively on the last year
    fig, ax = plt.subplots(figsize=(10, 6), constrained_layout=True)
    
    fig.suptitle(title or f"Fluid outlet temperature uncertainty ({cfg.years} "
                          f"years, {n} draws) -- {cfg.bhe_type}, {cfg.model}",
                 fontsize=14, fontweight="bold")

    sl = slice(-HOURS_IN_YEAR, None)

    # Increased alpha values for clearer band visibility
    # The wider band (5-95%) gets lower alpha, inner band (25-75%) gets higher alpha
    alphas = [0.25, 0.45]

    for (lo, hi), a in zip(bands, alphas):
        lo_v, hi_v = np.percentile(res.outlet_samples[:, sl], [lo, hi], axis=0)
        ax.fill_between(
            yrs[sl], lo_v, hi_v, 
            color="#3498db",  # Vibrant blue fill
            alpha=a, 
            lw=0, 
            label=f"{lo}–{hi}% percentile range"
        )

    # Darker/contrasting color (dark navy/charcoal) with increased linewidth so the mean pops out
    ax.plot(
        yrs[sl], mean[sl], 
        color="#1a252f", 
        lw=2.0, 
        label="Mean outlet temp"
    )

    ax.set(
        title=f"Zoom: Year {cfg.years}", 
        xlabel="Time [years]",
        ylabel="Temperature [°C]", 
        facecolor="#f8f9fa"
    )
    ax.grid(True, ls="--", alpha=0.5)
    ax.legend(loc="upper right", framealpha=0.9)

    path = cfg.out("fluid_temperature_uncertainty", "png")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(path), dpi=300)
    plt.show() if show else plt.close(fig)
    return path


def soil_field(cfg: RunConfig, solver, params, positions, time_sec, *,
               length=None, z_eval=None):
    """Soil temperature over the field's convex hull, in degC, with the grid,
    the undisturbed baseline and the colour levels. Split out from the drawing
    so the units can be tested without rendering."""
    L = length if length is not None else params["length"]
    hull = MultiPoint([tuple(p) for p in positions]).convex_hull
    x, y, xv, yv, mesh_xy = create_meshgrid_from_geometry(
        hull, plot_pad=cfg.plot_pad, plot_coarsity=cfg.plot_coarsity)

    kw = {}
    if z_eval is not None and cfg.model != "uniform":
        kw["z_eval"] = z_eval
    field = as_celsius(solver, solver.calculate_soil_temperature_on_meshgrid(
        mesh_xy, L, positions, time_sec, t_eval_idx=-1, **kw))

    # planning tool (the soil and flow batch): the undisturbed temperature at L/2
    # follows the layered profile ("geothermal_profile") when there is one
    base = ground_temperature(to_celsius(params["soil_temperature_boundary"]).magnitude,
                              params["geothermal_gradient"],
                              params.get("geothermal_profile"), L / 2)
    levels = np.linspace(base - 0.5, float(np.max(field)) + 0.5, 51)
    return dict(xv=xv, yv=yv, field=field, grid=field.reshape(xv.shape),
                base=base, levels=levels, L=L)


def draw_soil_field(ax, cfg: RunConfig, m, delta_t_max=None):
    """The thermal plume itself: filled contours plus, when a soil constraint
    is given, its isotherm.

    `delta_t_max` is `Delta_T_max_border` -- the bound the optimiser actually
    enforces. There is no other level worth drawing: it is labelled with both
    the rise and the absolute temperature so it cannot be misread. With no
    constraint (`delta_t_max` is None) the plume is drawn with no isotherm.
    Returns (filled_contour, legend_handles). Split out of `plot_soil_map` so
    the optimisation figure draws the same plume rather than a second
    implementation of it."""
    contour = ax.contourf(m["xv"], m["yv"], m["grid"], levels=m["levels"],
                          cmap="RdYlBu_r", extend="both")
    handles = []
    if delta_t_max:
        ax.contour(m["xv"], m["yv"], m["grid"], levels=[m["base"] + delta_t_max],
                   colors="black", linewidths=2.0, linestyles="-")
        handles.append(Line2D([], [], color="black", ls="-", lw=2.0,
                              label=f"+{delta_t_max:g} K  "
                                    f"({m['base'] + delta_t_max:.1f} °C)  = constraint"))
    return contour, handles


def plot_soil_map(cfg: RunConfig, solver, params, positions, time_sec, *,
                  length=None, z_eval=None, show=False, delta_t_max=None,
                  polygon=None, eval_xy=None):
    """Absolute soil temperature at z, over the convex hull of the field.

    `delta_t_max` is `Delta_T_max_border`; pass it when a soil constraint is
    in effect so its isotherm is drawn alongside the plume. `polygon` and
    `eval_xy` are the property boundary and the boundary soil sensors -- the
    same pair `plot_optimised_layout` draws -- so a length-only run shows
    where the constraint was actually evaluated."""
    m = soil_field(cfg, solver, params, positions, time_sec,
                   length=length, z_eval=z_eval)
    fig, ax = plt.subplots(figsize=(10, 8))
    contour, handles = draw_soil_field(ax, cfg, m, delta_t_max=delta_t_max)
    ax.scatter(positions[:, 0], positions[:, 1], c="black", marker="x", s=50,
               zorder=5)
    handles.append(Line2D([], [], color="black", ls="", marker="x", label="BHEs"))
    if polygon is not None:
        ax.plot(*polygon.exterior.xy, color="black", lw=1.2, ls="-", zorder=3)
        handles.append(Line2D([], [], color="black", lw=1.2, label="property boundary"))
    if eval_xy is not None:
        ax.scatter(*np.asarray(eval_xy).T, c="black", s=8, zorder=4)
        handles.append(Line2D([], [], color="black", ls="", marker=".",
                              label="soil sensors (where the bound applies)"))
    ax.set(title=f"Length: {m['L']:.2f} m", xlabel="x [m]", ylabel="y [m]")
    ax.set_aspect("equal")
    fig.colorbar(contour, ax=ax).set_label("Temperature [°C]")
    ax.legend(handles=handles, loc="upper right", framealpha=0.9, fontsize=9)

    path = cfg.out("soil_temperature", "png")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(path))
    plt.show() if show else plt.close(fig)
    return path


def plot_optimised_layout(cfg: RunConfig, initial, final, *, solver=None,
                          params=None, time_sec=None, length=None, polygon=None,
                          eval_xy=None, cells=None, delta_t_max=None, beta=None,
                          solver_name=None, show=False):
    """The optimisation result over the thermal plume it produces.

    The background is the same map `plot_soil_map` draws -- the axial soil map
    consistent with the profile the coupled solver actually solved, evaluated
    at `soil_z_fraction * L*`. Without a solver (plots suppressed, or
    `plot_soil: false`) the figure degrades to the plain scatter it used to be.

    `cells` are the BUFFERED Voronoi regions of the starting tessellation,
    drawn green: they are the optimiser's spatial constraint, one borehole
    confined to each -- narrowed inward by d_min/2 on edges shared with a
    neighbouring cell, and by d_neigh (defaults to d_min/2) on edges that
    coincide with the property boundary -- so they say exactly what the
    positions were free to do -- see `GeometryManager.get_spatial_constraints`.

    `delta_t_max` is `Delta_T_max_border`. When given, the isotherm of THAT
    rise is drawn, because it is the only line on the figure the optimiser
    actually enforced -- and only at `eval_xy`, never between the sensors.
    """
    fig, ax = plt.subplots(figsize=(10, 8))
    sub, handles = "", []
    if solver is not None:
        m = soil_field(cfg, solver, params, final, time_sec,
                       length=length, z_eval=cfg.soil_z_fraction * length)
        contour, handles = draw_soil_field(ax, cfg, m, delta_t_max=delta_t_max)
        fig.colorbar(contour, ax=ax).set_label("Temperature [°C]")
        sub = (f"soil temperature at z = {cfg.soil_z_fraction * length:.1f} m, "
               f"year {cfg.years}")
    if cells is not None:
        # `GeometryManager.regions` is a GeometryCollection in point order;
        # a plain sequence of polygons is accepted too
        cells = list(getattr(cells, "geoms", cells))
        for cell in cells:
            xs, ys = np.asarray(cell.exterior.coords).T
            ax.fill(xs, ys, facecolor="#2e8b57", alpha=0.13, zorder=1)
            ax.plot(xs, ys, color="#2e8b57", lw=1.0, alpha=0.8, zorder=2)
        handles.append(Patch(facecolor="#2e8b57", alpha=0.3, edgecolor="#2e8b57",
                             label="buffered Voronoi cell (position constraint)"))
    if polygon is not None:
        ax.plot(*polygon.exterior.xy, color="black", lw=1.2, ls="-", zorder=3)
        handles.append(Line2D([], [], color="black", lw=1.2,
                              label="property boundary"))
    label = "initial" if beta is None else f"initial (CVT, beta = {beta:.4f} 1/m)"
    ax.scatter(*np.asarray(initial).T, facecolors="none", edgecolors="#333333",
               s=70, lw=1.2, zorder=4)
    handles.append(Line2D([], [], color="#333333", ls="", marker="o",
                          markerfacecolor="none", label=label))
    ax.scatter(*np.asarray(final).T, c="black", marker="x", s=80, lw=1.8,
               zorder=5)
    handles.append(Line2D([], [], color="black", ls="", marker="x",
                          label="optimised"))
    if eval_xy is not None:
        ax.scatter(*np.asarray(eval_xy).T, c="black", s=8, zorder=4)
        handles.append(Line2D([], [], color="black", ls="", marker=".",
                              label="soil sensors (where the bound applies)"))
    who = "" if solver_name is None else f", {solver_name}"
    head = "Optimised layout" if length is None else \
        f"Optimised layout -- L* = {length:.2f} m"
    ax.set(title=head + who + ("\n" + sub.lstrip() if sub else ""),
           xlabel="x [m]", ylabel="y [m]")
    ax.set_aspect("equal")
    # below the axes: the colour bar owns the right margin, and the plume fills
    # the axes, so an inside legend would cover the field it explains
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.09),
              ncol=3, framealpha=0.95, fontsize=9)

    path = cfg.out("optimization_result", "png")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(path), dpi=150, bbox_inches="tight")
    plt.show() if show else plt.close(fig)
    return path


def save_results(cfg: RunConfig, res: dict, positions=None) -> None:
    io.save_series(cfg, "outlet_fluid_temperature", res["outlet_fluid_temperature"],
                   header="T_outlet_degC")
    io.save_series(cfg, "inlet_fluid_temperature", res["inlet_fluid_temperature"],
                   header="T_inlet_degC")
    if "profiles" in res:
        n = res["profiles"].shape[1]
        io.save_table(cfg, "axial_depth_profile",
                      [res["times_p"] / (HOURS_IN_YEAR * 3600.0), res["profiles"]],
                      header="time_yr," + ",".join(f"level_{i}" for i in range(n)))
    if "per_bh" in res and positions is not None:
        rad = np.linalg.norm(positions - positions.mean(axis=0), axis=1)
        io.save_table(cfg, "per_borehole_load", [positions, rad, res["per_bh"]],
                      header="x,y,r_from_centre,load_fraction")
