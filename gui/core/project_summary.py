# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations
from dataclasses import dataclass, field
from PySide6.QtCore import QCoreApplication
from backend.models import fluid_reference, timestep
from backend.models.flow import DEFAULT_MIN_FLOW_PERCENT
from gui.core import demand_model, flow_direction, geo, gui_adapter, input_rules
from gui.core import monthly_table, plausibility
from gui.core.groundwater import GRADIENT_KEY, GROUNDWATER_DARCY_KEY, KF_KEY, darcy_of
from gui.core.numbers import parse_number
from gui.core.template_names import template_title
import math


def _t(text: str) -> str:
    return QCoreApplication.translate("ProjectSummary", text)


@dataclass
class SummaryRow:
    label: str
    value: str
    # blocks the calculation (sections 1-5) until the input is fixed
    issue: str = ""
    # shown like an issue, but it does not block: e.g. a limit a simulation cannot
    # check (the simulation only checks limits; the run notes say what was skipped)
    warning: str = ""
    # the issue blocks the calculation in a later section too (the min. / max. depth of
    # section 6: the run would stop at its set-up)
    blocking: bool = False


@dataclass
class SummarySection:
    number: int
    title: str
    rows: list[SummaryRow] = field(default_factory=list)

    @property
    def issue_count(self) -> int:
        """Return how many rows in this section are marked as issues."""
        return sum(1 for row in self.rows if row.issue)

    @property
    def note_count(self) -> int:
        """Return how many rows in this section carry an issue or a warning."""
        return sum(1 for row in self.rows if row.issue or row.warning)


@dataclass
class PlantSummary:
    name: str
    mode: str
    sections: list[SummarySection] = field(default_factory=list)

    @property
    def issue_count(self) -> int:
        """Return how many issues this plant summary contains."""
        return sum(section.issue_count for section in self.sections)

    @property
    def note_count(self) -> int:
        """Return how many issues and warnings this plant summary contains."""
        return sum(section.note_count for section in self.sections)


def blocks_calculation(section: SummarySection, row: SummaryRow, *, run_only=True) -> bool:
    """The one rule for what in the project summary blocks: an issue of sections 1-5
    blocks a new calculation and the results / report of a stored run; after section 5
    only the rows marked blocking (the min. / max. depth: the run would stop at its
    set-up), and only a new calculation (``run_only``).  A warning never blocks.

    The project window disables its Calculation button and turns its Summary button
    red by this rule; the summary window and its export mark the notes that block."""
    if not row.issue or row.issue == _t("Heat pump is not recorded"):
        return False
    return section.number <= 5 or (run_only and row.blocking)


def _clean(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _row(
    label: str, value, *, unit: str = "", required: bool = True, invalid: str = ""
) -> SummaryRow:
    """One displayed line. A blank required value is an issue."""
    text = _clean(value)
    if not text:
        if required:
            return SummaryRow(label, "—", invalid or _t("Value is missing"))
        return SummaryRow(label, "—")
    if unit and unit not in text:
        text = f"{text} {unit}"
    return SummaryRow(label, text)


def _number_row(label: str, value, *, unit: str = "", required: bool = True) -> SummaryRow:
    text = _clean(value).replace(",", ".")
    if not text:
        return _row(label, "", unit=unit, required=required)
    try:
        number = float(text)
    except ValueError:
        return SummaryRow(label, _clean(value), _t("Not a number"))
    if not math.isfinite(number):
        return SummaryRow(label, _clean(value), _t("Invalid number"))
    if number < 0:
        return SummaryRow(label, _clean(value), _t("Value is negative"))
    shown = _clean(value)
    if unit and unit not in shown:
        shown = f"{shown} {unit}"
    return SummaryRow(label, shown)


def _saved(state) -> bool:
    return bool(state)


def _plant_years(plant: dict):
    """The plant's operating years on the timeline (end - start, as the run takes
    them), or None when start and end are not valid."""
    try:
        start = int(_clean(plant.get("start")) or 0)
        end = int(_clean(plant.get("end")) or 0)
    except ValueError:
        return None
    return end - start if 0 <= start < end else None


def build_plant_summary(plant: dict) -> PlantSummary:
    """``plant`` has name, states, start, end, simulation, optimization (and optionally
    ``start_layout_neighbours``: the fixed BHEs of the other plants of a joint run, see
    ``gui_adapter.start_layout_neighbours``, for the start layout's staleness; and
    ``joint_findings``: findings of the joint run that concern this plant, e.g. its BHEs
    overlapping those of another system, ``gui.core.input_rules.joint_findings``)."""
    states = plant.get("states") or {}
    # the load profile is read for these years, as in the run
    years = _plant_years(plant)
    # batch P1, decision 8: every active system takes part in every calculation; one with
    # neither Simulation nor Optimization ticked is simulated with its inputs, so its
    # inputs are checked (and block) as a simulation's
    optimization = bool(plant.get("optimization"))
    simulation = bool(plant.get("simulation")) or not optimization
    mode_bits = []
    if simulation:
        mode_bits.append(_t("Simulation"))
    if optimization:
        mode_bits.append(_t("Optimization"))
    mode = f" {_t('and')} ".join(mode_bits)

    roles = [role for role, chosen in (("sim", simulation), ("opt", optimization)) if chosen]
    # the input rules of the run (batch P1, gui.core.input_rules): the same findings as the
    # cards of the system page and the input check of the run set-up; the typical ranges
    # come from gui.core.plausibility below
    role = "opt" if optimization else "sim"
    findings = input_rules.check_plant(states, role=role, soft=False)
    # batch P3, S056: BHEs overlapping those of another system (section 3, blocks)
    findings = list(findings) + list(plant.get("joint_findings") or [])
    # batch P2: the fluid limits T_min / T_max the run checks (blank everywhere or not a
    # number: an issue), in section 5 for a simulation, in section 6 for an optimization
    limit_found = input_rules.findings_for(findings, "limits")
    sections = [
        _untergrund(states.get("subsurface") or {}, states, findings=findings),
        _ews(states.get("ews") or {}, states, roles, findings=findings),
        _config(
            states.get("config") or {},
            states.get("wp") or {},
            simulation=simulation,
            optimization=optimization,
            length=gui_adapter.is_length_goal(states.get("optimization")),
            subsurface=states.get("subsurface") or {},
            states=states,
            findings=findings,
        ),
        _demand(states.get("demand") or {}, years),
        _simulation(
            states.get("simparams") or {},
            plant.get("start"),
            plant.get("end"),
            states=states,
            years=years,
            chosen=simulation,
            optimized=optimization,
            limit_found=limit_found if role == "sim" else [],
        ),
        _optimization(
            states.get("optimization") or {},
            states.get("boundary") or {},
            chosen=optimization,
            states=states,
            years=years,
            neighbours=plant.get("start_layout_neighbours"),
            limit_found=limit_found if role == "opt" else [],
        ),
    ]
    _add_findings(
        sections,
        plausibility.plant_findings(
            states,
            simulation=simulation,
            optimization=optimization,
            years=years,
        ),
    )
    return PlantSummary(name=plant.get("name") or _t("BHE system"), mode=mode, sections=sections)


def _finding_rows() -> dict:
    """The row a plausibility finding belongs to (its ``field``), by the row's label (the
    labels of :func:`_distance_rows` for d_min and the property distance)."""
    return {
        "grout_lambda": _t("Grout λ"),
        "borehole_depth": _t("Borehole depth"),
        "d_min": _t("BHE distance"),
        "boundary_distance": _t("Property distance"),
        "l_min": _t("Min. depth"),
        "l_max": _t("Max. depth"),
        # batch P1: the site values and the borehole diameter
        "t0": _t("Temperature"),
        "qgeo": _t("Geothermal heat flux"),
        "bore_diameter": _t("Borehole diameter"),
    }


def _add_findings(sections, findings) -> None:
    """The plausibility notes (:mod:`gui.core.plausibility`: a value outside its typical
    range) as warnings, which never block the calculation: on the row of the value when its
    section shows one, else on a row of their own; none when that row has an issue already
    (a value outside the hard limits of :mod:`gui.core.input_rules` is outside its typical
    range too)."""
    by_number = {section.number: section for section in sections}
    rows = _finding_rows()
    # a note on a row of its own whose value another row checks: none while that row has
    # an issue (batch P3, S058: the flow per borehole next to the red flow limit)
    related = {"flow_per_borehole": _t("Flow rate")}
    for found in findings:
        section = by_number.get(found.section)
        if section is None:
            continue
        if found.key in related and any(
            r.label == related[found.key] and r.issue for r in section.rows
        ):
            continue
        target = rows.get(found.field)
        row = None
        if target:
            if any(r.label == target and r.issue for r in section.rows):
                continue
            row = next((r for r in section.rows if r.label == target and not r.issue), None)
        if row is None:
            section.rows.append(SummaryRow(found.label, found.value, warning=found.note))
        elif row.warning:
            row.warning = f"{row.warning}; {found.note}"
        else:
            row.warning = found.note


def _join(texts) -> str:
    """Texts joined with "; ", each once, in order."""
    seen = []
    for text in texts:
        if text and str(text) not in seen:
            seen.append(str(text))
    return "; ".join(seen)


def _with_findings(row: SummaryRow, found, *, named=False) -> SummaryRow:
    """``row`` checked by the input rules (batch P1, :mod:`gui.core.input_rules`): an error
    becomes the row's issue (it blocks the calculation) unless the row has one already, a
    warning (the groundwater classes, BHEs closer than d_min) its warning.  ``named``: the
    row shows several fields, so each text names its field."""
    errors = [f.short() if named else f.text for f in found if f.is_error]
    warnings = [f.short() if named else f.text for f in found if not f.is_error]
    if errors and not row.issue:
        row.issue = _join(errors)
    if warnings:
        row.warning = _join([row.warning] + warnings)
    return row


def _extra_rows(found) -> list:
    """Rows of their own for findings that no row of the section shows (a typed layer value,
    an impossible BHE geometry)."""
    return [
        SummaryRow(
            f.label or _t("Input"),
            f.value or "—",
            f.text if f.is_error else "",
            warning="" if f.is_error else f.text,
        )
        for f in found
    ]


def _untergrund(sub: dict, states=None, findings=None) -> SummarySection:
    """Section 1.  ``findings``: the plant's input findings
    (``gui.core.input_rules.check_plant``; None: those of ``sub``)."""
    section = SummarySection(1, _t("Subsurface"))
    if not _saved(sub):
        section.rows.append(SummaryRow(_t("Status"), "—", _t("Subsurface is not recorded")))
        return section
    if findings is None:
        findings = input_rules.subsurface_findings(sub, states=states, soft=False)
    found = [f for f in findings if f.window == "subsurface"]

    layers = sub.get("layers") or []
    material = ""
    if layers:
        try:
            material = _clean(layers[0][1])
        except (IndexError, TypeError):
            material = ""
    section.rows.append(_row(_t("Soil type"), material, invalid=_t("Material is missing")))

    lam_text, lam_issue = "—", _t("Thermal conductivity is missing")
    # the depth the plant's calculation averages down to: a simulation the borehole length,
    # an optimization the reference depth, else its start length (gui_adapter)
    plant_states = dict(states or {})
    plant_states["subsurface"] = sub
    depth = gui_adapter.soil_averaging_depth(plant_states)
    eff = gui_adapter.effective_soil_properties(layers, max_depth=depth)
    if eff:
        lam_text = f"{eff[0]:.2f} W/mK"
        lam_issue = ""
    section.rows.append(SummaryRow(_t("Thermal conductivity (λ)"), lam_text, lam_issue))
    if eff:
        optimized = ((states or {}).get("options") or {}).get("optimierung")
        source = gui_adapter.optimization_soil_depth(plant_states)[1] if optimized else "length"
        shown = {
            "length": _t("%1 m (borehole length)"),
            "reference": _t("%1 m (reference depth)"),
            "start": _t("%1 m (start length)"),
        }[source].replace("%1", f"{depth:g}")
        section.rows.append(SummaryRow(_t("Soil values averaged down to"), shown))
        extended = gui_adapter.deepest_layer_extension(layers, depth)
        if extended is not None:
            section.rows.append(
                SummaryRow(
                    _t("Deepest layer"),
                    _t("%1 extended from %2 m to %3 m")
                    .replace("%1", extended[2] or "—")
                    .replace("%2", f"{extended[0]:g}")
                    .replace("%3", f"{extended[1]:g}"),
                )
            )

    # the layer table; a layer without λ / cᵥ stops the run; values from the user's own
    # library are not in the project yet (those supplied with the program are only a run note)
    resolved = gui_adapter.resolve_layers(layers)
    gw_flags = sub.get("layer_gw") or []
    # depths missing, not numbers, equal or not increasing (batch P1, ROB-12): they block
    depths = [f for f in found if f.kind == "layers"]
    if depths:
        section.rows.append(
            SummaryRow(_t("Layer depths"), ", ".join(_clean(r[0]) for r in layers if r) or "—",
                       _join(f.text for f in depths))
        )
    for layer in resolved:
        section.rows.append(_layer_row(layer, gw_flags))
    # a typed λ / cᵥ that is not a number or outside the hard limits (the layer row shows the
    # library's value the run would have taken before batch P1)
    section.rows.extend(_extra_rows(f for f in found if f.field in ("layer.lambda", "layer.cv")))
    own = []
    for layer in resolved:
        if "user" in (layer.lam_from, layer.cv_from) and layer.material not in own:
            own.append(layer.material)
    if own:
        section.rows.append(
            SummaryRow(
                _t("Material values"),
                _t("Your library: %1").replace("%1", ", ".join(own)),
                warning=_t("Not stored in the project yet (saved with the project)"),
            )
        )

    if sub.get("gw_enabled"):
        speed = _clean(sub.get("adv_velocity"))
        # the Darcy velocity q the Subsurface window converted into v (batch T3; information)
        darcy = _clean(sub.get(GROUNDWATER_DARCY_KEY)) if darcy_of(sub) is not None else ""
        # k_f and i the Subsurface window made q from (batch P1, V-25; information)
        kf, gradient = _clean(sub.get(KF_KEY)), _clean(sub.get(GRADIENT_KEY))
        from_kf = bool(kf and gradient and parse_number(kf)[1] == ""
                       and parse_number(gradient)[1] == "")
        if speed and from_kf:
            text = _t("Yes, %1 m/s (from k_f = %2 m/s, i = %3)")
            row = SummaryRow(
                _t("Groundwater"),
                text.replace("%1", speed).replace("%2", kf).replace("%3", gradient),
            )
        elif speed and darcy:
            text = _t("Yes, %1 m/s (from a Darcy velocity of %2 m/s)")
            row = SummaryRow(_t("Groundwater"), text.replace("%1", speed).replace("%2", darcy))
        elif speed:
            row = SummaryRow(_t("Groundwater"), _t("Yes, %1 m/s").replace("%1", speed))
        else:
            row = SummaryRow(_t("Groundwater"), _t("Yes"), _t("Flow velocity is missing"))
        # the velocity (a number, at most 0.01 m/s; the groundwater classes as warnings), the
        # flow direction (a number) and the information fields (batch P1: PE-03, PE-05, PE-07)
        # batch P2 (decision 6): no layer marked as aquifer blocks the calculation
        groundwater = [
            f for f in found
            if f.field in ("subsurface.adv_velocity", "subsurface.adv_direction_deg",
                           "subsurface.aquifer")
            or f.field in input_rules.GROUNDWATER_INFO_RULES
        ]
        if row.issue:  # "Flow velocity is missing" says it already
            groundwater = [f for f in groundwater if f.kind != "missing"
                           or f.field != "subsurface.adv_velocity"]
        row = _with_findings(row, groundwater, named=True)
        section.rows.append(row)
        # batch P2: the flow acts only in the aquifer layers; the velocity the calculation
        # uses while they cover only part of the ground down to the averaging depth (not
        # while no layer is marked: the row above has the issue that blocks)
        record = gui_adapter.groundwater_record(sub, depth)
        share = gui_adapter.record_share(record)
        if (record is not None and share is not None and share < 1.0
                and not gui_adapter.aquifer_blocked(sub)):
            section.rows.append(
                SummaryRow(
                    _t("Effective velocity v_eff"),
                    _t("%1 m/s (aquifer %2 of %3 m)")
                    .replace("%1", gui_adapter.effective_velocity_text(record["gw_effective"]))
                    .replace("%2", f"{round(float(record['gw_aquifer']), 1):g}")
                    .replace("%3", f"{round(float(record['gw_depth']), 1):g}"),
                )
            )
        # batch P1 (PE-08 / V-24): the direction as an azimuth with its compass point
        section.rows.append(SummaryRow(_t("Flow direction"), _direction_text(sub)))
    else:
        section.rows.append(SummaryRow(_t("Groundwater"), _t("No")))

    # T0 and the heat flux: a number within the hard limits (batch P1, PE-03: 0-40 °C,
    # 0-0.5 W/m² with the unit hints); a blank one blocks
    section.rows.append(
        _with_findings(_info_row(_t("Temperature"), sub.get("t0"), "°C"),
                       input_rules.findings_for(found, "subsurface.t0"))
    )
    section.rows.append(
        _with_findings(_info_row(_t("Geothermal heat flux"), sub.get("qgeo"), "W/m²"),
                       input_rules.findings_for(found, "subsurface.qgeo"))
    )
    return section


def _direction_text(sub: dict) -> str:
    """The groundwater direction as the Subsurface window shows it: the azimuth (0° = north,
    clockwise; stored: 0° = east, counter-clockwise) and its compass point, "225° (SW)";
    "—" when it is blank or not a number (``gui.core.flow_direction``)."""
    shown = flow_direction.azimuth_text(sub.get("adv_direction_deg"))
    if not shown:
        return "—"
    point = flow_direction.compass(shown)
    return f"{shown}° ({point})" if point else f"{shown}°"


def _layer_row(layer, gw_flags) -> SummaryRow:
    """One row of the layer table: depth, material, λ and cᵥ as the calculation takes
    them (``(library)``: not stored in the project), groundwater; an issue when λ or cᵥ is
    missing (the run stops for it)."""

    def value(number, source, unit):
        if number is None:
            return "—"
        text = f"{gui_adapter.layer_value_text(number)} {unit}"
        return text if source == "project" else f"{text} ({_t('library')})"

    label = (
        _t("Layer %1 (%2–%3 m)")
        .replace("%1", str(layer.number))
        .replace("%2", f"{layer.top:g}")
        .replace("%3", f"{layer.bottom:g}")
    )
    bits = [
        layer.material or "—",
        f"λ {value(layer.lam, layer.lam_from, 'W/(m·K)')}",
        f"cᵥ {value(layer.cv, layer.cv_from, 'MJ/(m³·K)')}",
    ]
    if 0 <= layer.row < len(gw_flags) and gw_flags[layer.row]:
        bits.append(_t("groundwater"))
    return SummaryRow(label, ", ".join(bits), _t("λ / cᵥ missing") if layer.missing else "")


def _info_row(label: str, value, unit: str = "") -> SummaryRow:
    """A value shown as saved, never an issue (the run takes the template's value for a
    blank one, or reports it at its set-up)."""
    text = _clean(value)
    if not text:
        return SummaryRow(label, "—")
    return SummaryRow(label, f"{text} {unit}" if unit and unit not in text else text)


def _joined(parts) -> str:
    """``"λ 0.48 W/(m·K), ρ 1050 kg/m³"`` from ``(symbol, value, unit)``; blank values
    left out ("—" when all are blank)."""
    shown = [f"{symbol} {_clean(value)} {unit}" for symbol, value, unit in parts if _clean(value)]
    return ", ".join(shown) or "—"


def _ews(ews: dict, states=None, roles=(), findings=None) -> SummarySection:
    """Section 2; ``roles``: the runs the plant is ticked for ("sim", "opt"), whose T_min is
    compared with the fluid's freezing point.  ``findings``: the plant's input findings
    (``gui.core.input_rules.check_plant``; None: those of ``ews``): batch P1 checks every
    field (PE-05, ROB-14, ROB-16: a text in a grout, fluid or flow field blocks; so does a
    blank one, whose message gives the template value, decision 17a)."""
    section = SummarySection(2, _t("BHE"))
    if not _saved(ews):
        section.rows.append(SummaryRow(_t("Status"), "—", _t("BHE is not recorded")))
        return section
    if findings is None:
        plant_states = dict(states or {})
        plant_states["ews"] = ews
        role = "opt" if "opt" in roles else "sim"
        findings = input_rules.ews_findings(plant_states, role=role, soft=False)
    found = [f for f in findings if f.window == "ews"]

    def of(*fields):
        return [f for f in found if f.field in fields]

    geom = ews.get("ews") or {}
    grout = ews.get("grout") or {}
    geometry_issue = ""
    if ews.get("geometry_valid") is False:
        geometry_issue = _t("Invalid borehole geometry")
    bore = _number_row(_t("Borehole diameter"), geom.get("Bohrlochdurchmesser"), unit="mm")
    if geometry_issue and not bore.issue:
        bore = SummaryRow(bore.label, bore.value, geometry_issue)
    elif not _clean(geom.get("Bohrlochdurchmesser")):
        bore = SummaryRow(_t("Borehole diameter"), "—", _t("Borehole diameter is not defined"))
    _with_findings(bore, of("ews.ews.Bohrlochdurchmesser"))

    section.rows.append(_row(_t("Borehole type"), ews.get("ews_type_name"), required=False))
    if gui_adapter.bhe_type_from_name(ews.get("ews_type_name")) == "2U":
        diagonal = gui_adapter.flow_configuration_2U(ews) == "diagonal"
        section.rows.append(
            _row(
                _t("Double-U inlets"),
                _t("Diagonal") if diagonal else _t("Adjacent"),
                required=False,
            )
        )
    fluid = ews.get("fluid") or {}
    fluid_fields = tuple("ews.fluid." + name for name in input_rules.FLUID_FIELDS[:4])
    section.rows.extend(
        [
            bore,
            _with_findings(
                _number_row(_t("Outside diameter"), geom.get("Außendurchmesser"), unit="mm"),
                of("ews.ews.Außendurchmesser"),
            ),
            _with_findings(
                _info_row(_t("Pipe wall thickness"), geom.get("Wandstärke"), "mm"),
                of("ews.ews.Wandstärke"),
            ),
            # the value as entered with how it is measured
            _with_findings(
                SummaryRow(_t("Pipe distance"), gui_adapter.pipe_distance_text(ews) or "—"),
                of("ews.ews.Mittenabstand U-Rohr"),
            ),
            _with_findings(
                _number_row(
                    _t("Pipe thermal conductivity"), geom.get("Wärmeleitfähigkeit"), unit="W/(m·K)"
                ),
                of("ews.ews.Wärmeleitfähigkeit"),
            ),
            _info_row(_t("Grout"), ews.get("grout_name")),
            _with_findings(
                _number_row(_t("Grout λ"), grout.get("Wärmeleitfähigkeit"), unit="W/(m·K)"),
                of("ews.grout.Wärmeleitfähigkeit"),
            ),
            _with_findings(
                SummaryRow(
                    _t("Grout heat capacity / density"),
                    _joined(
                        (
                            ("c", grout.get("Wärmekapazität"), "J/(kg·K)"),
                            ("ρ", grout.get("Dichte"), "kg/m³"),
                        )
                    ),
                ),
                of("ews.grout.Wärmekapazität", "ews.grout.Dichte", "ews.grout.empty"),
                named=True,
            ),
            _info_row(_t("Fluid"), ews.get("fluid_name")),
            _with_findings(
                SummaryRow(
                    _t("Fluid properties"),
                    _joined(
                        (
                            ("λ", fluid.get("Wärmeleitfähigkeit"), "W/(m·K)"),
                            ("c", fluid.get("Wärmekapazität"), "J/(kg·K)"),
                            ("ρ", fluid.get("Dichte"), "kg/m³"),
                            ("η", fluid.get("Viskosität"), "mPa·s"),
                        )
                    ),
                ),
                of(*fluid_fields),
                named=True,
            ),
            _flow_row(ews, input_rules.findings_for(found, "ews.thermo")),
        ]
    )
    # an impossible geometry the BHE window did not mark (a hand-edited or older project)
    geometry = of("ews.geometry")
    if geometry and not geometry_issue:
        section.rows.append(
            SummaryRow(_t("BHE geometry"), "—", _join(f.text for f in geometry))
        )
    section.rows.append(
        _with_findings(_freezing_row(ews, states, roles), of("ews.fluid.Gefrierpunkt"))
    )
    return section


def _flow_row(ews: dict, found=None) -> SummaryRow:
    """The flow rate as entered in the BHE window (heat carrier – thermodynamics); blank:
    "—".  A fixed spread shows the heating and the cooling spread (a blank cooling spread is
    the heating one) and the variable flow with its minimum flow (blank: 10 %).  ``found``:
    the input findings of the flow (batch P1, PE-06: a volume flow or spread that is not a
    number or not above 0 blocks; decision 17a: a blank volume flow blocks too, its message
    gives the template value); None: those of ``ews``."""
    if found is None:
        found = input_rules.findings_for(input_rules.ews_findings({"ews": ews}, soft=False),
                                         "ews.thermo")
    return _with_findings(_flow_text_row(ews), found, named=True)


def _flow_text_row(ews: dict) -> SummaryRow:
    """The row of :func:`_flow_row` before its check."""
    thermo = ews.get("thermo") or {}
    option = str(thermo.get("flow_option") or "pro_sonde")
    volume = _clean(thermo.get("volumenstrom"))
    spread = _clean(thermo.get("spreizung"))
    label = _t("Flow rate")
    if option == "fest_spreizung" and spread:
        cool = _clean(thermo.get("spreizung_kuehlen"))
        cool_value = gui_adapter.safe_float(cool)
        if cool_value is None or cool_value <= 0:
            cool = spread  # blank or not usable: the heating spread
        text = _t("Fixed temperature spread: heating %1 K, cooling %2 K")
        minimum = None
        if plausibility.variable_flow_on(ews):
            minimum = plausibility.min_flow_percent(ews)
            if minimum is None or not 0 < minimum <= 100:
                minimum = DEFAULT_MIN_FLOW_PERCENT
            text = _t(
                "Fixed temperature spread: heating %1 K, cooling %2 K, variable flow (min. %3 %)"
            )
        text = text.replace("%1", spread).replace("%2", cool)
        if minimum is not None:
            text = text.replace("%3", f"{minimum:g}")
        return SummaryRow(label, text)
    if option != "fest_spreizung" and volume:
        if option == "pro_anlage":
            return SummaryRow(label, _t("%1 m³/h for the borehole field").replace("%1", volume))
        return SummaryRow(label, _t("%1 m³/h per borehole").replace("%1", volume))
    # blank (a saved BHE window): the run no longer takes the template's flow (decision
    # 17a); the finding of the input rules names the field and the template value
    return SummaryRow(label, "—")


def _freezing_row(ews: dict, states, roles) -> SummaryRow:
    """The fluid's freezing point (BHE window; blank: unknown) and, never blocking, a warning
    when the min. fluid temperature the run keeps (T_min of the simulation / optimization
    the plant is ticked for) lies below it or less than 1 K above it.  A T_min nobody entered
    (source "default", batch P2: the run refuses it) is not compared."""
    plant_states = dict(states or {})
    plant_states["ews"] = ews
    freezing = gui_adapter.fluid_freezing_point(plant_states)
    if freezing is None:
        return SummaryRow(_t("Fluid freezing point"), _t("Unknown"))
    warning = ""
    for role in roles:
        limits = gui_adapter.plant_limits(plant_states, role)
        if limits["source"]["t_min"] == "default":
            continue
        t_min = limits["t_min"]
        level = gui_adapter.freezing_level(t_min, freezing)
        if level == "below":
            warning = _t("T_min (%1 °C) is below the freezing point of the fluid").replace(
                "%1", f"{t_min:g}"
            )
            break
        if level == "near":
            warning = _t(
                "T_min (%1 °C) is less than 1 K above the freezing point of the fluid"
            ).replace("%1", f"{t_min:g}")
    return SummaryRow(_t("Fluid freezing point"), f"{freezing:g} °C", warning=warning)


def _borehole_count(config: dict) -> int:
    count = 0
    for row in config.get("table_data") or []:
        try:
            x = float(str(row[1]).replace(",", "."))
            y = float(str(row[2]).replace(",", "."))
        except (ValueError, IndexError, TypeError):
            continue
        if not math.isfinite(x) or not math.isfinite(y):
            continue
        count += 1
    return count


def _config(
    config: dict,
    wp: dict,
    *,
    simulation=False,
    optimization=False,
    length=False,
    subsurface=None,
    states=None,
    findings=None,
) -> SummarySection:
    """Section 3.  What the run needs (the same rules as the set-up in ``gui_adapter``):
    borehole positions for a simulation or a length optimization, an available area
    for a system design (a length optimization without one runs without the soil
    limit at the boundary).  ``subsurface``: the plant's subsurface (its groundwater
    flow, for the sensor locations).  ``states``: the plant's states (d_min and the
    distance to the property boundary; BHE pairs closer than d_min and BHEs closer to the
    boundary than that are listed, as a warning: the runs do not stop for them).
    ``findings``: the plant's input findings (``gui.core.input_rules.check_plant``; None:
    those of the configuration): batch P1 (ROB-06) blocks overlapping BHEs, and BHEs closer
    than d_min under the setting "do not calculate"."""
    section = SummarySection(3, _t("System configuration"))
    role = "opt" if optimization else "sim"
    if findings is None:
        findings = input_rules.config_findings(
            {**(states or {}), "config": config}, role=role, soft=False
        )
    found = [f for f in findings if f.window == "config"]
    if not _saved(config):
        section.rows.append(
            SummaryRow(_t("Status"), "—", _t("System configuration is not recorded"))
        )
    else:
        section.rows.append(
            _with_findings(
                _number_row(_t("Borehole depth"), config.get("depth"), unit="m"),
                input_rules.findings_for(found, "config.depth"),
            )
        )
        count = _borehole_count(config)
        area = len(config.get("freiflaeche_coords") or [])
        has_area = geo.has_area(config)
        needs_area = optimization and not length
        if count:
            section.rows.append(SummaryRow(_t("Number of boreholes"), str(count)))
        elif simulation:
            section.rows.append(
                SummaryRow(
                    _t("Number of boreholes"), "—", _t("The simulation needs borehole positions")
                )
            )
        elif optimization and length:
            section.rows.append(
                SummaryRow(
                    _t("Number of boreholes"),
                    "—",
                    _t("The length optimization needs borehole positions"),
                )
            )
        elif optimization or has_area:
            # a system design places the boreholes itself
            section.rows.append(SummaryRow(_t("Number of boreholes"), "—"))
        else:
            section.rows.append(
                SummaryRow(
                    _t("Number of boreholes"), "—", _t("No borehole positions and no open area")
                )
            )
        if has_area:
            section.rows.append(
                SummaryRow(_t("Open area"), _t("%1 points").replace("%1", str(area)))
            )
        elif needs_area:
            section.rows.append(
                SummaryRow(_t("Open area"), "—", _t("The system design needs an open area"))
            )
        else:
            section.rows.append(SummaryRow(_t("Open area"), "—"))
        outside = geo.bhes_outside_area(config)
        if outside:
            section.rows.append(
                SummaryRow(
                    _t("BHE positions"),
                    _t("%1 outside the available area").replace("%1", str(len(outside))),
                    _t("BHEs outside the available area: %1").replace("%1", ", ".join(outside)),
                )
            )
        section.rows.extend(
            _distance_rows({**(states or {}), "config": config}, has_area, found=found)
        )
        sensors = _sensor_row(config, has_area, subsurface)
        if sensors is not None:
            section.rows.append(sensors)

    return section


#: the pairs of BHEs named in the warning of the BHE distance row (the rest: " …")
_PAIRS_SHOWN = 10


def _pairs_text(pairs) -> str:
    """``"BHE-1–BHE-2 (6.00 m), …"``: the first :data:`_PAIRS_SHOWN` of ``pairs``
    (``geo.close_pairs``, closest first), with " …" when there are more."""
    shown = ", ".join(f"{a}–{b} ({metres:.2f} m)" for a, b, metres in pairs[:_PAIRS_SHOWN])
    return shown + (" …" if len(pairs) > _PAIRS_SHOWN else "")


def _distance_rows(states: dict, has_area: bool, found=None) -> list:
    """The BHE distance (d_min) and the property distance (the min. distance to the property
    boundary, Borehole field), as the System configuration names them; the BHE pairs closer
    than the BHE distance (with the tolerance of the System configuration) and the BHEs
    inside the property but closer to its boundary than the property distance, each a
    warning that does not block (a simulation or a length optimization keeps their
    positions; a system design places them anew, only its pilot BHEs count).

    Batch P1 (ROB-06): ``found``, the input findings of the configuration
    (``gui.core.input_rules.config_findings``; None: those of ``states``), decide: BHEs closer
    than the borehole diameter overlap (a row of their own, an issue that blocks); BHE pairs
    closer than d_min are an issue under the setting "do not calculate", else a warning; a
    d_min that is not a number blocks."""
    if found is None:
        found = input_rules.config_findings(states, soft=False)
    limits = gui_adapter.plant_limits(states, "opt")
    rows = []
    overlaps = [f for f in found if f.kind == "overlap"]
    if overlaps:
        count = sum(len(f.pairs) for f in overlaps)
        rows.append(
            SummaryRow(
                _t("Overlapping BHEs"),
                _t("%1 pair(s)").replace("%1", str(count)),
                _join(f.text for f in overlaps),
            )
        )
    d_min = limits["d_min"]
    if d_min is not None:
        close = [f for f in found if f.kind == "close"]
        pairs = [pair for f in close for pair in f.pairs]
        text = ""
        if pairs:
            text = (
                _t("BHE pairs closer than %1 m: %2")
                .replace("%1", f"{d_min:g}")
                .replace("%2", _pairs_text(pairs))
            )
        blocked = any(f.is_error for f in close)
        row = SummaryRow(
            _t("BHE distance"),
            f"{d_min:g} m{_constraint_suffix(limits['source']['d_min'])}",
            text if blocked else "",
            warning="" if blocked else text,
        )
        rows.append(_with_findings(row, input_rules.findings_for(found, "boundary.d_min")))
    edge = limits["boundary_distance"]
    if edge is None:
        return rows
    if limits["source"]["d_neigh"] == "config":
        shown = f"{edge:g} m"
    else:
        shown = _t("%1 m (blank: half the BHE distance)").replace("%1", f"{edge:g}")
    near = geo.bhes_near_boundary(states.get("config") or {}, edge) if has_area else []
    warning = ""
    if near:
        warning = (
            _t("BHEs closer than %1 m to the property boundary: %2")
            .replace("%1", f"{edge:g}")
            .replace("%2", ", ".join(near))
        )
    rows.append(SummaryRow(_t("Property distance"), shown, warning=warning))
    return rows


def _sensor_row(config: dict, has_area: bool, subsurface=None):
    """Where the soil limit at the boundary is checked: the saved sensor locations, else
    the automatic ones; None without an area and without saved sensors.  Warnings: saved
    sensors without an area (not used), placed for another area, or placed downstream of
    a groundwater flow the calculation does not have (``subsurface``, as in the run)."""
    status = gui_adapter.sensor_status(config)
    label = _t("Sensor locations")
    if status is None:
        if not has_area:
            return None
        text = _t("Automatic: every %1 m on the property boundary")
        return SummaryRow(label, text.replace("%1", f"{gui_adapter.SENSOR_SPACING:g}"))
    if status["mode"] == "downstream":
        # batch P1 (PE-08 / V-24): the stored direction (0° = east) shown as an azimuth
        azimuth = flow_direction.azimuth_of_math(status["direction_deg"])
        text = (
            _t("%1 sensors downstream (%2° ± %3°)")
            .replace("%2", f"{azimuth:g}")
            .replace("%3", f"{status['spread_deg']:g}")
        )
    elif status["mode"] == "uniform":
        text = _t("%1 sensors, every %2 m on the property boundary").replace(
            "%2", f"{status['spacing']:g}"
        )
    else:
        text = _t("%1 sensors, placed by hand")
    warnings = []
    if not has_area:
        # the runs use saved sensors only with an area (they are kept for a new one)
        warnings.append(_t("Not used: no available area"))
    elif status["stale"]:
        warnings.append(
            _t("Placed for an earlier available area: check them in the system configuration")
        )
    if has_area and gui_adapter.sensor_flow_mismatch(status, subsurface):
        warnings.append(
            _t(
                "Placed downstream of a groundwater flow the calculation does not have "
                "(switched off or another direction): set them again in the system "
                "configuration"
            )
        )
    return SummaryRow(
        label, text.replace("%1", str(status["count"])), warning="; ".join(warnings)
    )


def _demand_info(demand: dict, years=None):
    """``demand_model.summary`` of the demand (what it is, its year-1 energies), None when
    its values cannot be read."""
    try:
        return demand_model.summary(demand, years)
    except (TypeError, ValueError, IndexError, KeyError):
        return None


def _demand(demand: dict, years=None) -> SummarySection:
    """Section 4; ``years``: the plant's operating years (None: not known), the load
    profile is read for them as in the run (``timestep.guess_resolution``).  Where the data
    comes from, how a building load is converted (cooling type, COP / EER, single or
    monthly values), the hot water (annual total or file column) and the year-1 ground
    load (:func:`gui.core.demand_model.summary`)."""
    section = SummarySection(4, _t("Heating / cooling demand"))
    if not _saved(demand):
        section.rows.append(
            SummaryRow(_t("Status"), "—", _t("Heating / cooling demand is not recorded"))
        )
        return section

    info = _demand_info(demand, years)
    source = demand.get("source")
    if source == "building":
        source_text = _t("Building load")
    elif source == "ground":
        source_text = _t("Ground load")
    else:
        source_text = "—"
    section.rows.append(
        SummaryRow(
            _t("Source"),
            source_text,
            "" if source in ("building", "ground") else _t("Source is missing"),
        )
    )
    section.rows.append(_data_row(demand, info))
    section.rows.append(
        _number_row(_t("Heating total"), demand.get("total_heating"), unit="MWh/a", required=False)
    )
    section.rows.append(
        _number_row(_t("Cooling total"), demand.get("total_cooling"), unit="MWh/a", required=False)
    )
    if source == "building":
        section.rows.extend(_conversion_rows(demand))
    section.rows.append(_dhw_row(demand, info))
    peaks = _heat_peak_row(demand)
    if peaks is not None:
        section.rows.append(peaks)

    values = demand.get("profile_values") or []
    if values:
        found = timestep.guess_resolution(len(values), years)
        if found is None:
            # calendar years with 29 February in some of them: the run's message (how to fix it)
            issue = timestep.mixed_leap_message(len(values), years) or _t(
                "Needs 8760 hourly, 365 daily or 12 monthly values per year "
                "(8784 or 366 in a leap year)"
            )
            section.rows.append(
                SummaryRow(
                    _t("Load profile"),
                    _t("%1 values").replace("%1", str(len(values))),
                    issue,
                )
            )
        else:
            kind = {
                1: _t("%1 hourly values"),
                24: _t("%1 daily values"),
                timestep.MONTH_HOURS: _t("%1 monthly values"),
            }[found[0]]
            text = kind.replace("%1", str(len(values)))
            if timestep.guess_leap_resolution(len(values), years) is not None:
                # the run drops 29 February (with a set-up note): shown, not blocking
                text += " (" + _t("29 February is dropped") + ")"
            text, issue = _partial_profile(demand, len(values), years, text)
            if not issue:
                # zeros only (no heating, cooling or hot water, no peak): no load, the run
                # stops with the same text (batch P1, ROB-08)
                zero = gui_adapter.missing_profile_text(demand)
                issue = zero[:1].upper() + zero[1:] if zero else ""
            if found[0] == timestep.MONTH_HOURS:
                # the peak loads of the monthly table (added to the monthly steps as pulses)
                peaks = monthly_table.summary_text(demand)
                if peaks:
                    text += "; " + peaks
            section.rows.append(SummaryRow(_t("Load profile"), text, issue))
            ground = _ground_year_row(info)
            if ground is not None:
                section.rows.append(ground)
    elif gui_adapter.demand_table_has_values(demand):
        # an older project: its old monthly table (without units) is not used
        missing = gui_adapter.missing_profile_text(demand)
        section.rows.append(
            SummaryRow(
                _t("Load profile"),
                _t("Old monthly table"),
                missing[:1].upper() + missing[1:],
            )
        )
    else:
        section.rows.append(SummaryRow(_t("Load profile"), "—", _t("Load profile is missing")))
    if monthly_table.has_peaks(demand):
        # a peak that breaks a rule of the monthly table: the run stops at its set-up
        problem = monthly_table.peak_problem(demand, years)
        if problem:
            section.rows.append(
                SummaryRow(_t("Peak loads"), monthly_table.summary_text(demand), problem)
            )
    return section


def _partial_profile(demand: dict, n_values: int, years, text: str) -> tuple[str, str]:
    """``(text, issue)`` of the profile row for a profile of 2 to ``years`` - 1 whole years
    (:func:`timestep.partial_years`): with "Repeat the last year" the text says which
    years repeat it; without, the run refuses the profile (an issue that blocks)."""
    found = timestep.partial_years(n_values, years)
    if found is None:
        return text, ""
    covered, plant = int(found[1]), int(years)
    if not gui_adapter.repeat_last_year_on(demand):
        issue = _t(
            "Covers %1 of %2 operating years: tick 'Repeat the last year' in the demand "
            "window or import data for all years"
        )
        return text, issue.replace("%1", str(covered)).replace("%2", str(plant))
    if plant - covered == 1:
        repeat = _t("last year repeated for year %1").replace("%1", str(plant))
    else:
        repeat = (
            _t("last year repeated for years %1 to %2")
            .replace("%1", str(covered + 1))
            .replace("%2", str(plant))
        )
    return f"{text} ({repeat})", ""


def _data_row(demand: dict, info) -> SummaryRow:
    """Where the load data comes from (``demand["import"]``, else derived from the saved
    keys, :func:`gui.core.demand_model.summary`): a file (and its sheet), a load template,
    the monthly table, or a profile saved before the import assistant."""
    label = _t("Data")
    origin = info.origin if info is not None else "none"
    name = (info.source_name if info is not None else None) or "—"
    record = demand.get(demand_model.IMPORT_KEY)
    sheet = _clean(record.get("sheet")) if isinstance(record, dict) else ""
    if origin == "file" and sheet:
        return SummaryRow(label, _t("File %1, sheet %2").replace("%1", name).replace("%2", sheet))
    if origin == "file":
        return SummaryRow(label, _t("File %1").replace("%1", name))
    if origin == "template":
        return SummaryRow(label, _t("Template: %1").replace("%1", template_title(name)))
    if origin == "table":
        return SummaryRow(label, _t("Monthly table (entered values)"))
    if origin == "saved":
        return SummaryRow(label, _t("Saved profile (before the import assistant)"))
    return SummaryRow(label, "—")


def _span(values) -> str:
    """``"3.9–5.2"`` of a few numbers, one number when they are all equal."""
    low, high = min(values), max(values)
    return f"{low:g}" if low == high else f"{low:g}–{high:g}"


def _factor_row(label: str, demand: dict, key: str, monthly_key: str, monthly) -> SummaryRow:
    """The COP or the EER: the single value as entered (a blank one is an issue, as before
    T2: the run would take its default), or with monthly values (``monthly``: the 12 values
    the run uses; at least one month entered) their range; then a blank single value is an
    issue only when a month uses it."""
    row = _number_row(label, demand.get(key))
    raw = demand.get(monthly_key)
    raw = list(raw) if isinstance(raw, (list, tuple)) else []
    typed = [bool(_clean(raw[m] if m < len(raw) else None)) for m in range(12)]
    if monthly is None or not any(typed):
        return row
    issue = row.issue if (not all(typed) or _clean(demand.get(key))) else ""
    return SummaryRow(label, _t("Monthly values %1").replace("%1", _span(monthly)), issue)


def _conversion_rows(demand: dict) -> list:
    """How a building load becomes the ground load (:func:`gui.core.demand_model.conversion`):
    the cooling type, the COP and, when the chiller is used, the EER (single or monthly
    values) and the share of free cooling."""
    conv = demand_model.conversion(demand)
    cooling = demand_model.cooling_text(demand)
    rows = [
        SummaryRow(_t("Cooling"), cooling[:1].upper() + cooling[1:] if cooling else "—"),
        _factor_row("COP", demand, "cop", demand_model.COP_MONTHLY_KEY, conv.cop_monthly),
    ]
    if conv.cooling_mode in ("active", "mixed"):
        rows.append(
            _factor_row("EER", demand, "eer", demand_model.EER_MONTHLY_KEY, conv.eer_monthly)
        )
    if conv.cooling_mode == "mixed":
        rows.append(SummaryRow(_t("Free-cooling share"), f"{conv.share or 0.0:g} %"))
    return rows


def _dhw_ground_mwh(demand: dict, info) -> float | None:
    """The hot water's part from the ground [MWh/a, year 1]: the annual total × (1 − 1/COP),
    or the file column's year-1 energy × (1 − 1/COP); None when not valid or not known."""
    if demand_model.dhw_source_of(demand) == "profile":
        building = info.annual.get("dhw") if info is not None else None
        cop = info.dhw_cop if info is not None else None
        if building is None or cop is None or cop < 1:
            return None
        return float(building) * (1.0 - 1.0 / cop)
    found = demand_model.dhw_total_values(demand)
    if found is None:
        return None
    total, cop = found
    return total * (1.0 - 1.0 / cop)


def _dhw_row(demand: dict, info=None) -> SummaryRow:
    """Domestic hot water (demand window: ``dhw`` on / off; the annual total ``dhw_total``
    [MWh/a] or a column of the load file, ``dhw_source`` "profile"; ``dhw_cop``); a project
    saved before the field existed has it off.  With hot water on it also shows the part
    taken from the ground in year 1 (:func:`_dhw_ground_mwh`; ``info``:
    :func:`_demand_info`); missing or invalid inputs are an issue, because the run stops
    at its set-up (:func:`gui_adapter.dhw_problem`)."""
    label = _t("Domestic hot water")
    if not gui_adapter.dhw_on(demand):
        return SummaryRow(label, _t("No"))
    cop = _clean(demand.get("dhw_cop")) or "—"
    if demand_model.dhw_source_of(demand) == "profile":
        text = _t("Yes, from the load file, COP %1").replace("%1", cop)
    else:
        total = _clean(demand.get("dhw_total")) or "—"
        text = _t("Yes, %1 MWh/a, COP %2").replace("%1", total).replace("%2", cop)
    problem = gui_adapter.dhw_problem(demand)
    ground = None if problem else _dhw_ground_mwh(demand, info)
    if ground is not None:
        text += " → " + _t("%1 MWh/a from the ground").replace("%1", f"{ground:.1f}")
    return SummaryRow(label, text, problem)


def _heat_peak_row(demand: dict):
    """Batch P1 (V-05b): "Heating peaks: include hot water" when the heating peaks of the
    monthly table are the heat pump's capacity including the hot water
    (``peak_dhw_included``, hot water on, at least one heating peak); None otherwise (the
    hot water is added to the peak, as before)."""
    try:
        used = monthly_table.used_peaks(demand)["heat"]
    except (TypeError, ValueError, KeyError):
        return None
    if not used or not demand_model.peak_dhw_included(demand) or not gui_adapter.dhw_on(demand):
        return None
    return SummaryRow(_t("Heating peaks"), _t("Include hot water (heat pump capacity)"))


def _ground_year_row(info):
    """The ground load the run uses in year 1: the sums of the extracting and of the
    injecting steps [MWh/a] (:func:`gui.core.demand_model.summary`); None when not known."""
    if info is None:
        return None
    extraction, injection = info.annual.get("extraction"), info.annual.get("injection")
    if extraction is None or injection is None:
        return None
    text = (
        _t("Extraction %1 MWh/a, injection %2 MWh/a")
        .replace("%1", f"{extraction:.1f}")
        .replace("%2", f"{injection:.1f}")
    )
    return SummaryRow(_t("Ground load (year 1)"), text)


def _time_step_row(states, years=None) -> SummaryRow:
    """The plant's one time step.

    A saved value that is not allowed is mapped. It is shown and does not block.
    """
    from gui.widgets.time_step_select import step_label

    setting = gui_adapter.time_step_setting(states)
    text = step_label(setting["hours"])
    demand = (states or {}).get("demand") or {}
    values = demand.get("profile_values") or []
    found = timestep.guess_resolution(len(values), years) if values else None
    # monthly values with peak loads of the monthly table: the peaks are added as pulses
    pulses = (
        found is not None
        and found[0] == timestep.MONTH_HOURS
        and monthly_table.has_peaks(demand)
    )
    if found is not None and found[0] > setting["hours"]:
        if pulses:
            steps = _t(
                "calculated in steps of %1, the resolution of the load profile; the peaks of "
                "the monthly table are added as short pulses"
            )
        else:
            steps = _t("calculated in steps of %1, the resolution of the load profile")
        text += " — " + steps.replace("%1", step_label(found[0]))
    elif pulses:
        text += " — " + _t("the peaks of the monthly table are added as short pulses")
    if setting.get("stored") is not None:
        # the run maps it to the nearest step (with a set-up note): no reason to block it
        text += (
            " ("
            + (
                _t("The saved value %1 h is not available; %2 is used")
                .replace("%1", f"{setting['stored']:g}")
                .replace("%2", step_label(setting["hours"]))
            )
            + ")"
        )
    return SummaryRow(_t("Time step"), text)


def _source_suffix(source) -> str:
    """The source of a limit that is not entered here: optimization constraints or default."""
    if source == "boundary":
        return f" ({_t('optimization constraints')})"
    if source == "default":
        return f" ({_t('default')})"
    return ""


def _limit_part(value, source) -> str:
    """One fluid limit ``"-3 °C (optimization constraints)"``; "—" for a T_min / T_max
    nobody entered (source "default"; batch P2: the run refuses it, the template's value is
    no longer used)."""
    if source == "default" or value is None:
        return "—"
    return f"{value:g} °C{_source_suffix(source)}"


def _fluid_limits_text(limits) -> str:
    """``"-3 … 40 °C"``, with the source of the values that are not entered; "—" for a
    value nobody entered (:func:`_limit_part`)."""
    lo, hi = limits["t_min"], limits["t_max"]
    s_lo, s_hi = limits["source"]["t_min"], limits["source"]["t_max"]
    if s_lo == s_hi == "default":
        return "—"
    if s_lo == s_hi and lo is not None and hi is not None:
        return f"{lo:g} … {hi:g} °C{_source_suffix(s_lo)}"
    return f"{_limit_part(lo, s_lo)} … {_limit_part(hi, s_hi)}"


def _simulation_limits(section, states, chosen: bool, found=()) -> None:
    """The limits a simulation of the plant checks.

    A limit it cannot check is a warning when the plant is simulated, never an issue:
    a simulation only checks limits, so it is not blocked (the run skips the check
    and says so in its notes).  ``found``: the findings of T_min / T_max
    (``gui.core.input_rules.limit_findings``; batch P2): a blank or unreadable value is the
    issue of the fluid limits row, which blocks like every issue of section 5.
    """
    limits = gui_adapter.plant_limits(states, "sim")
    warning = ""
    entered = "default" not in (limits["source"]["t_min"], limits["source"]["t_max"])
    if chosen and entered and limits["t_min"] is not None and limits["t_max"] is not None:
        if limits["t_min"] >= limits["t_max"]:
            warning = _t("The min. temperature must be lower than the max. temperature")
    reference = limits.get("reference") or "outlet"
    label = _t("Fluid limits (borehole outlet)") if reference == "outlet" else _t("Fluid limits")
    section.rows.append(
        _with_findings(
            SummaryRow(label, _fluid_limits_text(limits), warning=warning), found, named=True
        )
    )
    section.rows.extend(_reference_rows(reference))
    label = _t("Soil limit at the property boundary")
    if not limits["soil"]:
        section.rows.append(SummaryRow(label, _t("Not checked")))
        return
    warning = ""
    if chosen:
        area = gui_adapter.simulation_limit_context(states)["area"]
        if area == "no_area":
            warning = _t("No open area: the soil limit cannot be checked")
        elif area == "outside":
            warning = _t(
                "Not all boreholes lie in the open area: the soil limit cannot be checked"
            )
    shown = f"{limits['dt_max']:g} K{_source_suffix(limits['source']['dt_max'])}"
    section.rows.append(SummaryRow(label, shown, warning=warning))


def _reference_rows(reference) -> list:
    """Batch P1 (OW-01): the row "Limits apply to" when T_min / T_max do not apply to the
    BHE outlet (the outlet, the default and the only point before, has no row)."""
    if fluid_reference.is_default(reference):
        return []
    return [SummaryRow(_t("Limits apply to"), str(fluid_reference.point(reference)))]


def _simulation(
    sim: dict, start, end, states=None, years=None, chosen: bool = False, optimized: bool = False,
    limit_found=(),
) -> SummarySection:
    """Section 5; ``chosen``: the plant is simulated (its limits can then be a warning).

    An optimized plant that is not simulated does not use the simulation parameters
    (its time step, map and limits are in section 6): only its period is checked.
    ``limit_found``: the findings of T_min / T_max of a simulation (batch P2,
    :func:`_simulation_limits`).
    """
    section = SummarySection(5, _t("Simulation parameters"))
    states = states if states is not None else {"simparams": sim}
    start_text = _clean(start) or "0"
    end_text = _clean(end) or "0"
    issue = ""
    try:
        start_year = int(float(start_text.replace(",", ".")))
        end_year = int(float(end_text.replace(",", ".")))
        if start_year < 0:
            issue = _t("The start year is negative")
        elif start_year > end_year:
            issue = _t("The start year is later than the end year")
        elif start_year == end_year:
            issue = _t("The end year must be later than the start year")
    except ValueError:
        issue = _t("Start and end must be whole numbers")
    section.rows.append(SummaryRow(_t("Period"), f"{start_text} – {end_text}", issue))

    if optimized and not chosen:
        section.rows.append(SummaryRow(_t("Parameters"), _t("Not used by the optimization")))
        return section
    if not _saved(sim):
        section.rows.append(
            SummaryRow(_t("Parameters"), "—", _t("Not saved (the timeline is used)"))
        )
        _simulation_limits(section, states, chosen, limit_found)
        return section

    section.rows.append(_number_row(_t("Simulation duration"), sim.get("years"), unit=_t("years")))
    section.rows.append(_time_step_row(states if states is not None else {"simparams": sim}, years))
    soil = gui_adapter.soil_map_setting(states, "sim")[0]
    section.rows.append(SummaryRow(_t("Ground field"), _t("Yes") if soil else _t("No")))
    _simulation_limits(section, states, chosen, limit_found)
    return section


def _optimization(
    opt: dict, boundary: dict, *, chosen: bool, states=None, years=None, neighbours=None,
    limit_found=(),
) -> SummarySection:
    """Section 6.  ``neighbours``: the fixed BHEs of the other plants of a joint run
    (``gui_adapter.start_layout_neighbours``; None: not compared) for the start layout.
    ``limit_found``: the findings of T_min / T_max of an optimization (batch P2,
    ``gui.core.input_rules.limit_findings``): the row of a blank or unreadable value is an
    issue that blocks a new calculation; so does Optimization parameters never saved
    (the run set-up refuses both)."""
    section = SummarySection(6, _t("Optimization"))
    if not chosen:
        section.rows.append(SummaryRow(_t("Status"), _t("Not selected")))
        return section
    if not _saved(opt):
        section.rows.append(
            SummaryRow(
                _t("Status"), "—", _t("Optimization is selected, but not saved"), blocking=True
            )
        )
        section.rows.append(_soil_depth_row(states or {}))
        return section

    goal = _clean(opt.get("goal"))
    if gui_adapter.unavailable_goal(opt):
        # shown, but no run starts (the set-up would stop with the same message)
        section.rows.append(
            SummaryRow(
                _t("Optimization goal"),
                _goal_text(goal),
                _t(
                    "Not available yet: choose “System design” or “Length” in the "
                    "optimization parameters"
                ),
                blocking=True,
            )
        )
    else:
        section.rows.append(_row(_t("Optimization goal"), _goal_text(goal) if goal else None))
    states = states if states is not None else {"optimization": opt, "boundary": boundary}
    if gui_adapter.is_length_goal(opt):
        # the length run takes its count from the BHE table (plant configuration)
        count = _borehole_count((states or {}).get("config") or {})
        section.rows.append(SummaryRow(_t("Number of boreholes"), str(count) if count else "—"))
    else:
        # a system design: the count of its start layout (plant configuration)
        start_row, count = _start_layout_row(states, neighbours)
        section.rows.append(SummaryRow(_t("Number of boreholes"), str(count) if count else "—"))
        section.rows.append(start_row)
    section.rows.append(_number_row(_t("Duration"), opt.get("years"), unit=_t("years")))
    section.rows.append(_number_row(_t("Max. iterations"), gui_adapter.solver_maxiter(opt)))
    # the convergence thresholds the run uses (a blank field: the default; 0: no early stop)
    stops = gui_adapter.stop_thresholds(opt)
    for label, value in zip(
        (_t("Convergence threshold: length change"), _t("Convergence threshold: position change")),
        stops,
    ):
        shown = f"{value:g} m" if all(v > 0 for v in stops) else _t("Off")
        section.rows.append(SummaryRow(label, shown))
    states = states if states is not None else {"optimization": opt, "boundary": boundary}
    section.rows.append(_time_step_row(states, years))
    section.rows.extend(_depth_rows(opt))
    # the constraints the optimization keeps: entered in its settings (T_min / T_max are
    # needed, batch P2: blank is an issue that blocks), d_min else the template
    limits = gui_adapter.plant_limits(states, "opt")
    for label, key, unit in (
        ("T_min", "t_min", "°C"),
        ("T_max", "t_max", "°C"),
        ("d_min", "d_min", "m"),
    ):
        value = limits[key]
        suffix = _constraint_suffix(limits["source"][key])
        shown = "—" if value is None else f"{value:g} {unit}{suffix}"
        found = []
        if key in ("t_min", "t_max"):
            found = [f for f in input_rules.findings_for(limit_found, "limits." + label)
                     if f.is_error]
            if found or limits["source"][key] == "default":
                shown = "—"
        row = SummaryRow(label, shown)
        if found:
            row.issue = _join(f.short() for f in found)
            row.blocking = True
        section.rows.append(row)
        if key == "t_max":
            # batch P1 (OW-01): where T_min / T_max apply
            section.rows.extend(_reference_rows(limits.get("reference") or "outlet"))
    # a length optimization of the configured boreholes needs an area around all of them
    area = gui_adapter.optimization_soil_area(states)
    if not limits["soil"] or limits["dt_max"] is None:
        soil = _t("Not limited")
    elif area == "no_area":
        soil = _t("Not limited: no open area")
    elif area == "outside":
        soil = _t("Not limited: not all boreholes lie in the open area")
    else:
        soil = f"{limits['dt_max']:g} K{_constraint_suffix(limits['source']['dt_max'])}"
    section.rows.append(SummaryRow(_t("Soil limit at the property boundary"), soil))
    if limits["soil"]:
        section.rows.append(_soil_depth_row(states))
    compute, coarsity, pad = gui_adapter.soil_map_setting(states, "opt")
    shown = (
        _t("Yes (mesh size %1 m, buffer %2 m)")
        .replace("%1", f"{coarsity:g}")
        .replace("%2", f"{pad:g}")
        if compute
        else _t("No")
    )
    section.rows.append(SummaryRow(_t("Ground temperature map (final layout)"), shown))
    return section


def _soil_depth_rule_text(mode) -> str:
    """The caption of a depth rule of the soil limit."""
    return {
        "argmax": _t("Worst depth at each sensor"),
        "moving": _t("Middle of the current length (L/2)"),
        "start": _t("Middle of the start length"),
        "fixed": _t("Fixed depth"),
    }.get(mode, str(mode))


def _soil_depth_row(states) -> SummaryRow:
    """The depth the optimization reads the soil limit at; a plant of a project saved by an
    earlier version keeps the rule it computed with (the default then), and the row says
    so."""
    opt = (states or {}).get("optimization") or {}
    mode, source = gui_adapter.soil_depth_rule(states)
    text = _soil_depth_rule_text(mode)
    if mode == "fixed":
        depth = gui_adapter.safe_float(opt.get("soil_depth"))
        text += f" ({50.0 if depth is None else depth:g} m)"
    if source == "legacy":
        text += " — " + _t(
            "kept from a project saved by an earlier version, so its results stay the same"
        )
    elif mode != gui_adapter.DEFAULT_SOIL_DEPTH_MODE and opt.get("model") != "uniform":
        text += " — " + _t("suited to early design phases")
    return SummaryRow(_t("Depth of the soil limit"), text)


def _goal_text(key) -> str:
    """The caption of a stored optimization goal (the stored keys are German)."""
    if key == "Länge (nur Tiefe)":
        return _t("Length (depth only)")
    if key in ("Systemdesign (Lage + Tiefe)", "Reservoir (Lage, Tiefe)"):
        return _t("System design (position + depth)")
    if key == "max. Deckungsgrad":
        return _t("Max. coverage")
    if key == "Sondentyp":
        return _t("Borehole type")
    if key == "Kosten":
        return _t("Cost")
    return str(key)


def _start_layout_row(states, neighbours=None):
    """``(row, count)``: the start layout of a system design and the number of boreholes the
    run takes from it.  Every BHE of the table a pilot inside the area: not needed, whatever
    is stored.  Missing: an issue that blocks a new calculation (the run would stop
    at its set-up); outdated: a
    warning (the run starts from the table positions with new cells), or a blocking issue
    when the table is empty (the run would stop at its set-up)."""
    label = _t("Initial layout")
    config = (states or {}).get("config") or {}
    status = gui_adapter.start_layout_status(states or {}, neighbours=neighbours)
    table = _borehole_count(config)
    rows = [r for r in config.get("table_data") or [] if len(r) >= 3]
    if table and all(gui_adapter.is_pilot_row(r) for r in rows) and not geo.bhes_outside_area(
        config
    ):
        # only the length is optimized: a stored layout (fresh or outdated) is not used
        return SummaryRow(label, _t("Not needed: every BHE is a pilot borehole")), table
    if status["state"] == "missing":
        row = SummaryRow(
            label,
            "—",
            _t("No initial layout: compute it in the system configuration (Borehole field)"),
            blocking=True,
        )
        return row, 0
    mode = {
        "table": _t("CVT from the table positions"),
        "cells": _t("table positions, cells only"),
    }.get(status["mode"], _t("random start and CVT"))
    text = _t("%1 BHEs, %2").replace("%1", str(status["count"])).replace("%2", mode)
    if status["beta"] is not None:
        text += f" (β = {float(status['beta']):.3g} 1/m)"
    if status["state"] == "outdated":
        if not table:  # the run would stop at its set-up: no table positions to start from
            issue = _t(
                "Outdated (%1) and the BHE table is empty: compute the initial layout again "
                "in the system configuration (Borehole field)"
            ).replace("%1", "; ".join(status["reasons"]))
            return SummaryRow(label, text, issue, blocking=True), 0
        warning = _t(
            "Outdated (%1): the optimization starts from the table positions with new cells"
        ).replace("%1", "; ".join(status["reasons"]))
        return SummaryRow(label, text, warning=warning), table
    return SummaryRow(label, text), status["count"]


def _constraint_suffix(source) -> str:
    """The source of an optimization constraint: entered in its settings (no suffix), or
    the template (default)."""
    return "" if source == "boundary" else _source_suffix(source)


def _template_depth(key):
    """The template's ``L_min`` / ``L_max`` [m], None when it is not a number."""
    try:
        return float(str(gui_adapter.default_parameters()["constraints"][key]).split()[0])
    except (KeyError, IndexError, ValueError):
        return None


def _depth_rows(opt: dict) -> list:
    """Min. and max. depth, the bounds of the optimized length: as saved, else the
    template's (default).  The run stops at its set-up unless 0 < min < max, so an
    issue here blocks the calculation (unlike the rest of section 6)."""
    rows, values = [], []
    for label, key, con_key in (
        (_t("Min. depth"), "l_min", "L_min"),
        (_t("Max. depth"), "l_max", "L_max"),
    ):
        text = _clean(opt.get(key))
        if text:
            try:
                number = float(text.replace(",", "."))
                if math.isfinite(number):
                    text = f"{number:.12g}"  # a saved 50.0 shows as 50
            except ValueError:
                number = None
            # _number_row keeps its checks (not a number, not finite, negative)
            rows.append(_number_row(label, text, unit="m"))
            values.append(number)
        else:
            value = _template_depth(con_key)
            shown = "—" if value is None else f"{value:g} m{_source_suffix('default')}"
            rows.append(SummaryRow(label, shown))
            values.append(value)
    low, high = values
    if not any(row.issue for row in rows) and None not in values and not 0 < low < high:
        rows[0] = SummaryRow(
            rows[0].label,
            rows[0].value,
            _t("Must be greater than 0 and smaller than the max. depth"),
        )
    for row in rows:
        row.blocking = bool(row.issue)
    return rows
