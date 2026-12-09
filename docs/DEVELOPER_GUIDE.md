# OptiGeoS BHE Planning Tool: developer guide

The detailed description of the program, its folders, checks and translations (the
short overview for users is the [`README.md`](../README.md) of the repository).

A desktop tool (PySide6) for planning borehole heat exchanger (BHE) fields.
You enter the subsurface, the BHE, the system configuration on a map (borehole
positions and the property, the available area) and the heating/cooling load
profile.  The tool then

- simulates the fluid and soil temperatures over the operating years,
- optimizes the borehole length for fixed positions (goal *Length*), or the
  positions and the length together (goal *System design*),
- calculates several BHE systems of one project together in a shared ground
  (joint runs, each BHE system in its own years of the timeline),
- writes the Bericht (full technical proof in 11 chapters and annexes) and the
  Kurzbericht (3–5 pages) from one data basis, with a recommended variant, the
  variant comparison, validity conditions and report details (PDF, HTML, DOCX;
  in German or English),
  including photos and plans of the systems,
- exports the borehole positions (GeoJSON, CSV, Shapefile) in a chosen
  coordinate reference system.

The computation core is `optigeos_v2` (coupled 1D model by default; coupled 2D
and uniform flux selectable), vendored in this repository: see
[`optigeos_v2/VENDORED.md`](../optigeos_v2/VENDORED.md).

## Licence

OptiGeoS BHE Planning Tool is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by the Free
Software Foundation, either version 3 of the License, or (at your option) any later
version (GPL-3.0-or-later); see [`LICENSE`](../LICENSE).  It is distributed in the hope
that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty
of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.

*This licence is preliminary and will be reviewed; it will most likely be updated in
a future release.*

The third-party libraries, data and online services the tool uses keep their own
licences: see [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).

## Install

Python 3.13 is tested.

```
python -m pip install -r requirements.txt
```

openpyxl (>= 3.1) is required since batch T2 (import and export of .xlsx load
profiles in the demand window; old .xls files are not read: save them as
.xlsx).

python-docx (>= 1.1, tested 1.2.0; it brings lxml) is required since batch T3:
the DOCX report is rendered from the same HTML as the PDF. The report's page
numbers ("Seite n von N") need Qt WebEngine 6.10 or later (PySide6 6.10; tested
6.10.2): with an older PySide6 the PDF keeps its margins but prints no running
footer (the DOCX always has one). The optional package numba (a faster "max.
BHEs" layout) is listed as a comment in `requirements.txt`. The repository holds
about 4.7 MB of bundled web libraries and place lists (see *Third-party data and
libraries*).

### Install on Windows

For colleagues without a development set-up:

1. Unzip the program folder to a place of your choice (for example
   `Documents\OptiGeoS`).
2. Install Python 3.13 from https://www.python.org/downloads/ and tick *Add
   python.exe to PATH* in the installer.
3. Double-click `install_windows.bat` in the program folder.  It creates a
   Python environment in `.venv` next to it, installs the packages (a few
   minutes, needs the internet once) and puts an *OptiGeoS* shortcut on the
   desktop and in the Start menu.  Run it again after the folder was updated.
4. Start OptiGeoS with the *OptiGeoS* shortcut.  `start_optigeos.bat` starts it
   with a console window that shows error messages.

The program folder for colleagues is made with `python -B scripts/make_share_zip.py`:
a zip next to the repository folder with the top folder `OptiGeoS`, made from the
files tracked in git (it stops while new files are not committed).  It leaves out
every project file (`*.optigeos`: the test and reference projects stay in the
repository for the checks and the manual's pictures), `runs/`, `logs/`, `backup/`,
`notes/`, `tool requirements/` and presentations (`*.pptx`).

## Start


```
python main.py
```

A splash screen with the logo appears right after the start and closes when the
window shows (`main.show_splash`); the window modules are imported while it is
shown.

The start window opens or creates a project (`.optigeos` file).  Its table
lists the recently opened project files that still exist (empty on a new
installation).  The repository's `test/Beispielprojekt.optigeos` is the project of
the manual's pictures and of several checks (see [`test/README.md`](../test/README.md));
like the reference projects in `test/stage_checks/` it is not part of the share
package.  The settings window holds the interface
language and the text size (100, 115 or 130 % of a default that is 15 % larger
than before batch 10; a change applies at once to all open windows); the app
works in SI units with the light theme.  The menu bar has File and Help (and
Calculation in a project), without Home or Project entries: the *Start page*
button in the project overview header shows the start page while the project
stays open, and *Back to project* in the start page toolbar (shown while a
project is open) returns to the project overview.  The forms and system pages
have their own Back button.

*Help > User manual* (F1, on the start page and in the project window) opens the
user manual in the interface language in a separate window: the text of the PDF
manual (`docs/manual/pdf/user_manual_en.md` or `handbuch_de.md`) with its pictures
and numbered chapters and figures, a table of contents at the top linked to each
chapter and section, and a search field.  *Help > User manual (PDF)* opens the
same text as a PDF file (`docs/manual/OptiGeoS_User_Manual.pdf` /
`OptiGeoS_Benutzerhandbuch.pdf`).  The small *i*
icons next to the inputs of the subsurface, BHE, system configuration, demand,
simulation parameter, optimization parameter and heat pump windows explain the
input and how the calculation uses it (hover for the note, or click it).

A calculation needs, per BHE system: a load profile in *Heating / cooling
demand*, imported from a file, made from a template or typed into the monthly
table (with optional peak loads per month, see below), borehole positions for a
simulation or a length optimization, and a property (the available area) for a
system design.  The
project overview (*Summary*) lists what is missing; the calculation does not
start until it is complete.  The Summary card of the project window turns red
("Inputs to fix") while an input blocks the calculation, and the Calculation
card is then disabled; it turns amber ("Notes to check") when the summary has
notes that do not block.  A click on a system card zooms the project map to that
BHE system; the pin in the Map card header shows all BHE systems again.

The summary lists every layer (depth range, material, λ, cᵥ, groundwater,
"(library)" for a value taken from the library), the geothermal heat flux, the
pipe, grout and fluid details, the flow rate as entered and the domestic hot
water.  Each section card has an *Open* button that closes the summary and opens
that window of the system (from its system page, so Back returns there).
*Export* saves the summary as a PDF or HTML document in the report's style; it
lists the inputs and is not a project file (it cannot be opened as a project).

Plausibility warnings: values outside the typical ranges in
`data/plausibility_ranges.json` (a draft from VDI 4640 and usual practice, under
review) are marked yellow with a note in the forms (subsurface layers, grout,
fluid, flow per borehole, borehole depth, BHE distance, property distance, min. / max.
depth, loads per metre, temperature spread at the peak load) and listed as notes
in the project summary.  They never block saving or a calculation; the hard
limits are unchanged.  Loads per metre are checked for systems with a fixed
length (simulated); the spread at the peak load follows from the flow, the
borehole count and the peak ground load (including the peaks of the monthly
table).

Each system has a colour: the swatch button next to *Edit* on its panel offers
eight colours (none of them red or amber; new projects start with green, yellow
and gray as before).  The panel, the timeline bar, the project map, the live
optimization page, the results windows (a chip on each system button of *Show*,
the other systems on the results map, the curves of *All systems*), the
configuration map, the system page and the report's layout chart use it.  It is
stored at the top level of the project (`system_colors`), outside the
calculation inputs, so changing it does not mark results as outdated, and
loading a scenario keeps the current colours.

In the system configuration the drawn polygon is the property: the soil sensors
sit on its boundary, and the soil limit is checked there.  The Borehole field
section holds the *BHE distance* (d_min; a new BHE system starts at 6 m) and the
*Property distance* (blank: d_min/2).  The optimization, "Maximum in area" and
the initial layout keep both; the band closer to the boundary than that
distance is shaded on the map, and boreholes inside it are marked (a warning
under the field and in the summary, not a block).  Since batch T2 the BHE
distance is checked against the table too (see below).  Both are entered there
only; the optimization parameters do not show them.  The
configuration page keeps its buttons and inputs in a left column that scrolls on
its own, and shows a hint line only while it has something to say (explanations
are behind the *i* icons).

The fluid limits apply to the borehole outlet temperature (the fluid that flows
back to the heat pump); the soil limit applies to warming and cooling (±).  A
simulation checks the soil limit at the property boundary also without the
ground temperature map.  An optimization reads the soil limit at the worst
depth at each sensor by default (the uniform model at L/2); the other depth
rules suit early design phases.  The goals *Cost* and *Max. coverage* are not
available yet: they are greyed out, and a BHE system saved with one of them does
not start.  A new BHE system runs for 50 years on the timeline; a new project starts
every system at year 0 (0 → 50; before, system 1 started at year 20).

The soil values of the layer table (λ, cᵥ) are averaged down to a depth.  A
simulation averages over the system's borehole length.  An optimization does
not know the length beforehand: it averages down to the *Reference depth
(optimization)* of the subsurface form (blank, the default: the start length).
Below the end of the layer table the deepest layer is extended down to the
averaging depth (a note in the subsurface form, a row in the summary and the
report).  An optimized length is rounded up to whole metres before the final
check and the report (never above the max. depth; a switch in the Optimization
parameters, on by default), and the results say by how much.

Length correction (the soil and flow batch): after the optimizer and the
rounding, the final layout is checked with the final check's physics (the soil
averaged down to the trial length, the layered ground temperature and, when it
applies, the variable flow).  When a limit binds, the length moves in whole
metres, up or down, with the positions kept, to the shortest length that keeps
every limit (`S2_systemdesign`: 62 → 71 m); without a layer table that changes
with the depth and without the variable flow nothing is evaluated.  The run
notes, the results (*Length correction* "62 → 71 m"; the rounding row then reads
"Rounded up (optimizer's length)"), the live page (a dotted marker on the
length chart) and the report say what was corrected.  The final check, the
simulation of the final layout, averages the soil again at the corrected length
and now also reads the soil limit at the property boundary; a limit that only
the final check still breaks gives a warning.  *Re-optimize fully* on the page
*Optimization results* runs the optimization again with the corrected length as
the reference depth, starting from the found positions in the cells of the
first initial layout; the subsurface form is not changed, and the new result
replaces the one shown.  The button is disabled (with the reason as its
tooltip) for a run shown from a scenario, a run whose inputs changed or are not
known, a cancelled run, and while a calculation runs.

In a joint run each BHE system keeps its own soil values, averaged down to its
own depth as in a calculation of that system alone (simulated: its borehole
length; optimized: its reference depth, else its start length; final state: its
own final length); between two systems the layers down to the shallower of the
two depths are used, also for the soil sensors and the map.  Each optimized
system is corrected for its own limits; a broken hull limit, or a broken fluid
limit of a simulated system, lengthens every optimized system by the same
percentage.  The undisturbed ground temperature follows the layers in every
run: T(z) = T0 + qGEO·∫dz/λ(z), rising in each layer with qGEO / λ of that layer
(below the table with that of the deepest layer).  The subsurface form draws it
as a bent dashed line and gives the gradient per layer ("38.2 / 28.3 / 19.1
mK/m"); layered projects read up to about 0.37 K warmer than before (one λ or
qGEO 0: unchanged).

A fluid can have a freezing point (borehole window and Library; the supplied
water, MEG 25 % and MPG 25 % have one).  The results, the project summary and
the report warn when the lowest fluid temperature falls below it or comes within
1 K of it.  It is not used by the calculation.

Flow (BHE window): a volume flow per borehole or per borehole field, or a fixed
temperature spread, with separate spreads for heating and cooling (a blank
cooling spread is the heating one).  A fixed spread sizes one constant design
flow at the larger of Q_h / (c·ΔT_h) and Q_c / (c·ΔT_c) at the peak ground
loads (peaks of the monthly table included); with equal spreads that is the
flow of before.  *Variable flow* (fixed spread only, off by default) lets the
pump hold the spread in every hour, between the *Minimum flow* (10 % of the
design flow by default) and the design flow.  Hours without a ground load count
as pump off: their temperatures are shown but not checked against the limits.
It needs an hourly load profile and a 1-h step (otherwise the run keeps the
constant flow, with a note).  Simulations, the final check of an optimization
and the length correction use it; the optimizer itself keeps the constant
design flow.  A variable-flow run takes longer (the example's 10-year hourly
simulation: about 16 s instead of 5 s).  The results show the outlet min. /
max. over the hours with the pump running, the inlet min. / max. (pump
running) and a flow line; the run folder gets `flow_rate.csv`.  Every run warns
when the flow in the borehole pipes is laminar (Re per pipe below 2300; the
shipped example and most stage-check projects, 1.2 m³/h per Double-U borehole
with glycol, have Re 2126), and the BHE window shows the same note under the
flow.  The new BHE-window fields are saved only when they differ from their
defaults, so results of older projects stay current.

Projects saved by earlier versions (project version 0.1) compute as before:
when such a project is loaded, the values the old code used are written in
where nothing is stored (d_min 8 m, the soil depth L/2 of an optimization, no
soil check in a simulation whose ground temperature map was off, the old
timeline), also in its scenarios (`gui/core/project.py`,
`migrate_legacy_defaults`).  Projects saved before version 0.3 load with domestic
hot water switched off (its total and COP are kept), also in their scenarios,
because the earlier versions saved but did not use it.  A project is
saved as version 0.3.

*Heating / cooling demand* (batch T2) has two cards on the left, *Load data*
and *Conversion to ground load*, and a view on the right (*Show* building /
ground / both, *Resolution* hourly to annual, *Period* a year or the whole
simulation) that never changes the data.  *Import from file* opens an import
assistant (`gui/dialogs/demand_import_dialog.py` on
`gui/core/demand_import.py`): CSV / TXT (any common separator, decimal comma or
point) or XLSX, with guesses for the load type (building or ground load), the
resolution (hourly, daily, monthly or annual values), the years in the data, the
unit and the use of each column (heating, cooling, hot water, net load;
extraction / injection for a ground load); the import is blocked, with the
reason in red, until the data is consistent.  *From template* spreads annual
totals over the months with a load curve (its own *Building load* / *Ground
load* choice, optional peaks).  What the data is (`demand["import"]`: file,
sheet, resolution, years, load type, columns, unit, date) is shown read-only.
Data that covers 2 or more, but not all, operating years needs *Repeat the last
year* (29 February is dropped first); a longer file is cut with a message.
Profiles saved by older versions keep their values and compute as before.

The building load is converted to the ground load per value in
`gui/core/demand_model.py`: heating × (1 − 1/COP); cooling × 1 with free
cooling, × (1 + 1/EER) with a chiller or reversible heat pump, or × (1 + (1 −
s)/EER) for both with the free-cooling share s; one COP / EER or 12 monthly
values (730-h blocks); domestic hot water from the annual total (a constant
power) or from a file column, × (1 − 1/COP_DHW), added to every value of the
ground load.  A new building demand starts with free cooling; a demand without
the T2 keys keeps the conversion of before (chiller, one COP, the annual hot
water total) bit for bit.  The keys (`cooling_mode`, `free_cooling_share`,
`cop_mode`, `cop_monthly`, `eer_monthly`, `dhw_source`, `profile_dhw`, `import`)
are written only where they differ from that meaning, so older projects keep
their `inputs_key`.  A missing hot-water total, a COP below 1, an EER of 0 or
less or a hot-water column that does not fit the profile stops the run with a
set-up message (and blocks in the summary).  *Export ▾* writes the table at the
shown resolution and period (CSV German or English, XLSX with the sheets "Load
profile", "Monthly values" and "Settings") and the chart (PNG, SVG, PDF)
(`gui/core/demand_export.py`); an export can be imported again.

A template (residential building, office building, school, or your own curve
from the Library) gives 12 monthly energies, calculated in monthly steps.
Heating and cooling may fall in the same month: they are kept apart, and the
ground load of that month is the ground load of the heating minus that of the
cooling.  Its optional fields *Heating peak* / *Cooling peak* [kW] and
*Duration* [h] (default 6 h) set that peak in every month with energy of that
type, at the end of the month; months where the peak breaks a rule are listed
and left out.

The monthly table under the demand chart (the *Table* button shows or hides
it) gives per month and for heating and cooling: the energy [MWh], the peak
[kW], its duration [h] (1–729, default 6 h), its position (end, middle or start
of the month, default end) and the calculated base load (energy − peak ×
duration) / (730 h − duration).  Without a profile the energies can be typed in
(a monthly profile for one year); the energies of a one-year monthly profile
can be edited; with hourly or daily data the table is read-only and shows each
month's energy and highest power.  The energy of its *Year* row can be typed to
scale the twelve months of that type.  The peaks (`monthly_peaks` in the
demand, written only when a peak is set) apply to every year of a monthly
profile.  The calculation keeps its monthly steps and adds each peak as a short
pulse on top, keeping the month's energy; heating and cooling peaks are
calculated separately, and the other load type pauses during a peak (the
EED/GHEtool net rule; domestic hot water keeps running).  The reported min. /
max. outlet temperatures, the limit checks and the optimizations include the
outlet at every peak; the results also give the range with the monthly mean
loads and mark the peaks in the fluid charts.  A peak below the monthly mean,
with peak × duration above the month's energy, without energy, or with an
invalid duration or position blocks the run (summary row, red demand card).
Method and limits: `docs/manual/pdf/user_manual_en.md` sections 7.5 and 7.6 and
`optigeos_v2/DEVELOPER_NOTES.md`.

*Save* in the results windows (simulation and optimization) opens a dialog:
save the results shown as a new scenario, or overwrite a saved one
(its name stays); the window stays open.  Every chart (results, live
optimization, demand) has the same tools: reset view (or double-click the
chart), pan, zoom to a rectangle, zoom in / out, crop (drag a rectangle; the
chart keeps showing only that part until Reset view) and save as PNG, SVG or
PDF (the chart as shown, so a cropped chart is saved cropped).  The mouse wheel over a chart
zooms around the pointer; outside the plot area it scrolls the page.  The
subsurface window shows its profile editor only (no chart tab).

While an optimization runs, the live optimization page shows a turning circle
with "Optimization is running…" instead of the set-up notes; the notes are
behind *Notes (n)*, and the outcome and the run's notes show when the run ends.
The progress window of a simulation shows the stage only.  The windows have no
*Open log* button and no *Help > Open log folder* entry any more: the run logs
are still written for support (see "Where the app writes").

Results windows:

- Two pages with two names (decision 14, WF-06e; merging them is open): *Simulation
  results* opens right after a simulation (key figures, permit test, curves, saved
  scenarios); the *Results* card opens *Results and borehole layout* (borehole
  layout, fluid temperature, thermal model), titled *Optimization results* for a
  run with an optimization.  The card's tool tip names the page it opens.
- A joint run has one system selection in both results windows, *Show*: *All
  systems* (a block per system with its key figures and limit marks, then the
  values of all systems together, such as the soil ΔT on the hull; the permit
  test checks every system; every system in its colour in the charts and maps)
  or one system (its own figures, its permit test and its curves; the other
  systems' boreholes pale on the maps).  It starts on *All systems* and is
  hidden for a single system.
- The fluid temperature charts have a choice of the temperatures (mean, borehole
  inlet = heat pump outlet, borehole outlet = heat pump inlet).
- The ground temperature map names its section depth (z, by default L/2, the
  mean L/2 for a joint run), also in the report caption.  *Recompute map* draws
  the map of the run's final state at another depth, buffer or mesh (one system,
  an optimization's final layout or a joint run; display only: the run, its
  saved map and the report are not changed, and the map is gone when the window
  closes).  It needs the run's inputs (a calculation of this session or a saved
  scenario); the uniform model only allows L/2.
- The *Results of* drop-down of *Results and borehole layout* shows the results
  saved with a scenario instead of the current ones, without loading its inputs.
- The borehole markers are semi-transparent and scale with the zoom; a click
  highlights a borehole (on the ground chart also with its map temperature).
- *Export* on *Results and borehole layout* writes the borehole positions of the
  system shown, and of every system of a joint run.  You choose the coordinate
  reference system (WGS 84, EPSG 4326; ETRS89 / UTM 32N or 33N, EPSG 25832 /
  25833; DHDN / Gauss-Krüger zone 3 or 4, EPSG 31467 / 31468; the default is the
  UTM zone of the site) and the format: GeoJSON (with its `crs` member), CSV or
  Shapefile (with `.prj`).  Each borehole has its name, system, length, pilot
  flag, the local X/Y of the system configuration table, latitude / longitude
  and the coordinates in the chosen system; the file name and the message name
  the system.  The live optimization page exports the same way.  DHDN is
  converted without the BeTA2007 grid (about 1 m absolute).
- A GIS file imported in the system configuration (area or BHE points) whose
  coordinates are metres without a coordinate reference system (no `.prj`, or a
  GeoJSON without a `crs` member) asks for its system; the default, placing it
  at the project location, is the earlier behaviour.  A message says how the
  coordinates were read.  The BHE import also reads a lowercase `name` column,
  so an exported file imports back with its names.

The joint-run ground temperature map holds up to 10 000 points (2 500 before
batch 12; since batch P2 the rings around the boreholes and the grid between them
together); it feeds no limit check.

Report (batch T2): the report window writes two documents from one data basis
(`gui/core/report_facts.py` computes every number once,
`gui/core/report_document.py` writes either document): the *Report* (Bericht,
11 chapters and annexes after the outline agreed with the project partners) and
the *Short report* (Kurzbericht, 5 blocks and the release, 3–5 pages).  Both
state the result first.  *Recommended variant* chooses the run the report
recommends (current results or a scenario's stored run); the other runs form the
variant comparison.  *Report details…* holds what the program cannot know
(company, version, status, people, task, scope, documents, site, geology, origin
of the building data, reason for the variants, recommendation, extra validity
conditions, open points); empty texts are marked gaps in a draft.  *Chapters* is
a tree of the outline (`gui/core/report_outline.py`; required parts locked).
Document, parts, recommended variant and details are saved in
`project["report"]` (old `template` / `sections` keys are kept and ignored).
The report stays German with decimal commas (chart labels follow the interface
language); its charts are drawn at their size on the A4 page (200 dpi), with
new figures for the site plan, the monthly ground energies, the geological
profile, the BHE cross section and the calculation chain.  With peaks of the
monthly table it lists the monthly values with the peaks and the outlet
temperature at the peaks for the first and the last operating year.

Photos and plans: the *Image documentation* card of a system page opens a photo
manager (PNG, JPG, and PDF plans one page at a time while QtPdf is available)
with captions and an order (buttons or drag and drop).  Images are reduced to
1600 px on the longest side (JPEG quality 85, PNG when smaller) and stored
inside the project file (`project["photos"]`, written with *Save project*); they
are no calculation input and are not stored in scenarios or run logs.
The report's annex "Fotodokumentation und Pläne" shows them when a system has
some.

Batch T2 (the owner's test comments and the report outline):

- Project details are changed only in the project window (pencil icon); every
  other window shows them read-only (info icon).  The project location is chosen
  on a map: place search (Nominatim) and a draggable pin in a "Project location"
  window, with the projected coordinates of the pin; a warning when the BHE
  systems lie more than 10 km from the location.  The maps of the BHE systems
  open at the project location or at the neighbouring systems and show them.
- The page is now called "System configuration" (German "Anlagenkonfiguration"),
  every visible English text says "BHE system", and it has *BHE distance*,
  *Property distance* and *Initial layout for optimization*: the BHE distance and
  the property distance are checked against the BHE table (marks on the map and
  in the table, a message on change, the system page card and the summary warn;
  never blocking; the checks allow 0.5 % of the distance for the map frame).
- The button at the bottom right of the status bar shows the most recent
  calculation ("Optimization running – show" / "Optimization finished – show" /
  "Simulation finished – show"); a simulation asks before it cancels a running
  optimization.
- The BHE window and the Simulation / Optimization parameters reflow into 1, 2
  or 3 columns by the window width; the explanations of the fields are (i)
  notes (also the T-Log and the averaging depths in the Subsurface window);
  "Max. depth" in the Optimization parameters.
- Pipe distance with its definition (centre or clear distance, of opposite or
  adjacent pipes; `gui/core/pipe_spacing.py`), converted once to the core's
  meaning; projects without a definition keep the meaning of before.  The
  summary prints it, and an impossible BHE geometry stops the calculation with a
  message in the user's terms.
- Demand window: import assistant, template dialog, building → ground
  conversion with free cooling, chiller or both, monthly COP / EER and hot water
  from a file column, a view that never changes the data, export of table and
  chart (see above).  The summary shows the data source, cooling type, COP,
  hot-water source and the year-1 ground load.
- Ground temperature maps: both results windows draw the same centred map with
  the available areas, a colour bar and a muted OpenStreetMap background (switch
  "Background map", tiles cached on disk in `tile_cache` of the user data
  folder, also offline for maps seen before).
- Report: Bericht and Kurzbericht (see above).
- Calculation results of existing projects and the stage checks are unchanged:
  absent demand and pipe keys keep their old meaning.

Batch T3 (the owner's test of T2, his answers and the approved research
recommendations):

- **Maps and place search without internet**: the web maps load Leaflet,
  folium's other libraries and Leaflet-Geoman from `gui/resources/web/` instead
  of CDNs and share one persistent browser profile with a 100 MB disk cache
  (`web_profile`, `web_cache` in the user data folder), so the tiles seen in the
  last days show offline (OpenStreetMap's `stale-while-revalidate`; no download
  for offline use, as the tile policy requires). The Project location window
  suggests towns and postal codes of Germany, Austria and Switzerland while you
  type (offline list from GeoNames, `data/places/`, no network request) and uses
  that list when Nominatim cannot be reached.  Fixed: the app froze after *Use
  this location* (the location window now gets its own native window before its
  map loads).
- **Report**: one A4 page geometry (margins 18/16/20/16 mm); the preview is the
  printed PDF (QtPdf, page by page with margins and page numbers; saving a PDF
  writes the preview's bytes); every table fits the page (smaller font steps,
  fitted column widths, row breaks); the DOCX is rendered from the same HTML
  (figures, photos, captions, boxes, footer with page numbers). The report is
  written in German or English, chosen per project (texts, tables, chart labels,
  numbers; `gui/core/report_lang.py`); for a joint calculation the BHE systems
  reported in full are chosen in the report window (the others are named as
  neighbouring systems with their key data); the groundwater velocity is
  labelled as the heat-transport velocity v (with the Darcy velocity q when it
  was entered); the variant table has one column per variant.  Report details
  open centred over the window and scroll on small screens.
- **Optimization page**: the charts start at iteration 0 (the initial layout);
  the final check in a grey band; no line for a simulated system's soil; a short
  result card with *Details and notes*. The Simulation results' right panel is
  no longer cut (wrapping tick boxes, width follows the text size); peak
  warnings of coarse joint steps in both results windows.
- **Questions before something is lost**: forms ask before unsaved changes are
  lost (Save · Discard · Cancel); closing the app or the project and opening
  another project ask when the project or the last results are not saved;
  starting a calculation while another runs asks before it stops it.  German
  standard buttons (`qtbase_de.qm`).
- **Simulation cancel** stops a simulation within about a second at the core's
  cancel points (`optigeos_v2/cancel.py`) and shows no result.
- **Text size changes at once** (Settings > Save), no restart.  Short and narrow
  windows: the overview keeps its header and action buttons in view, the start
  page is compact on short windows, the Scenarios page puts its buttons in two
  rows, the parameter forms, the BHE window's spread labels and the System
  configuration fit smaller screens.
- **Groundwater**: the Subsurface window converts a Darcy velocity q into the
  heat-transport velocity v (v = q · ρc of water / ρc of the ground; v stays the
  stored model value). The heat pump library button is hidden until a library
  exists.
- **Data**: run notes are stored language-neutral (they show in the language of
  the program, also for results saved earlier, in the report's language in the
  report, and in English in run folders and run logs); run-folder GeoJSON and
  npz files carry their CRS; project files store paths of files in the project
  folder relative to it (the example project too); `data/settings.json` equals
  the defaults (English, Garching); the demand export writes XLSX with an own
  small writer (`gui/core/xlsx_writer.py`: 50 years of hourly values in about 4
  s instead of about 50 s).
- **Calculation**: peak pulses at their true window times on coarse joint steps,
  with a warning for start-of-month peaks; speed-ups of the length correction
  (about 20 s → 2–3 s on `S3_multi_systemdesign`), the coupled-1D length search,
  the "moving depth" soil mode (`S2_systemdesign` about 175 s → 30–43 s), the
  per-sensor worst-depth search, coupled 2D with many BHEs, the ground
  temperature map in chunks of points and the initial layout (speed-up F).
  Results of stored projects and the stage checks are unchanged (round-off of
  the optimizer path only; `optigeos_v2/VENDORED.md`).

Batch P2 (the owner's decisions on the partners' feedback of batch P1):

- **Groundwater only in the aquifer layers** (decision 6): the calculation scales
  the velocity to the layers marked as aquifer, v_eff = v · h_aq / L at the
  averaging depth, and again at the final length (final check, length
  correction); a joint run uses the smallest v_eff of its systems.  Groundwater
  on, v not 0 and no layer marked blocks the calculation.  The test projects have
  every layer marked, so their results are unchanged.
- **Required inputs** (decision 17a extended): the run set-up itself refuses a
  Subsurface or BHE window that was never saved and, for an optimization,
  Optimization parameters that were never saved; a blank T_min / T_max blocks
  instead of taking 0 / 38 °C.
- Ground temperature maps are refined around the boreholes: rings of points from
  the borehole wall outwards (16 per ring, denser near the wall) and the grid of
  the mesh size between them, drawn through triangles.  Only the map and its
  largest value change; the soil limits read the sensors as before.  Maps of
  stored scenarios load and draw as before; `S1_simulation` / `S5_monthly_peaks`
  soil_dT_max_K move by +0.021 / +0.017 K.
- **Recovery copy** (decision 15): every 5 minutes and before each calculation
  while the project has unsaved changes, offered at the next start after a crash
  (see "Where the app writes").
- **One manual source** (decision 13): the manual window and the PDF show the
  same Markdown text (see *Help > User manual* above).
- The monthly table's peak header with hot water reads "Peak + hot water [kW]"
  (the full name in its tooltip); the share package leaves out the test projects
  (see "Install on Windows").

## Folders


| Folder | Content |
|---|---|
| `main.py` | Entry point |
| `gui/` | PySide6 GUI: `windows/`, `dialogs/`, `widgets/`, `core/` (GUI state → run configuration in `core/gui_adapter.py`, project summary, reports, settings), `resources/`, `style/` |
| `backend/` | Service layer between the GUI and the core (configs, simulation / optimization / joint-run services, run folders, run logs); see [`backend/README.md`](../backend/README.md) |
| `optigeos_v2/` | Vendored computation core (models, optimizer) |
| `database/` | SQLite store for settings and the user's own library entries (ground materials, grouts, fluids, BHE types, load templates); the soil materials (`materials_seed.py`) and load templates (`load_templates.py`) supplied with the program |
| `data/` | Default parameter template (`default_parameters.yaml`), BHE catalogue supplied with the program (`bhe_database.json`: BHE types, grouts, fluids with freezing points; never written by the app), typical ranges of the plausibility warnings (`plausibility_ranges.json`, read once per session), first-start settings (`settings.json`) |
| `translations/` | Qt translations (`app_de.ts` → `app_de.qm`); `scripts/translations.py` maintains them |
| `docs/` | User manual: one Markdown source per language with its pictures (`docs/manual/pdf/user_manual_en.md`, `handbuch_de.md`, `img/`), shown by Help > User manual and built into the PDFs `docs/manual/OptiGeoS_User_Manual.pdf` / `OptiGeoS_Benutzerhandbuch.pdf` (Help > User manual (PDF)) by `scripts/manual/build_pdf.py`; an installable build must ship `docs/manual/` with `pdf/` next to `data/` and `translations/` |
| `test/` | Example data (load profiles, GeoJSON, layers, T-log) and the checks; the test project `Beispielprojekt.optigeos` and, in `test/stage_checks/`, the reference projects and the check script (project files are not in the share package) |
| `tool requirements/` | Requirement documents and the manual of the original tool |

## Where the app writes

| What | Where | Override |
|---|---|---|
| Settings and your own library entries: ground materials, grouts, fluids, BHE types and load templates (SQLite `optigeos.sqlite`) | `%LOCALAPPDATA%\OptiGeoS\` (Linux/macOS: `~/.local/share/OptiGeoS/`) | `OPTIGEOS_DATA_DIR` |
| Run logs, one per calculation, plus `app_<date>.log` | `logs/` in the app folder; `%LOCALAPPDATA%\OptiGeoS\logs` when the app folder is not writable | `OPTIGEOS_LOG_DIR` |
| Browser profile of the web maps: tile cache (up to 100 MB) and browser storage | `web_cache\` and `web_profile\` in the user data folder (both can be deleted at any time) | `OPTIGEOS_DATA_DIR` |
| Recovery copies of projects with unsaved changes (every 5 minutes and before each calculation; deleted after a normal save or close, offered at the next start after a crash) | `recovery\` in the user data folder | `OPTIGEOS_DATA_DIR` |
| Run folders: inputs, outputs and manifest of every run, joint runs included (see [`backend/README.md`](../backend/README.md)) | `runs/` in the app folder; `%LOCALAPPDATA%\OptiGeoS\runs` when the app folder is not writable (when neither is, runs compute without a run folder) | – |

On the very first start (empty settings table) the settings are seeded from
`data/settings.json`, a copy of some of the defaults (`gui/core/settings.py`,
`DEFAULTS`) that a deployment may edit (default language English, default map
location Garching 48.262 / 11.668; existing settings stores are not changed).  Logs older than 30 days are deleted at app start (the
newest 20 are kept).  Every log embeds the project as it was at the start of
the run; recover it with

```
python -m backend.io.run_log extract LOGFILE OUT.optigeos
```

The soil material library is the materials supplied with the program (the same
on every computer, they cannot be replaced) plus your own materials, which are
kept on this computer only.  A project stores λ and cᵥ of every layer (written
when the subsurface form or the project is saved), so it computes the same
wherever it is opened.  A layer of an older project without stored values takes
them from the library, with a run note; a layer that has neither stored values
nor a library entry stops the run with a set-up message.  Since batch 11 the
supplied "Luft" has cᵥ 0.0012 MJ/(m³·K) (it was rounded to 0.0) and "Kunststoff
(PE)" has cᵥ 1.8 MJ/(m³·K) (it had none); layers that stored the old values keep
them.

The *Library* window (File > Library…, or the library icon in the toolbar of
the start page and the project window) shows the lists of ground materials,
grouts, fluids, BHE types and load templates.  The entries supplied with the
program (`data/bhe_database.json`, `database/materials_seed.py`,
`database/load_templates.py`) come with every installation and can only be
viewed.  Your own entries can be added, edited and deleted there; they are
kept in the per-user SQLite file on this computer only, and the program folder
is never written.  An own entry cannot take the name of a supplied one; saving
under the name of one of your own entries asks before it replaces it.  The
borehole, subsurface and demand windows read the same lists; the borehole
window's "Save to the database" buttons add its BHE type, grout or fluid to your
own entries (grouts and fluids checked against the same limits as in the
Library).  The Library
button is locked while a borehole, subsurface or demand form is shown, so a
form never works with a list that changed under it.  A project stores the
names and values it was saved with, and shows those names when it is opened
again.

### Third-party data and libraries

All third-party components and their licences: [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).

- `gui/resources/web/`: Leaflet 1.9.3 (BSD-2-Clause), jQuery 3.7.1 (MIT),
  Bootstrap 5.2.2 (MIT, with Popper), Leaflet.awesome-markers 2.0.2 (MIT), Font
  Awesome Free 6.2.0 (icons CC BY 4.0, fonts SIL OFL 1.1, code MIT), folium
  0.20.0's `leaflet.awesome.rotate.css` (MIT), Leaflet-Geoman Free 2.17.0 (MIT):
  unchanged copies, each with its licence; `gui/resources/web/NOTICE.txt` lists
  sources and copyright lines.  `python scripts/fetch_web_assets.py` downloads
  them again and checks the SHA-256 (`--check` verifies the folder).
- `data/places/`: towns and postal codes of DE/AT/CH made from GeoNames
  (https://www.geonames.org), licensed CC BY 4.0; `data/places/NOTICE.txt` names
  the sources and the changes made.  `python scripts/build_places.py` rebuilds
  them (about 20 MB download, 20 s).
- Map tiles: © OpenStreetMap contributors (ODbL), shown in every map; not
  bundled.

## Checks


The stage checks run the reference projects headless through the same code as
the app and compare the key numbers with `test/stage_checks/expected.json`
(the full set takes about 20 minutes):

```
python test/stage_checks/run_checks.py              # all projects
python test/stage_checks/run_checks.py S2_length    # one project
```

See [`test/stage_checks/README.md`](../test/stage_checks/README.md).  The checks
of single parts are in `test/checks/` (listed in [`test/README.md`](../test/README.md));
the soil and flow batch added `multipop_soil_pairs_check.py`,
`flow_mode_check.py`, `length_correction_check.py` and `system_soil_check.py`;
batch T2 added `location_check.py`, `chrome_check.py` (`--final` for the wording
and the translations), `pipe_spacing_check.py`, `demand_model_check.py`,
`soil_map_view_check.py`, `adapter_t2_check.py`, `bhe_distance_check.py`,
`form_layout_check.py` and `report_check.py`; batch T3 added
`core_grad_check.py`, `core_speed_check.py`, `data_hygiene_check.py`,
`ui_base_check.py`, `report_output_check.py`, `backend_t3_check.py`,
`app_shell_check.py` and `opt_page_check.py` and extended `location_check.py`
(`--native [--offline]`), `form_layout_check.py` and `report_check.py`; batch P2
added `aquifer_velocity_check.py` (groundwater only in the aquifer layers),
`soil_map_rings_check.py` (the soil map refined around the boreholes),
`recovery_check.py` (the recovery copy), `required_inputs_check.py` (never-saved
windows and blank T_min / T_max) and
`manual_source_check.py` (one manual source: the window and the PDF read the same
Markdown, pictures fit the window, contents and figure links, merged facts; about
15 s).

## Code checks (developers)

`scripts/code_review.py` runs black (`--check`), flake8, pylint and bandit on
`main.py` and `gui/` with the settings in `pyproject.toml` and `.flake8`; it
changes no files.  The tools are not needed to run the app:

```
python -m pip install -r requirements-dev.txt
python scripts/code_review.py
```

`python -m black main.py gui` formats the files.

Without pylint, `python scripts/lint_subset.py [paths...]` (default `main.py
gui`; exit 0 = clean; `--json FILE` writes the findings) checks an agreed subset
of pylint's messages (`scripts/code_review.py` says so).

## Translations

UI texts are written in English in the source (`self.tr(...)`, `bind(...)`,
`QCoreApplication.translate("Context", "...")` in `gui/dialogs`, `gui/windows`,
`gui/widgets` and a few `gui/core` modules).  The set-up messages and notes of
the calculation are translated the same way: `_tr("...")` in
`gui/core/gui_adapter.py` (context `GuiAdapter`) and `ui_text("...")` in
`backend/` (context `Backend`, `backend/i18n.py`; the app sets the hook, scripts
get English).  Pass a literal template and fill it afterwards:
`ui_text("{n} boreholes").format(n=5)`.  After changing texts:

```
python scripts/translations.py update     # collect the texts into translations/*.ts
# fill the new <translation> entries in translations/app_de.ts
python scripts/translations.py release    # build translations/app_de.qm
```

`pyside6-lupdate` stops with an access violation (exit code 3221225477) on a
single string literal longer than 64 KB, so keep long literals (such as the map
JavaScript in `gui/dialogs/config_dialog.py`) in pieces below that.

The report's texts are not Qt texts: they are `T("Deutsch", "English")` pairs of
`gui/core/report_lang.py` (`gui/core/report_document.py`, `report_facts.py`,
`report_builder.py`, `report_outline.py`, `report_details.py`), written in the
report language chosen per project.  Run notes are language-neutral
(`backend.i18n.UiText`): make them with `ui_text` / `_tr` / `as_ui_text` and
join them with `ui_join`, so a stored note can be shown in any language
(`gui.core.i18n.note_text`).

A `gui/core` module with texts must be listed in `source_files()` of
`scripts/translations.py` (since batch 12 also `crs.py`, `position_export.py`,
`summary_export.py` and `photos.py`; since batch T2 `pipe_spacing.py`,
`demand_model.py`, `demand_import.py`, `demand_export.py`, `report_outline.py`
and `report_document.py`; since batch T3 `report_print.py`); its translate helper passes the context as a string
literal, and every `tr` / `translate` / `bind` / `QT_TRANSLATE_NOOP` call stays
on one line (lupdate and the script read one line).  The user manual is not translated through the `.ts` files:
keep `docs/manual/pdf/handbuch_de.md` and `user_manual_en.md` in step and update
both when the behaviour changes.  The manual window shows them directly
(`gui/core/manual_markup.py`); `python -B scripts/manual/build_pdf.py de` / `en`
rebuilds the PDFs.  In the English file no wrapped line may start with `- `,
`N. `, `|`, `>` or `#` (it would start a list, table, box or heading).

## Known issues

Open problems are tracked in the issues of the repository.
