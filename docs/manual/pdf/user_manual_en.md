---
title: OptiGeoS – User manual
subtitle: Planning borehole heat exchanger fields
version: December 2026
---

# Introduction

## What OptiGeoS calculates

OptiGeoS plans fields of borehole heat exchangers (BHE). A project holds up to three BHE
systems on one site. For each system you enter what the ground is like, which borehole heat
exchanger is used, where the boreholes are and how much heat the building takes from the
ground or puts into it. OptiGeoS then answers one of two questions:

- **Simulation**: do the boreholes as entered keep the temperature limits over the operating
  years? OptiGeoS calculates the fluid temperature in the boreholes (by default hour by hour)
  and the change of the ground temperature around them, and compares both with the limits.
- **Optimization**: what is the shortest total borehole length that keeps the limits?
  OptiGeoS finds the borehole length for fixed positions (**Length (depth only)**), or the
  positions and the length together (**System design (position + depth)**).

All active systems of a project are calculated together in one shared ground (a joint run),
so each system sees the heat of its neighbours. The results show the fluid temperatures, the
ground temperature change at the property boundary and whether the permit criteria are met;
the report writes them up as a technical proof.

> **Note:** How the calculation works, in short. The fluid in the boreholes and the ground
> around them are calculated together (a coupled model): the heat that each borehole exchanges
> with the ground follows from the fluid temperature along its depth, and the boreholes
> influence each other. **Coupled 1D (recommended)** lets the heat load vary with depth, with
> one depth profile for all boreholes. **Coupled 2D** also lets it vary from borehole to
> borehole (more accurate in dense fields, slower). **Uniform heat flux** puts the same load
> at every depth and in every borehole; it is kept for comparison. Groundwater flow carries
> heat downstream.

> **Note:** How the optimization works, in short. The optimizer changes the length (and, for a
> system design, the positions) step by step. Each step, called an iteration, simulates the
> field and checks the limits. It stops when the changes become smaller than the convergence
> thresholds or when the maximum number of iterations is reached. The length is then rounded
> up to whole metres, corrected for the layered ground if needed, and simulated once more as a
> final check.

**The workflow at a glance:**

1. Create or open a project on the start page (chapter 2).
2. On the project overview, tick **Active** for each BHE system and choose **Simulation** or
   **Optimization** (chapter 3).
3. Enter the inputs of each system: Subsurface (chapter 5), BHE (chapter 6), System
   configuration (chapter 4), Heating / cooling demand (chapter 7), and the Simulation
   parameters or the Optimization parameters (chapters 8 and 9).
4. Check the inputs in the **Summary** (chapter 10).
5. Start the **Calculation** (chapter 11) and look at the **Results** (chapter 12).
6. Write the **Report** (chapter 13) and save the project.

> **Warning:** Limits of the model. The ground is treated as one homogeneous medium whose
> properties are averaged over the layers. Groundwater flow acts only in the layers marked as
> aquifer: the calculation scales the velocity to v_eff = v · h_aq / L (h_aq: the marked
> thickness down to the averaging depth L). A measured temperature log is shown for
> comparison only. All boreholes of one system have the same type and the
> same length. The appendix lists all model limits.

## Installation

OptiGeoS runs on Windows with Python 3.13.

1. Unzip the program folder to a place of your choice, for example `Documents\OptiGeoS`.
2. Install Python 3.13 from python.org and tick **Add python.exe to PATH** in the installer.
3. Double-click `install_windows.bat` in the program folder. It creates a Python environment
   in the folder `.venv` next to it, installs the packages (a few minutes; it needs the
   internet once) and puts an **OptiGeoS** shortcut on the desktop and in the Start menu.
4. Run `install_windows.bat` again after the program folder was updated.

## Starting OptiGeoS

Start OptiGeoS with the **OptiGeoS** shortcut. A small window with the logo is shown while the
program starts; then the start page opens (chapter 2). `start_optigeos.bat` in the program
folder starts OptiGeoS with a console window that shows error messages; use it when the
program does not start.

## Help in the program

- Many fields have a small **i** next to them: hover over it, or click it, for a short note
  on that field.
- **Help > User manual** (F1) shows the manual inside the program.
- **Help > User manual (PDF)** opens this manual as a PDF file, to read or print (@fig-help).
- **Help > About OptiGeoS** shows the contact and the licence (GPL-3.0-or-later, preliminary).

![The Help menu: (1) User manual (PDF) opens this manual as a PDF file.](img/en/38_help_menu.png){width=55%}{#fig-help}

The pictures in this manual show a project with three BHE systems on a research campus near
Garching.

## Authors, funding and citation

OptiGeoS is developed by the OptiGeoS project team: Smajil Halilovic, Oliver Heinzel, Syed
Bilal Haider, Petr Novak, Konstanze Zschoke, Mona Ribbers, Lena Frühschütz, Muhammad Asad, Kai
Zosseder, Moke Rao, Thomas Hamacher and Michael Ulbrich (Technical University of Munich,
geoENERGIE Konzept GmbH, BauGrund Süd ErdEnergie Management GmbH).

It was developed within the joint research project OptiGeoS – Optimization of Closed-Loop
Shallow Geothermal Systems, funded by the German Federal Ministry for Economic Affairs and
Energy (BMWE) on the basis of a decision by the German Bundestag (grant number 03EE4053).

If you use OptiGeoS in a publication, please cite: Heinzel, O., Halilovic, S., Hamacher, T., &
Ulbrich, M. (2026). Fast gradient-based framework for spatial and length optimization of
geothermal borehole fields. arXiv:2611.30496, and the software (see "How to cite" at
github.com/SHalilovic/OptiGeoS-Tool).

# The start page

The start page creates a new project or opens an existing one. It opens when OptiGeoS starts
(@fig-start).

![The start page: (1) New project; (2) Open project, to open a project file; (3) Recent projects, the project files opened before.](img/en/01_start_page.png){#fig-start}

The toolbar at the top right holds the **Library** (list icon, chapter 14) and the
**Settings** (gear icon, chapter 14). The menu **File** holds **New Project**, **Open
Project…**, **Library…** and **Quit**. In a project, **File** holds **Save Project**,
**Save As…** and **Scenarios** instead of **New Project**, the menu **Calculation** holds
**Start calculation**, **Results** and **Report**, and **Help** holds **User manual**,
**User manual (PDF)** and **About OptiGeoS**. On a short window the start page becomes more
compact, so it fits without scrolling.

## Create a new project

1. Click **New project** (1 in @fig-start), or File > New Project (Ctrl+N).
2. Enter the **Project name** (1 in @fig-new). It is required (red asterisk).
3. Enter the **Project number**, the **Customer** and the **Address** if you have them. The
   report prints them.
4. Enter the project location: **Latitude** and **Longitude** (2) in decimal degrees
   (WGS 84), or click **Choose on map…** (3, section 2.2).
5. Add a **Project description** if you want.
6. Click **Create project**. The project overview opens (chapter 3).
7. Save the project with **Save project** or Ctrl+S. The first save asks for a file name.

![The window New project: (1) Project name (required); (2) Latitude and longitude (WGS 84, decimal degrees); (3) Choose on map… opens the map.](img/en/02_new_project.png){width=45%}{#fig-new}

> **Tip:** The project location decides where the maps open, and the X / Y coordinates of the
> BHE table are measured from it. Moving it later does not move any area or borehole. You can
> change it at any time under **Project details** on the project overview.

## Choose the project location on the map

1. Type a place, a postal code or an address into the search field (1 in @fig-location) and
   press Enter or click **Search**. Suggestions appear while you type; click one to take it.
2. Click on the map, or drag the pin (2), to the exact spot. **Latitude** and **Longitude**
   follow the pin. The line below them gives the pin in projected coordinates (ETRS89 / UTM).
3. Click **Use this location** (3).

![The window Project location: (1) search for a place; (2) the pin, set by a click or by dragging it; (3) Use this location takes the pin.](img/en/34_project_location.png){width=55%}{#fig-location}

> **Note:** The search uses the OpenStreetMap service Nominatim and sends only the text you
> type. Without an internet connection the search uses an offline list of the towns and
> postal codes of Germany, Austria and Switzerland, and the map shows the map tiles seen in
> the last days. Latitude and longitude can always be typed.

When the project already has BHE systems, the map draws them dashed, and **To the BHE
systems** puts the pin in the middle of their areas. Offline, the status line says "The search
service is not available. From the offline list: …"; when several towns have the name, a list
lets you choose one. Where the map has no tiles, a line under the map says so. **Project
details** on the project overview has the same **Choose on map…** button; an orange line says
when the areas of the BHE systems lie more than 10 km from the project location.

## Open a project

- **Open project** (2 in @fig-start), or File > Open Project… (Ctrl+O): choose a project file
  (`.optigeos`).
- **Recent projects** (3): the project files you opened before. Type into **Search
  projects…** to filter the list, and click **Open** in a row. The row of the project that is
  open shows **Show**: it returns to that project without reading the file again.
- A file that cannot be read stays in the list, greyed; its tool tip gives the reason.

When a project is open and has changes that are not saved, OptiGeoS asks first ("Project not
saved"). When the new file cannot be read, a message says why and the open project stays open.
The reasons: the file is missing, may not be read, is damaged or is not an OptiGeoS project; a
GeoJSON file is imported in the System configuration instead. A file saved with Notepad (UTF-8
with BOM) opens. A project saved by a newer version opens with a note: inputs this version does
not know are not shown and are lost when you save the project here.

# The project overview

The project overview is the main page of a project. From here you edit the BHE systems, check
the inputs, start the calculation and open the results and the report (@fig-overview).

![The project overview: (1) BHE systems, one card per system; (2) Active, Simulation and Optimization; (3) the map, the pin button shows all systems; (4) Simulation period, the start and end year of each system; (5) Summary, to check the inputs; (6) Calculation, to start it; (7) Results; (8) Report.](img/en/03_project_overview.png){#fig-overview}

## The parts of the overview

- **Header**: **Start page** (the project stays open; **Back to project** returns),
  **Project details** (name, customer, address, location and description), **Save project**
  and **Scenarios** (section 12.6).
- **BHE systems** (1): one card per system with the boxes **Active**, **Simulation**,
  **Optimization** and **Sensitivity analysis** (not available yet), the menu button **⋯**, a
  colour button and the pencil button **Edit**. The colour is used on the maps, in the charts
  and in the report.
- **Map** (3): the systems on the background map. A click on a system card zooms to that
  system; the pin button at the top right of the map shows all systems again.
- **Simulation period** (4): the timeline with the start and end year of each system. Years
  are counted from 0; a new project runs every system from year 0 to 50. Type the years into
  the boxes above the bars.
- **Footer**: **Summary** (5), **Calculation** (6), **Results** (7) and **Report** (8).
  Results and Report are greyed until a calculation has finished.
- **Status bar**: the project name and its file; at the right the most recent calculation,
  for example **Simulation finished – show**, which opens its results.

The map also shows the overlays chosen in the System configuration (section 4.6), with a layer
switch when there are several; after an optimization it shows the optimized layout only while
the System configuration is unchanged. The header and the footer always stay in view: on a
short window only the middle part scrolls. **Project details** can be changed only here; every
other page only shows them. **Optimization running – show** / **Optimization finished – show**
opens the calculation page again (once it is closed, its results). Starting a simulation closes
a finished calculation page; a running optimization is cancelled only after a question. The
colour button offers eight colours; the colour is not a calculation input.

## Active, Simulation and Optimization

An active BHE system is always part of the calculation: it is optimized when
**Optimization** is ticked, otherwise it is simulated with its inputs. In a joint run its
boreholes influence the other systems.

1. Tick **Active** for each system that belongs to the project. **Simulation** is then ticked.
2. Tick **Optimization** for a system whose design OptiGeoS shall optimize. Unticking
   **Optimization** ticks **Simulation** again: one of the two is always ticked.
3. Untick **Active** to leave a system out of every calculation. Its boxes keep their ticks,
   greyed.

The **Calculation** card says what it starts: **Start simulation**, **Start optimization**,
**Start joint simulation**, **Start joint optimization**, or **Nothing selected** when no
system is active. A system with both boxes ticked counts as an optimization. A project saved
with an active system that has neither box ticked opens with **Simulation** ticked, and the
status bar names the system.

> **Note:** The inputs of every active system are checked before a calculation. While one of
> them is incomplete, the summary blocks the calculation: complete the inputs or untick
> **Active** for that system.

## The page of a BHE system

Click the pencil button **Edit** on a system card. The page of the system shows one card per
input page (@fig-systempage).

![The page of BHE system 1: (1) Subsurface, shared by all BHE systems; (2) BHE; (3) System configuration; (4) Heating / cooling demand; (5) Optimization parameters.](img/en/46_system_page.png){width=90%}{#fig-systempage}

- The colour of a card shows its state: green = saved, yellow = a note or a page not saved,
  red = a problem, white = nothing entered yet, grey = not available or not used in the
  chosen mode.
- **Heat pump** and **Sensitivity analysis** are not available yet.
- **Simulation parameters** is grey for a system with **Optimization** ticked ("Not used by
  the optimization – see Optimization parameters"), and **Optimization parameters** is grey
  for a simulated system ("Select Optimization in the project window").
- **Image documentation** holds photos and plans for the report (section 13.2).

A card opens its page. **Back** returns to the system page; **Save** at the bottom of a page
takes its inputs into the project. A good order for a new system: Subsurface, BHE, System
configuration, Heating / cooling demand, then Simulation parameters or Optimization
parameters.

## Rename a BHE system

The button **⋯** of a system card opens a menu with **Rename…** (@fig-menu).

![The menu of a BHE system: (1) the button ⋯ of the card; (2) Rename… (also a double-click on the name).](img/en/04_system_menu.png){width=26%}{#fig-menu}

1. Click **⋯ > Rename…**, or double-click the name of the system.
2. Type a name of up to 40 characters (@fig-rename). An empty name gives back
   "BHE system n".
3. Click **OK**.

![Rename a BHE system: the name is used in the results, the maps and the report.](img/en/35_rename_system.png){width=45%}{#fig-rename}

The name is for display only; the calculation does not change. A name too long for the card
ends with "…"; its tool tip shows the whole name.

## Save the project

Saving has two steps:

1. **Save** at the bottom of a page takes its inputs into the project. The file on disk does
   not change yet.
2. **Save project** in the header, or File > Save Project, writes the project file
   (`.optigeos`).

Ctrl+S does both in a page: it takes the inputs into the project and writes the file. While
the file does not hold the latest changes, the amber badge **Not saved** stands in the header
and **Save project** has an amber dot (@fig-notsaved).

![The header after a change: (1) the badge Not saved; (2) Save project (Ctrl+S).](img/en/05_not_saved_badge.png){#fig-notsaved}

After **Save** the status bar says "Stored in the project – Save project (Ctrl+S) writes the
file." When a field must be corrected first, Ctrl+S keeps the page open ("Not saved: please
correct the marked fields first."). On the project overview Ctrl+S writes the file. A new
project shows the badge until its first save; Save As starts in the project's folder with the
project's name.

The project is first written to a temporary file `<name>.optigeos.saving`, which then replaces
the project file. When saving fails (the file is write-protected or open in another program,
the folder is gone, the disk is full), a message offers **Save as…** and the file on disk stays
as it was; a `.saving` file left after a crash can be deleted. A project of an earlier version
is brought up to date when it is opened: the values that version used are written in, so its
results stay the same.

OptiGeoS asks before a change would be lost:

- **Unsaved changes** when you leave a page with changes: **Save**, **Discard** or
  **Cancel**.
- **Project not saved** when you close OptiGeoS or open another project: **Save project**,
  **Don't save** or **Cancel**.
- **Calculation running** while a calculation runs: **Stop calculation** or **Keep running**.

**Unsaved changes** comes for every page of a BHE system, also the Optimization parameters, the
Image documentation and the Heat pump; **Save** keeps a page with an invalid input open.
**Project not saved** also names the results of the last calculation when no scenario keeps
them; with only such results it offers **Continue without them** or **Cancel**. **Calculation
running** also comes when you start a calculation while one runs; **Keep running** is the
default. A change counts when it is in the project: saved pages, scenarios, photos, report
details, colours, names and the simulation period. A project never saved to a file always
asks, and **Save project** then opens Save As.

> **Note:** While the project has unsaved changes, OptiGeoS writes a recovery copy to the
> folder `recovery` of the user data folder (`%LOCALAPPDATA%\OptiGeoS\recovery`) every 5
> minutes and before each calculation. It holds what is stored in the project (a page's inputs
> after its **Save**), not the fields of a page still open. A normal save or close deletes it,
> also **Don't save**. After a crash OptiGeoS offers the copy at the next start (**Restore
> unsaved changes?**): **Restore** opens it with its changes not saved yet, **Delete copy**
> removes it, **Later** keeps it for the next start. The copy does not replace saving: save the
> project yourself. The project file keeps no results of its own; save results you want to
> keep as a scenario (section 12.6).

> **Tip:** A load file or a T-log in the project folder (or below it) is stored relative to
> the project file. You can move or copy the folder together with its data.

## The calculation period and the timeline

A simulation starts at the system's start year. When another active system ends later, the
calculation goes on until then; the system has no load in those years, so the ground can
recover. An optimization of one system covers its own operating years; in a joint run all
systems share one time axis, and each system has its load only in its own years. The
calculation does not start while the years on the timeline are not valid; a message says what
to correct.

# System configuration

In the System configuration you draw the property of a BHE system on the map, place the
boreholes and set the borehole depth and the distances (@fig-config).

![The System configuration: (1) property, borehole field, borehole depth and distances; (2) the map box with Map and Grid; (3) the BHE table, X / Y in metres from the project location; (4) the BHE distance d_min.](img/en/06_system_configuration.png){#fig-config}

## The page

- The **left column** (1) holds the buttons and fields: **Property (available area)**,
  **Borehole field**, **Borehole depth**, **BHE distance**, **Property distance** and **Sensor
  locations**. The column scrolls on its own.
- The **map** shows the property (green area), the boreholes (red dots) and the project
  location (pin). The layer box **Background map** (2) chooses the background; **Regions**
  shows the regions of the initial layout.
- The **BHE table** (3) lists the boreholes with **X [m]** and **Y [m]** from the project
  location. **Table** opens it as a larger table in which you can type, paste and copy.
- **Save** at the bottom right takes the configuration into the project.

The map of a BHE system opens at its own area and BHEs. A system without either opens at the
project location with the other systems nearby, or at their areas when the project location is
more than 10 km away (a note says so). The project location (a pin) and the other active
systems (dashed, in their colours) are drawn for orientation; they cannot be edited here. The
map and the table keep the height of the window. The lines under the buttons show only what
applies to the system (a saved, missing or outdated initial layout, saved sensor locations,
BHEs too close).

## Draw or import the property

The area you draw is the **property** (the plot of land). The soil limit is checked on its
boundary, and the boreholes keep the property distance to it.

1. Click **Draw/Edit area**. The map shows the drawing tools: **Draw polygon**, **Draw
   rectangle**, **Draw circle**, **Edit corners**, **Move shapes**, **Cut out** and **Delete
   shape**.
2. Draw the property. For a polygon, click the corners and click the first corner again to
   close the shape. Overlapping shapes are merged when you save.
3. To leave out a building or trees, choose **Cut out** and draw a polygon around that part.
4. Or click **Import area polygon** and choose a Shapefile, GeoPackage or GeoJSON file.

Cut-out parts keep the property distance, but they are no property line for the soil limit.

> **Note:** A file whose coordinates are in metres but that names no coordinate reference
> system makes OptiGeoS ask for one: ETRS89 / UTM zone 32N or 33N, DHDN / Gauss-Krüger zone 3
> or 4, or "local metres" (placed at the project location). After each import a message says
> which system was used. The EPSG codes are 25832 and 25833 (UTM) and 31467 and 31468
> (Gauss-Krüger).

## Place the boreholes

There are four ways to place boreholes:

- **Import BHE layout**: points from a Shapefile, GeoPackage or GeoJSON file.
- **BHE layout templates** (@fig-templates): **Single**, **Line**, **Rectangle**, **Open
  rectangle**, **L-shape**, **U-shape**, **Staggered**, **Circle** and **Maximum in area**
  (as many boreholes as fit into the area).
- **Edit BHE layout** (@fig-editor): move, add and delete boreholes on the map.
- The **BHE table**: type or paste X / Y values.

**Use a layout template:**

1. Click **BHE layout templates**. The template panel opens over the map (1 in
   @fig-templates).
2. Click a template and set its values, for example **Columns**, **Rows**, **Spacing X [m]**
   and **Spacing Y [m]** for a rectangle. The map draws the layout at once; drag a borehole to
   move the whole layout.
3. For **Maximum in area** (2) click **Calculate**. The map shows the result, for example
   "921 BHEs with at least 5 m distance". **Keep pilot boreholes** keeps the pilot boreholes
   in place.
4. Click **Finish editing**, then **Save**.

![A layout template: (1) the template panel; (2) Maximum in area places as many BHEs as fit, here 921 at 5 m.](img/en/09_layout_templates.png){width=85%}{#fig-templates}

**Edit the layout on the map:**

1. Click **Edit BHE layout**. A metric grid is drawn over the map, and the tool menu appears
   (1 in @fig-editor).
2. **Select / move**: drag a borehole to move it; click it to select it. **Add BHE**: click
   on the map to place a new borehole. **Delete BHE** deletes the selected borehole.
3. Click **Finish editing**, then **Save**.

![Editing the BHE layout: (1) the tool menu of the editor with Select / move, Add BHE, Delete BHE and Finish editing.](img/en/07_layout_editor.png){width=85%}{#fig-editor}

**Set pilot boreholes** marks boreholes that are already drilled or fixed: a system design
leaves them where they are. **Borehole depth** is the length of the boreholes: a simulation
uses it, and an optimization starts from it.

## Distances between the boreholes

- **BHE distance** is the smallest distance between two boreholes (d_min). A new BHE system
  starts with 6 m.
- **Property distance** is the smallest distance of the boreholes to the property boundary.
  A blank field means half the BHE distance; the field shows the distance in use (2.5 m in
  @fig-config). The band along the boundary is shaded on the map.

OptiGeoS marks boreholes that break a distance (@fig-overlap):

- **Overlapping boreholes** (closer than the borehole diameter) are never calculated. Their
  rows turn red, the map draws them with a red ring, and the left column says "2 BHEs
  overlap: move or delete one". The map does not let you place or drop a borehole that close.
- **Boreholes closer than the BHE distance** get a red ring, a dashed red line between each
  pair and a tinted row. Before a calculation OptiGeoS asks whether to calculate with them.
- **Boreholes closer to the boundary than the property distance** get a yellow ring and a
  yellow row. This is a note only.

![Boreholes too close: (1) the marked rows of the table; (2) the messages under BHE distance; (3) the pair on the map, here 0.1 m apart.](img/en/08_layout_overlap.png){#fig-overlap}

> **Tip:** The optimization, the template **Maximum in area** and the initial layout keep
> both distances. A simulation and a length optimization use the positions as they are
> entered: move boreholes with **Edit BHE layout**, or place the layout again.

The tool tip of a tinted row names the nearest BHE and the distance; the line under the field
gives the count, for example "17 BHE pair(s) closer than 8 m (smallest distance 6.00 m)".
Pilot boreholes count too. When a change of a distance makes more BHEs too close, a short
message on the map says so, and the Save question after an edit, a template or an initial
layout lists the pairs. The System configuration card turns yellow ("BHE distance not kept: 17
pair(s)", "Property distance not kept: 1 BHE(s)"), and the summary lists them as a note.
Overlapping BHEs are a blocking summary row **Overlapping BHEs**, the table row says "Overlaps
BHE-3 (… m apart)", and a template whose BHEs would overlap is not placed.

With **Ask before calculating** the start says how many pairs are closer and how close the
closest pair is; with **Ask before calculating** and **Warn only** the run notes list the
pairs. A system design checks only its pilot boreholes. The checks allow 0.5 % of the distance
(at least 1 mm): the X / Y of the table read distances up to about 0.2 % short, while the
calculation keeps the distances in UTM.

## Sensor locations and the initial layout

**Sensor locations** are the points on the property boundary where the soil limit is
checked. Without saved sensor locations the calculation uses a point every 10 m along the
whole boundary.

1. Click **Set sensor locations** (at the end of the left column).
2. Set the **Spacing [m]**. With groundwater flow, tick **Consider groundwater flow** to put
   sensors only on the boundary downstream, within **Spread ± [°]** around the flow direction.
3. Click **Preview**, then **Save**. **Add sensor** and **Delete sensor** change single
   points.

The **Initial layout for optimization** is the start of a system design: a layout and one
region per borehole, in which the optimization moves that borehole.

1. Click **Initial layout for optimization**.
2. Choose how it starts: **Random start + CVT**, **Table positions as the CVT start** or
   **Keep the table positions (regions only)**, and set the **Number of BHEs**.
3. Click **Calculate** (it can take a minute), then **Save**. With **Random start + CVT** or
   **Table positions as the CVT start** OptiGeoS asks whether the initial layout replaces the
   BHE table.

A system design does not start without it; the left column then says "No initial layout yet.
The system design needs one: compute it before the optimization." (@fig-overlap).

> **Note:** The flow direction in these panels is the same as in the Subsurface page: an
> azimuth, the direction the water flows to (0° = north, 90° = east). A change here is saved
> there for all BHE systems.

In these panels the groundwater texts and the distances line are behind an **i**. The velocity
is 0 or more (for the opposite flow add 180° to the direction); a project that stored a
negative velocity is shown as the same flow with a positive velocity, and saving the panel
stores it that way.

## Background map

The small box at the top right of the map has the ticks **Map** (OpenStreetMap under the
layout) and **Grid** (a metric grid); once an initial layout is saved, **Regions** shows its
regions. The choice is remembered and applies to all maps of the program: the System
configuration, the Project location, the project overview, the maps of the results and of the
ground temperature, and the overview map of the report. **Draw/Edit area** always shows the
map; while the layout, the pilot boreholes or a template are edited, the metric grid is drawn
over it.

# Subsurface

The Subsurface page holds the layers of the ground, the ground temperature and the
groundwater. It applies to all BHE systems of the project (@fig-subsurface).

Click **Save** at the bottom of the page when you are done: the system page then shows
"Shared by all BHE systems" under the Subsurface card.

![The Subsurface page: (1) the library of materials; (2) the geological profile; (3) Layer table; (4) T-log; (5) groundwater flow; (6) ground temperature.](img/en/11_subsurface_page.png){#fig-subsurface}

## Layers in the profile

The **Geological profile** (2) shows the layers with their final depths at the left, their
materials and the column **Aquifer**. To the right, the red line is the measured T-log and
the blue dashed line the temperature the calculation uses.

1. Give a layer a material: choose it in the layer's drop-down, or choose a material in the
   **Library** (1) and then click the layer.
2. Drag a handle ▶ to change a depth.
3. Double-click a layer to split it there; double-click a handle ▶ to remove that boundary.
4. Right-click a layer for more (@fig-profilemenu): **Split layer here**, **Delete layer**,
   **Add layer below (+10 m)**, **Mark as aquifer** / **Unmark as aquifer** and **Assign
   material**.
5. **+ Layer** adds a layer 10 m thick below the deepest layer.

A boundary stops 0.5 m before its neighbour, and both parts of a split layer keep the material.
Thin layers are drawn with a minimum height; the axis then says "schematic depth scale", and
the depth boxes show the real depths.

![The right-click menu of the profile, here on layer 2 at 50 m.](img/en/12_profile_menu.png){width=45%}{#fig-profilemenu}

## The layer table

**Layer table** (3 in @fig-subsurface) opens the layers as a table (@fig-layertable): final
depth, material, λ and cᵥ.

1. Type into the cells. The last row is empty for a new layer.
2. **Insert row** adds an empty row below the current row; **Delete rows** deletes the
   selected rows (also the Delete key).
3. Ctrl+V pastes a block copied from Excel; Ctrl+C copies the selected rows. **Open…** reads
   a CSV or text file.
4. Click **Save**. The table is checked: depths that are missing, equal or not increasing,
   and λ or cᵥ outside the limits are listed, and nothing is applied until they are
   corrected.

![The layer table.](img/en/39_layer_table.png){width=55%}{#fig-layertable}

The right-click menu has the same commands and **Paste**; a pasted block may have tabs or
semicolons between the cells. A refused table says "Please correct the table; nothing was
applied:"; rows are not sorted. The T-log table and the table of the BHE positions work the
same way, without these checks.

## T-log

A **T-log** is a measured temperature profile. **Table** types it in, **Import** reads it
from a file. The profile draws it as a red line for comparison only: the calculation uses
the blue dashed line from T0 and the heat flux.

## Materials

- **+ Material** below the library adds a material of your own: name, λ and cᵥ in one form.
  Your own materials are marked "own"; **Edit…** and **Delete…** work only for them.
- **Import** reads materials from a CSV or text file, one per line, for example
  `Sandstein;2,3;2,2`.
- The materials supplied with the program have German names, for example Sandstein
  (sandstone), Granit (granite), Kies (gravel) or Ton/Schluff (clay / silt).
- The project stores λ and cᵥ of every layer, so it computes the same on every computer.
- The form accepts a decimal comma; a name already in your library shows its values and is
  replaced after a question. An edit cannot rename a material: save it under the new name and
  delete the old one. **Edit…** and **Delete…** are also in the right-click menu of a
  material; layers that use a deleted material keep their λ and cᵥ.

> **Note:** The calculation treats the ground as one homogeneous medium. λ and cᵥ of the
> layers are averaged, weighted by their thickness, down to the averaging depth: the borehole
> length for a simulation, the **Reference depth (optimization)** for an optimization (blank:
> the start length). The box **Effective values** shows the result.

### Effective values and averaging depth

The effective values are λ, cᵥ and α = λ / cᵥ. Below the end of the layer table the deepest
layer is extended down to the averaging depth (a note in the page, a row in the summary and
the report). The **i** next to the effective values names the averaging depths of this system.
The length correction and the final check of an optimization average again at the length they
check (section 9.4). In a joint run each BHE system averages down to its own depth; between two
BHE systems the layers down to the shallower of the two depths are used, also for the soil
sensors and the map, and a note in the Subsurface page says so.

## Ground temperature

The block **Ground temperature** (6 in @fig-subsurface) sets the undisturbed ground
temperature (@fig-groundtemp).

1. Enter **T0**, the undisturbed ground temperature at the surface, in °C.
2. Enter the heat flux **qGEO** in W/m² (65 mW/m² = 0.065 W/m²). The line below gives the
   gradient in each layer.

![The block Ground temperature: T0 and the heat flux qGEO.](img/en/13_ground_temperature.png){width=32%}{#fig-groundtemp}

**Reference depth (optimization)** is set per BHE system: the depth down to which an
optimization averages the layers. Blank means the start length.

A qGEO above 0.5 W/m² is red (probably typed in mW/m²); a T0 above 40 °C is red, with a Kelvin
hint above 200. A red field must be corrected before the page saves.

The temperature follows T(z) = T0 + qGEO · ∫dz/λ(z): the dashed line bends at every layer
bottom, and below the layer table the λ of the deepest layer applies. A project with layers
reads up to about 0.4 K warmer than with the single gradient of earlier versions. The **i** at
**T-Log** explains the dashed line.

## Groundwater

The block **Groundwater** (5 in @fig-subsurface) switches the groundwater flow on
(@fig-groundwater).

1. Tick **Include groundwater flow**.
2. Enter **v** (1), the heat-transport velocity in m/s. This is the value the calculation
   uses.
3. Or enter **k_f** (hydraulic conductivity, m/s) and **i** (hydraulic gradient, e.g. 0.003)
   (2): the page fills in the Darcy velocity **Darcy q** = k_f · i and v from q. You can also
   type **Darcy q** alone.
4. Enter the **Flow direction** (3) as an azimuth: the direction the water flows to, in
   degrees clockwise from north (0° = north, 90° = east, 180° = south, 270° = west). The
   compass beside the field shows it.
5. Mark the water-bearing layers in the column **Aquifer** of the profile (click the circle).
   Groundwater acts only in them.
6. Read the notes under the fields (4).

![The block Groundwater after typing k_f and i: (1) v, the velocity the calculation uses; (2) k_f and i, optional, fill in q and v; (3) the flow direction as an azimuth; (4) the conversion q = k_f · i → v.](img/en/14_groundwater.png){width=28%}{#fig-groundwater}

The line under v gives the class of the velocity:

| Velocity v | What OptiGeoS does |
|---|---|
| up to 1·10⁻⁵ m/s | no note |
| above 1·10⁻⁵ m/s | a note on the limits of the model |
| above 1·10⁻⁴ m/s | a strong note with the Darcy velocity in m/day and a hint to check the unit |
| above 0.01 m/s | refused: the calculation does not start |

> **Warning:** The groundwater flow acts only in the layers marked as **Aquifer**. The
> calculation scales the velocity: v_eff = v · h_aq / L, with h_aq the marked thickness down to
> the averaging depth L (below the layer table the deepest layer counts). An optimization uses
> v_eff at its averaging depth; the final check uses v_eff at the final length and corrects the
> length when it differs. A note under the block shows v_eff while the marked layers cover only
> part of the ground. With groundwater ticked, v not 0 and no layer marked the note is red and
> the calculation does not start. A joint calculation has one velocity for all BHE systems: the
> smallest of their effective velocities.

> **Tip:** v is not k_f and not the Darcy velocity. For typical ground v is 1.5 to 2 times q.
> A negative velocity cannot be typed: for the opposite flow add 180° to the direction.

While the box is off, a line says "Off: the calculation runs without groundwater flow." With
it ticked, v and the flow direction apply to the whole ground and all BHE systems; both are
required. v is the velocity of a moving line source: v = q · ρc of water / ρc of the ground,
with ρc of water 4.18 MJ/(m³·K) and ρc of the ground averaged from the layers. Typing q clears
k_f and i, typing v clears q, k_f and i; k_f, i and q are kept for information and the report.
After changing the layers, type q again. A direction stored as "90" by an earlier version,
which counted from east, shows "0". A project that stored a negative velocity is shown with |v|
and the direction turned by 180°, with a note. In a joint run the page converts q with the soil
of the system it was opened from (usually about 1 % apart).

Strong flow is computed without numerical failure (tested up to 0.001 m/s for one BHE system
and 3·10⁻⁵ m/s for several systems and the maps); the ground temperature map under flow is
accurate to a few ten-thousandths of a kelvin.

# Borehole heat exchanger

The BHE page holds the borehole heat exchanger, the grout, the heat carrier fluid and the
flow of one BHE system. @fig-bhenew shows the page of a new system before anything is
entered.

![The BHE page of a new system: the empty fields are marked, and the footer says "13 fields need attention".](img/en/40_bhe_new_window.png){width=75%}{#fig-bhenew}

The four cards stand in one, two or three columns, depending on the width of the window.

## Type and geometry

1. Choose a **BHE type** from the list, or type a name. A name with "1U", "Einfach" or
   "Single-U" is calculated as a Single-U, every other name as a Double-U.
2. For a Double-U, choose the **Double-U inlets**: **Adjacent** (the usual assumption) or
   **Diagonal**.
3. Enter the **Outside diameter** and the **Wall thickness** of the pipes.
4. Enter the **Pipe distance** and choose below it how it is measured, for example **Centre
   distance of opposite pipes**.
5. Enter the **Thermal conductivity** of the pipe and the **Borehole diameter**.

The drawing follows the values. When the pipes overlap or reach outside the borehole, the
fields turn red and the calculation does not start. The save icon next to a list adds the
entry to your own library.

The pipe distance is a centre or clear distance, of opposite or adjacent pipes. EED gives a
Double-U value as the centre distance of opposite pipes, the default of a new BHE; a library
type brings its own definition, and a Single-U offers only the two "opposite" ones. Projects
saved before this choice keep their meaning (Single-U: centres of the two pipes; Double-U:
centres of adjacent pipes). Switching the definition keeps the number and reads it anew; the
**i** next to **Pipe distance** lists the same geometry in every definition. The dimension line
of the drawing shows what the value measures, and the warning gives the pipe distance or
borehole diameter that would fit. A geometry that is not possible stops the calculation with a
message such as "The BHE geometry is not possible: the pipes overlap (pipe distance 70 mm,
centre distance of opposite pipes; outside diameter 50 mm; borehole diameter 180 mm). Correct
it in the BHE window."; in a joint run it starts with the name of the BHE system.

## Grout and heat carrier fluid

- **Grout**: choose a **Material** from the library (it fills in the fields) or enter the
  **Thermal conductivity**, **Heat capacity** and **Density**. The button with the document
  icon reads grouts from a CSV or text file.
- **Heat carrier fluid**: choose a **Fluid** or enter the **Thermal conductivity**, **Heat
  capacity**, **Density** and **Viscosity**. The **Freezing point** is optional: it is used
  for warnings only.

The calculation uses the volumetric heat capacity of the grout, heat capacity × density. The
viscosity is entered in mPa·s.

A project stores the names of the grout and the fluid with their values. A project without
names (saved by an older version, or written by a script) shows the library entry with the
same values; when none matches, the empty name reads "Own values (not from the library)".

## Flow

In the card **Heat carrier fluid – thermodynamics** choose one of three:

- **Per borehole**: the **Volume flow** in m³/h through each borehole.
- **Per borehole field**: the volume flow of the whole field.
- **Fixed temperature spread**: **Spread – heating** (required) and **Spread – cooling**
  (blank: the heating value), in K. OptiGeoS sizes one constant flow at the largest ground
  load. **Variable flow (the pump holds the spread every hour)** lets the flow follow the
  load between the **Minimum flow** (% of the design flow) and the design flow; it needs
  hourly load data and a time step of 1 h.

The volume flow must be above 0 and at most 20 m³/h per borehole; a spread at most 30 K.

A volume flow becomes a mass flow with the fluid density. A blank volume flow gives the
template value ("Volume flow is empty. Please enter a value (template value: 1.45 m³/h per
borehole)."); text, 0 or a negative value is refused. The design flow of a fixed spread is the
larger of heating peak / (c · heating spread) and cooling peak / (c · cooling spread), with the
peaks of the monthly table; at smaller loads the spread is smaller.

With **Variable flow**, hours without a ground load count as pump off: their temperatures are
shown but not checked against the limits. With monthly or daily values the page says so, and
the runs keep the constant design flow (a run note too). Simulations and the length correction
and final check of an optimization use the variable flow; the optimizer itself keeps the
constant design flow. Runs take longer (a 10-year hourly simulation about 3 times). At the
minimum flow the temperatures are approximate; a run note says so when the fluid needs more
than an hour to pass through a borehole.

> **Note:** When the flow in the pipes is laminar (Reynolds number below 2300), the page,
> the results and the report say so. Heat transfer is then poorer; a higher flow gives
> turbulent flow.

The Reynolds number is per pipe ("Laminar flow at this flow: Re … per pipe"); with the
variable flow the warning gives the share of the hours with laminar flow. The supplied example
(1.2 m³/h per Double-U borehole with glycol) has Re 2126.

## Empty and marked fields

Every number field is checked while you type (@fig-emptyfield):

![An empty field: (1) the empty heat capacity of the grout is red and blocks the calculation; the message gives the template value as a hint.](img/en/15_bhe_empty_field.png){width=45%}{#fig-emptyfield}

- **Red** = error: a value that is not a number or lies outside the limits, or an empty
  field. An empty grout or fluid value and an empty volume flow show a message with the
  template value as a hint, for example "Grout heat capacity is empty. Please enter a value
  (template value: c · ρ = 3.9 MJ/(m³·K))." Type the value yourself; the calculation does not
  fill it in.
- **Yellow with "Value is missing"**: a required field left blank (the geometry, the grout
  thermal conductivity). It blocks the calculation like an error.
- **Yellow** without that text: an unusual value. It is a note and does not block.

Red are also a borehole diameter outside 50 to 400 mm, a pipe wall of half the outside
diameter or more, and grout and fluid values outside the limits of the library.

Only the freezing point (then unknown) and, with a fixed temperature spread, **Spread –
cooling** and **Minimum flow** (section 6.3) may stay blank. **Save** always stores the inputs. While fields need
attention, the footer says how many ("13 fields need attention"); the summary and the
calculation name them, and the calculation does not start until they are corrected.

# Heating and cooling demand

The page **Heating / cooling demand** holds the load of a BHE system: the load profile, how it
is converted into the load of the ground, and the peak loads (@fig-demand). The calculation
needs a load profile.

![The page Heating / cooling demand with a template for a residential building and domestic hot water: the cards Load data and Conversion to ground load on the left; the view, the chart and the monthly table on the right.](img/en/16_demand_window.png){#fig-demand}

## The page

- Left: the cards **Load data** (where the data comes from) and **Conversion to ground load**.
- Right: **Show** (**Building load**, **Ground load** or **Both**), **Resolution**, **Period**,
  **Table** and **Export**, then the chart and the monthly table.
- The view never changes the data. In the chart heating is red, cooling blue; the building
  load is drawn solid, the ground load dashed. The triangles mark the peak loads.
- **Save** at the bottom stores the demand.
- **Table** switches between the chart (shown first) and the monthly table; **MWh | %**
  switches between energies and
  shares of the year. **Export ▾** writes the table as CSV or Excel (XLSX) and the chart as an
  image (PNG, SVG, PDF).

The **building load** is the heating and cooling demand of the building. The **ground load**
is the heat taken from the ground (extraction) or put into it (injection) by the BHE field.

**Save** is always visible. The
card **Load data** shows read-only where the data comes from (file and sheet or template,
resolution, years, load type, columns, unit, import date); it changes only with a new import or
template, or when you type into the monthly table. A profile saved before the import assistant
shows "Saved before the import assistant: the resolution follows from the number of values."
With no load data, or with values typed into the table, the radios **The values in the table
are: Building load / Ground load** choose the load type. A note under the card gives the
calculation steps of monthly or daily data, a dropped 29 February and how the years are
repeated.

### View

**Resolution** is at or above the data's own resolution; values are averaged (power) or added
up (energy) for display only. **Period** is a year or the whole simulation: hourly and daily
views of the whole simulation show the stored years, monthly and annual views every operating
year (one stored year repeated, **Repeat the last year** applied); repeated years are shaded.
The line above the chart gives the year's energies of building and ground. Heating (with hot
water) and extraction are red, cooling and injection blue. Hourly and daily views show the mean
power per step (the ground load as the net per step), the monthly view the mean power of each
730-h month (the ground load as extraction and injection), the annual view bars in MWh per
operating year. In the monthly view of monthly data the peaks are markers at their month and
position: ▲ red for heating, ▼ blue for cooling (the ground-side markers include the
conversion and the hot water).

### Export

**Export ▾** offers **Table as CSV…** (German: ";" and decimal comma, or English: "," and
point, chosen in the file dialog), **Table as Excel (XLSX)…** (sheets "Load profile", "Monthly
values" and "Settings": origin and assignment of the data, COP, cooling type, EER, share, hot
water, export date, program version) and **Chart as image (PNG, SVG, PDF)…** (as shown; PNG at
200 dpi). The table is written at the shown resolution and period:

| Resolution | Columns |
|---|---|
| Hourly, daily | mean power [kW]: heating, cooling, hot water and the ground load per step |
| Monthly | energies [MWh]: heating, cooling, hot water, extraction and injection; the peaks of the monthly table (hourly or daily data: the highest power of each month) |
| Annual | energies [MWh] and the peak extraction and injection |

Monthly data without peaks of the monthly table has no annual peak (a monthly mean is no
peak). A ground load has no heating / cooling columns; with hot water on, its ground columns
come twice: as entered, and "with hot water", the load the calculation uses. The columns name
load and unit, so an export can be imported again. File names:
`<project>_<system>_load_profile_<resolution>.<ext>`.

## Load data from a template

A template spreads annual totals over the months with a load curve (@fig-template).

1. In **Load data** click **From template**.
2. Choose what the totals are (1): **Building load (heating / cooling demand)** or **Ground
   load (extraction / injection)**.
3. Choose the **Load curve** (2): **Residential building**, **Office building**, **School**
   or one of your own.
4. Enter the annual totals (3): **Building heating demand [MWh/a]** and **Building cooling
   demand [MWh/a]**.
5. If you know them, enter the peaks: the heating peak, **Cooling peak [kW]** and **Duration
   [h]** (default 6 h). An empty peak field sets no peak of that type.
6. Check the **Monthly distribution [%]** (4). You can edit the shares; **Scale to 100 %**
   scales them, **Save as load template…** keeps them in the library.
7. Click **Apply**.

![The window From template: (1) what the totals are, building or ground load; (2) the load curve; (3) the annual totals; (4) the monthly distribution, which you can edit.](img/en/17_demand_template.png){width=52%}{#fig-template}

> **Note:** A template replaces the load data and the peak loads. The heating peak field reads
> **Heating peak of the building, without hot water [kW]**, or, with **Heating peaks include
> hot water** ticked on the demand page, **Heating peak incl. hot water (heat-pump capacity)
> [kW]**.

A peak from the template is set at the end of every month with energy of that type; months
where it would break a rule of section 7.5 are left out and listed. For a ground load the
field reads **Extraction peak, without hot water [kW]**. The shares of each type with a total
must add up to 100 % (± 0.1 %).

## Load data from a file

1. In **Load data** click **Import from file** and choose a CSV, TXT or Excel file (.xlsx).
2. Check what OptiGeoS read from the file: the **Load type** (building or ground load), the
   **Time resolution** (hourly, daily, monthly or annual values), the **Years in the data**
   and the **Unit**.
3. Above each column of the preview choose its use: **Heating**, **Cooling**, **Hot water**,
   **Net load**, or for a ground load **Extraction** and **Injection**. Columns you do not
   need stay **Not used**.
4. Click **Import**. It stays disabled while something blocks the import; the reason is shown
   in red.

An import replaces the profile and removes the peaks of the monthly table. Old .xls files
cannot be read: save them as .xlsx in Excel.

OptiGeoS guesses every setting; check each:

- **Load type**: a building load unless no header names heating or cooling and one names the
  ground (extraction, injection, ground load).
- **Time resolution**: 8760 hourly, 365 daily or 12 monthly values per year (8784 / 366 in a
  leap year; 29 February is dropped), or annual values (one row per year, up to 100 rows),
  spread over the months with a load template's curve (**Monthly distribution**), hot water
  evenly. The line says what was detected, e.g. "Detected from 8760 rows: Hourly values, 1
  year. Please check."
- **Years in the data**: 1 year (used for every operating year) or the years the file holds;
  data for 2 to N − 1 of the N operating years needs **Repeat the last year for years … to
  …**; extra values are cut, with a message.
- **Unit**: W, kW, MW (mean power) or Wh, kWh, MWh per value, read from the column headers
  ("[kW]", "kWh", …); without one, kW for hourly and daily, MWh for monthly and annual values.
  Annual values need an energy unit.
- **Columns**: time columns, counters and peak columns are not used; columns with the same use
  are added; heating and cooling columns count by their amounts (a column with both signs gets
  a message). **Net load** is heating + and cooling −, with **Sign of the net column**; without
  a header the first column of numbers is the net load.

Files: CSV and TXT (separator ";", tab, "," or spaces; decimal comma or point; UTF-8, UTF-16 or
Windows-1252) and .xlsx (the sheet with the most rows of numbers is offered first). The header
is the last row without a number above the data. A single column of German numbers ("12,5") is
read as one column also when some values are whole numbers.

**Import** is blocked by: no column for heating, cooling or the net load; a net column together
with heating or cooling columns; annual values with a power unit; a used cell that is not a
number (the first 10 are listed with their line); too few values. The result line gives the
energies of year 1. Importing the same file again starts with the choices of the last import.
An import also replaces the load type and the origin; a hot-water column switches on **Add
domestic hot water → From the file**.

> **Tip:** Without a file you can type the monthly energies straight into the monthly table.
> The first value creates a monthly profile for one year, used for every operating year.

## Conversion to ground load

For a building load, the card **Conversion to ground load** says how the ground sees it
(@fig-conversion):

1. Enter the **COP (SCOP)** of the heat pump for heating. **Monthly…** sets twelve values.
2. Choose the **Cooling**: **No cooling** (1), **Free cooling (passive)**, **Chiller /
   reversible heat pump**, or **Both, free-cooling share** with the share in %.
3. For a chiller enter the **EER**. For free cooling enter the **Max. temperature for free
   cooling [°C]**: each run then checks how much of the cooling the borehole fluid can cover.
4. Tick **Add domestic hot water** (2) to add hot water: **Annual total** in MWh/a, or **From
   the file** when the load file has a hot-water column, and the **COP hot water**.
5. **Heating peaks include hot water (heat-pump capacity, as in EED)** (3) is ticked for a new
   demand: a heating peak is then the capacity of the heat pump including the hot water.
   Untick it when your peaks are the building's heating load without hot water.

![The card Conversion to ground load: (1) No cooling; (2) Add domestic hot water; (3) Heating peaks include hot water.](img/en/18_demand_conversion.png){width=27%}{#fig-conversion}

The last line gives the ground load of year 1, for example "Ground, year 1: extraction 103.6 ·
injection 0.0 MWh/a".

> **Note:** Heating takes heating × (1 − 1/COP) from the ground. Free cooling puts the cooling
> energy into the ground as it is (× 1); a chiller also puts its compressor heat into the
> ground (× (1 + 1/EER)). For a ground load the card says "The data is the ground load: it is
> used as it is."

- **Monthly…** sets twelve COP and EER values (730-h months, not calendar months); a blank
  month uses the single value, and the card shows, for example, "Monthly COP 3.9–5.2".
- **No cooling** keeps the cooling in the load data but passes none to the ground: EER, share
  and free-cooling temperature are disabled, the cooling columns of the monthly table are grey,
  and a note gives the cooling energy left out.
- **Both, free-cooling share** s: × (1 + (1 − s)/EER). The same factors apply to the peaks of
  the monthly table. The max. temperature for free cooling does not change the ground load;
  the report names it.
- A new building load starts with free cooling. Load data without cooling selects **No
  cooling**; new load data with cooling while **No cooling** is chosen sets **Free cooling
  (passive)**, and a message says so. A demand saved before the cooling type was calculated
  keeps its conversion (cooling with the EER) and says so.
- The COP must be 1 or more, the EER above 0 and the share 0 to 100 %; the page does not save
  otherwise.
- Hot water from the file is added per time step, an annual total as a constant power; the
  ground gives hot water × (1 − 1/COP hot water), also for a ground load.
- With **Heating peaks include hot water** ticked, the heating part of a peak is the peak minus
  the hot water of that month; a demand saved before this choice keeps it unticked.
- The last line gives the net per time step: a step with heating and cooling counts only the
  difference. A hot-water column that does not fit the load profile (another length, an empty
  or negative value) stops the calculation: import the file again.

## Peak loads in the monthly table

Monthly values give the mean load of each month. The peak loads add the short high loads
that monthly means smooth out, as in EED. For each month and for heating and cooling the
monthly table has:

- **Peak [kW]** (with hot water included: **Peak + hot water [kW]**, the full name in its tool
  tip): the highest power of the month. Empty means no peak.
- **Duration [h]**: how long the peak lasts, a whole number from 1 to 729 (default 6 h).
- **Position**: when the peak ends: **End of month** (the default, usually the most
  demanding), in the middle, or at the start of the month.
- **Base load [kW]**: calculated, the power in the other hours of the month.

A peak must not be below the monthly mean, and peak × duration must not exceed the month's
energy. A peak that breaks a rule turns red, its tool tip says why, and the calculation does
not start.

The base load is B = (E − P · d) / (730 h − d), with the month's energy E, the peak P and the
duration d; without a peak it is the monthly mean. There is one heating and one cooling peak
per month; they apply to every year of the profile.

The **Year** row's energy can be typed to scale the twelve months of that type. A cell with
text turns red; an emptied cell turns yellow and is not taken as 0 (type 0 for none); the page
saves only when every cell is taken. A table of zeros gives a warning, and the calculation
refuses it. Monthly values of one year can be edited (an edit removes the template name or
file); with several years the energies are read-only and the peaks apply to every year; with
hourly or daily data the table gives the energy and the highest power of each 730-h block,
read-only. The table is shown by default for monthly data; for other views **Table** shows a
read-only table at the chosen resolution, the rows Export writes. Values in the old table
without units, from projects before the monthly table, are not used.

> **Note:** The calculation runs in monthly steps with the monthly loads and adds each peak as
> a short pulse, so the month's energy stays the same. The fluid limits are checked including
> the peaks. Hourly and daily data contain their own peaks: the peak columns are then not
> used.

## How peak loads are calculated

In the peak window the load is the peak, in the other hours of the month the base load. The
fluid temperature at the end of each peak window is the monthly result plus the response of
the field to this pulse and to every earlier pulse of the same kind. Heating and cooling peaks
are calculated separately, as two scenarios (as in EED).

- **Net rule**: during a heating peak the month's cooling pauses (its energy moves to the
  other hours of the month), and the other way round. This is on the safe side, and exact for
  tables taken from hourly data.
- **Building load**: a peak is converted like the profile (COP, monthly values, the factor of
  the cooling type). Hot water keeps running: its ground power is added to the base load and
  to the peak alike; with **Heating peaks include hot water** only the heating part of the peak
  is converted and the hot water is added once.
- **Rules**: a peak needs energy in its month; P ≥ E / 730 h and P · d ≤ E (equality is
  allowed); the duration is a whole number of hours from 1 to 729. The note under the table
  gives the first problem, the demand card is red and the summary has a blocking row **Peak
  loads**; the page still saves. Data for the whole simulation is checked year by year.
- **Limits**: the inlet and the mean at a peak are computed with the peak load. The results,
  the report, the final check and the optimization use the values including the peaks; the
  results also give the range with the monthly means alone, mark the peaks in the fluid chart
  (▼ heating peak, ▲ cooling peak; hollow for the inlet) and name the peak that sets the lowest
  or highest value.
- **Flow**: a fixed temperature spread sizes the flow at the largest ground load including the
  peaks; the plausibility notes on the loads per metre and the spread use the same value.
- **Hourly and daily data**: at a time step of 1 h the calculation follows their peaks; the
  peak columns are not used and not saved.

Not covered by the method:

- The lowered base load just before a peak, and the month ends of peaks in the middle or at
  the start of the month, are not checked (as in EED); in a test case the cooling scenario came
  about 0.03 K below the lowest monthly value there.
- In a joint run on a common time step longer than 1 h, a peak at the start of a month can be
  off by up to a few tenths of a kelvin (a warning says so, also under the key figures of the
  system); peaks at the end or in the middle of a month change by a few thousandths. A 1-h step
  gives exact values, a 2-h step too unless a start-of-month peak lasts an odd number of hours.
- The pulse uses the response of a uniform heat flux for every computation model; for Coupled
  1D and 2D this differs by up to about 0.002 K.
- The soil limit, the ground temperature map, the neighbouring systems of a joint run and the
  climate temperature are not affected.
- Earlier versions of OptiGeoS open a project with peaks but ignore the peaks without a
  message.

# Simulation parameters

The page **Simulation parameters** holds the time settings, the limits and the ground
temperature field of a simulated BHE system (@fig-simparams).

![The page Simulation parameters: (1) Limits apply to.](img/en/19_simulation_parameters.png){width=88%}{#fig-simparams}

## Numerical settings

- **Simulation duration [years]**: the years of the system's bar on the timeline. A change
  here changes the timeline, and the other way round.
- **Time step [h]**: 1 h by default. A longer step averages the load over each step and
  smooths short peaks.
- **Computation model**: **Coupled 1D (recommended)**, **Coupled 2D** or **Uniform heat
  flux** (chapter 1).

The time step is one per BHE system (the same field as in the Optimization parameters); a
coarser load profile sets a coarser step. The cards of the page stand in one, two or three
columns, depending on the width of the window. The explanations are behind the **i** next to
the captions; notes on the current state (a saved time step that is not available, a step
longer than 1 h) stay visible.

## Fluid temperature limits

1. Choose where the limits apply under **Limits apply to** (1):
   - **BHE inlet (heat pump outlet)**: the fluid that flows from the heat pump into the
     boreholes; in heating it is the coldest fluid. New projects start with this point.
   - **BHE outlet (heat pump inlet)**: the fluid that flows back to the heat pump.
   - **Mean fluid temperature**: the mean of inlet and outlet (as in EED and GHEtool).
2. Enter the **Min. fluid temperature** and the **Max. fluid temperature**. Their captions
   name the point you chose. A blank field uses the value of the Optimization parameters of
   the system; if that is blank too, the field is red with the template value as a hint ("…
   is empty. Please enter a value (template value: 0 °C)."), the page cannot be saved and the
   calculation does not start (here 0 and 38 °C are entered).

**Limits apply to** is one setting per BHE system: changing it here also changes it in the
Optimization parameters. A project keeps the point it was saved with; the field shows it.

> **Note:** The same T_min gives longer boreholes at the BHE inlet than at the outlet. In a
> test case the length was 103.5 m with the limits at the outlet, 112.4 m at the mean and
> 122.3 m at the inlet. Check which point your permit or guideline means before you compare
> lengths.

A caption reads, for example, "Min. fluid temperature at the BHE inlet (heat pump outlet)". The
inlet and the mean are computed from the outlet: inlet = outlet − ground load / (flow × heat
capacity) of the whole field, so the inlet is colder while heat is extracted and warmer while
heat is injected. With a variable flow this uses the flow of each hour, and only the hours with
the pump running count; at a peak load the inlet is computed with the load of the peak. The
optimization, the length search, the length correction, the final check and joint runs all use
the chosen point (in a joint run each BHE system its own); the results, the summary and the
report name it. GHEtool 2.4.1 gives 1.0 to 1.8 % less at the same point. For the maximum, 15 to
20 K above the undisturbed ground temperature is usual.

## Soil temperature limit and ground temperature field

- **Check the soil temperature change at the property boundary**: tick it to check the
  largest change of the ground temperature at the sensor locations against **Max.
  temperature change at the property boundary [K]** (default 5 K). A simulation reads it at
  half the borehole length at the end of the operating years.
- **Calculate the ground temperature field**: a map of the ground temperature for the
  results, with **Mesh size [m]** and **Visualization buffer [m]**. The mesh size is the grid
  spacing between the boreholes; around each borehole the map adds rings of points from the
  borehole wall outwards, where the ground changes most. The map is for display; the soil
  limit is read at the sensor locations.

The soil limit counts warming and cooling (±). An optimization reads it at the depth of its
depth rule (section 9.2); its final check reads it again for the final layout: with a fixed
depth or the middle of the start length at that depth, else at half the final length.

Click **Save**.

## Free-cooling check

With a building load, free cooling or both (section 7.4) and a **Max. temperature for free
cooling**, every run checks free cooling: the share of the building's cooling energy in hours
when the fluid from the boreholes (BHE outlet) is at or below that temperature, the hours with
building cooling above it, and the warmest fluid while cooling. Cooling peaks of the monthly
table count with the fluid temperature at the peak. The share is an estimate from one
simulation: the check does not change the ground load, so the extra heat of a chiller in the
hours above the temperature is left out, and the share can be up to about 9 percentage points
too high. The results show the share, with a warning when passive cooling has hours above the
temperature or the share is below the share entered. After changing the temperature, calculate
again.

# Optimization parameters

The page **Optimization parameters** holds the goal, the constraints and the numerical
settings of an optimized BHE system (@fig-optparams).

![The page Optimization parameters with the cards Optimization goal, Constraints, Numerical settings and Ground temperature map (final layout).](img/en/20_optimization_settings.png){width=88%}{#fig-optparams}

## Optimization goal

- **Length (depth only)**: the positions stay as entered; the optimization finds one length
  for all boreholes of the system.
- **System design (position + depth)**: the positions and the length together, inside the
  property and outside the boundary band. It starts from the **Initial layout for
  optimization** of the System configuration (section 4.5); pilot boreholes keep their
  positions.
- **Max. coverage** and **Cost** are not available yet. **Show the cost fields (for review,
  not used yet)** only shows the cost fields. A system saved with one of them does not start.

## Constraints

1. Enter the **Min. depth** and the **Max. depth**: the optimized length stays between them.
2. Leave **Round the optimized length up to whole metres** ticked (the default) unless you
   need the exact length.
3. Choose **Limits apply to** and enter the **Min. fluid temperature** and the **Max. fluid
   temperature** (as in section 8.2). Both temperatures are needed: a blank field is red with the template value as a hint, and the
   page cannot be saved.
4. Tick **Limit the soil temperature change at the property boundary** and enter the **Max.
   temperature change at the property boundary** in K.
5. Choose the **Depth of the soil constraint**: **Worst depth** (recommended, the default:
   the depth with the largest change at each sensor), **Middle of the current length**,
   **Middle of the start length** or **Fixed depth**. The last three suit early design
   phases.
6. With several BHE systems: tick **Also limit it on the convex hull of all BHE systems** to
   limit the soil temperature change on the convex hull around the areas of all systems too,
   and enter the **Max. temperature change on the hull** in K (blank: the smallest limit of
   the systems). The setting is shared by all BHE systems of the project; the live
   optimization draws the hull as a dash-dotted line.

With a **Fixed depth** the soil limit acts only while the boreholes reach below it. Not every
model supports every rule: **Uniform heat flux** only the middle of the current length (L/2),
**Coupled 2D** every rule but that one. A joint run uses the rule of its first optimized
system; a joint simulation reads at the mean L/2 of the systems. A project saved before
**Worst depth** became the default keeps the rule it was calculated with (a note says so).

The BHE distance and the property distance are set in the System configuration only.

## Numerical settings

- **Simulation duration [years]**: from the timeline, as in the Simulation parameters.
- **Max. iterations**: the largest number of iterations.
- **Convergence threshold: length change** (default 0.5 m) and **Convergence threshold:
  position change** (default 0.1 m): the optimization stops early when the length and the
  positions change less than these values.
- **Time step [h]** and **Computation model**: the same fields as in the Simulation
  parameters.
- **Ground temperature map (final layout)**: a map of the final layout, with **Mesh size [m]**
  and **Visualization buffer [m]**.

Click **Save**.

> **Note:** After the optimizer, OptiGeoS rounds the length up to whole metres, checks the
> final layout with the soil values averaged down to that length and, when a limit requires
> it, changes the length in whole metres (the **Length correction**). Then it simulates the
> final layout once more (the **Final check**). The results say what was rounded and
> corrected.

## Rounding, length correction and the final check

1. **Rounding**: the optimized length is rounded up to whole metres, never above the max.
   depth; the results say by how much.
2. **Length correction**: the final layout is checked with what the final check uses: the soil
   values averaged down to the checked length, the temperature profile of the layers and, when
   it applies, the variable flow. When a limit binds, the length changes in whole metres
   (0.1 m without rounding), up or down, with the positions kept, to the shortest length that
   keeps every limit (for example 62 → 71 m). Without layers that change with depth and without
   the variable flow there is nothing to correct.
3. **Final check**: the final layout is simulated with the soil values averaged again at the
   final length, the soil limit read at the property boundary and, when it applies, the
   variable flow. When a limit is still broken, the results show a warning.

The live page shows "Correcting the length for the final check…" and then "Simulating the
final layout…". The checks appear on every chart in a grey band after a dotted line (**Final
check**), as hollow points on a dashed line, the last one (the result) filled; they do not
count as iterations. The charts show only the readings the optimizer checks: the soil of a
simulated system has no line. The run notes, the results (key figure **Length correction**;
the rounding row then reads **Rounded up (optimizer's length)**) and the report say what was
corrected, and the results and the report give both averaging depths. When no length up to the
max. depth keeps every limit, the key figure is red and a note gives the limits. When the
correction lengthens a layout that the optimizer itself left beyond a limit (for example after
the maximum number of iterations), the note says so and names the limit. In a joint run each
optimized BHE system is corrected for its own limits; when the soil limit on the hull of all
areas, or a fluid limit of a simulated system, is broken, every optimized system is lengthened
by the same percentage.

**Re-optimize fully** (section 12.5): the length correction keeps the positions the optimizer
found with the soil of the reference depth, so a design can end about a metre longer than
needed. After a confirmation the new run starts on the calculation page, from this layout (in
the cells of the initial layout), with the corrected length as the reference depth. The
Subsurface page is not changed, and the new result replaces the results shown: save them as a
scenario first to keep them. The button is disabled, with the reason as its tool tip, for a run
shown from a scenario, when the inputs changed since the run or are not known, for a cancelled
run, while a calculation runs, and when the active systems are not those of the run.

# Summary

The summary checks the inputs of every active BHE system before the calculation. While an
input blocks the calculation, the footer of the project overview shows it (@fig-footer).

![The footer while an input blocks: (1) Summary says Inputs to fix; (2) Calculation is grey, and a click lists the inputs to correct.](img/en/41_footer_blocked.png){#fig-footer}

**When the calculation cannot start:** a click on the grey **Calculation** card, or
Calculation > Start calculation, lists the inputs to correct, one line each with the system
and the page (@fig-blocked). **Open summary** opens the summary.

![The calculation cannot start yet: the list of inputs to correct.](img/en/22_blocked_start.png){width=60%}{#fig-blocked}

**Check the inputs:**

1. Click **Summary** on the project overview. Its caption says **Check inputs**, **Notes to
   check** or **Inputs to fix**.
2. Read the sections of each active system: Subsurface, BHE, System configuration, Heating /
   cooling demand, Simulation parameters and Optimization, with the values as saved
   (@fig-summary).
3. Red rows are problems that block the calculation (1). Amber rows are notes that do not
   block.
4. Click **Open** in a section header to go to that page of that system and correct the
   input.
5. **Export** saves the summary as PDF or HTML, for example to file it with the project.

![The summary with an input that blocks: (1) the empty grout heat capacity, with the template value as a hint.](img/en/21_summary_blocking.png){width=56%}{#fig-summary}

What some rows show:

| Section | Rows |
|---|---|
| Subsurface | **Flow direction** as an azimuth ("225° (SW)"); the velocity, with "from k_f = …, i = …" when it was filled in from them; **Effective velocity v_eff** ("… m/s (aquifer 90 of 120 m)") while the marked layers cover only part of the ground |
| BHE | **Pipe distance** with its definition, e.g. "70 mm (centre distance of opposite pipes)" |
| System configuration | **BHE distance** and **Property distance** (blank: half the BHE distance); an amber note with the first 10 pairs closer than the BHE distance, e.g. "BHE pairs closer than 8 m: BHE-1–BHE-2 (6.00 m), …", not blocking (the calculation asks before it starts) |
| Heating / cooling demand | **Data**, **Cooling**, **COP** (one value or "Monthly values 3.9–5.2"), **EER**, **Domestic hot water**, **Heating peaks**, **Ground load (year 1)** as the run uses it |
| Simulation parameters, Optimization | **Fluid limits**, **Limits apply to** (when not the BHE outlet), **Initial layout** |

Below each system's name the summary says whether it is simulated or optimized. **Open** closes
the summary. The export is named `<project>_summary.pdf`; it is a document on the report's A4
page, not a project file.

## Input checks, plausibility warnings and freezing point

**Numbers** may use a decimal comma or point ("2,0" = 2.0) and an exponent ("1,5e-7"). Units,
letters, spaces inside a number, "nan" / "inf" and thousands separators ("1.234,5", "1 000") are
refused.

| Input | Allowed |
|---|---|
| qGEO | 0 to 0.5 W/m² (a hint for values in mW/m²) |
| T0 | 0 to 40 °C (a Kelvin hint above 200) |
| Groundwater velocity v | 0 to 0.01 m/s (notes from 1·10⁻⁵ m/s) |
| Volume flow | above 0, at most 20 m³/h per borehole |
| Temperature spread | above 0, at most 30 K |
| Borehole diameter | 50 to 400 mm |
| Grout, fluid | the limits of the library |
| Layers | depths increase from top to bottom; no two layers end at the same depth |

Required are the BHE geometry, the grout (λ, c, ρ), the fluid values (λ, c, ρ, η), T0, qGEO,
with groundwater the velocity and the flow direction, the volume flow
(under a fixed spread the heating spread) and T_min and T_max (Simulation parameters, else
Optimization parameters). A load profile of zeros is not calculated. Overlapping BHEs are never
calculated; two BHEs closer than 2 m give a run note. Projects of earlier versions with such
inputs (a blank qGEO, geometry, grout or fluid value or volume flow, a blank T_min or T_max, an
unreadable value, equal layer depths, a zero load, overlapping BHEs) are blocked until they are
corrected; earlier versions calculated them with template values. A Subsurface or BHE page that
was never saved is shown as "not recorded" in the summary and stops the calculation, as do the
Optimization parameters of an optimized system that were never saved ("Optimization is
selected, but not saved").

**Plausibility warnings**: values outside a typical range are yellow with a note and listed as
notes in the summary: soil λ and cᵥ, grout, fluid, flow per borehole, borehole depth, BHE
distance, property distance, min. and max. depth, loads per metre and the temperature spread at
the peak load. The ranges are a draft from VDI 4640 and usual practice; a warning never blocks
saving or a calculation. In a dense field the power does not grow in proportion to the number
of boreholes: in a test field 24 instead of 12 BHEs take about 1.65 times the power (GHEtool
agrees).

**Freezing point**: the supplied water, MEG 25 % and MPG 25 % have one. The results, the
summary and the report warn when the lowest fluid temperature (BHE inlet or outlet) falls below
it or comes within 1 K of it; the calculation does not use it.

# Calculation

The calculation simulates or optimizes all active BHE systems. One active system is
calculated on its own; several active systems are calculated together in one shared ground,
each in its own years with its own load and limits.

## Start the calculation

1. Save the open page, so the project overview is shown.
2. Click **Calculation** (or Calculation > Start calculation).
3. When boreholes are closer than the BHE distance and the Settings say **Ask before
   calculating**, OptiGeoS asks once (@fig-dmin). **Calculate** starts, **Cancel** does not.

![The question when boreholes are closer than d_min.](img/en/42_bhe_distance_question.png){width=55%}{#fig-dmin}

**A simulation** shows a small progress window with the current stage and **Cancel**. When it
is finished, the page **Simulation results** opens (section 12.1). **Cancel** stops the
simulation within about a second (the status bar says "Cancelling the simulation…"); a
cancelled simulation shows no result ("Simulation cancelled: no result."). Only the first
calculation after the start of the program can take a few seconds longer to stop.

## Follow an optimization

An optimization runs on the page **Run optimization** (@fig-running):

- At the top: the **Iteration** counter and the **Current length**.
- Left: "Optimization is running…" and the **Optimization configuration** with the goal, the
  number of boreholes, the years, the depths and the limits of the run. **Cancel** at the end
  of the column stops the run at the next iteration; **Notes (n)** lists the notes on the
  inputs used.
- Middle: **Borehole layout (live)** and **Optimization progress**: the borehole length, the
  min. and max. fluid temperature at the chosen point and the soil ΔT at the property boundary,
  each with its limit as a dashed line. Iteration 0 is the start (a hollow square).
- Right: the BHE table of the current layout.

![An optimization in progress, here iteration 2 of a length optimization.](img/en/23_optimization_running.png){#fig-running}

**Max. iterations** counts iteration 0 as the first iteration, so with 20 the counter ends at
19 (the **i** next to **Iteration** says so). A length search (positions fixed) starts with the
min. and the max. depth as iterations 0 and 1. **Notes (n)** lists the set-up notes: which
inputs were used, the averaging depth, the time step.

When the run ends, a result card at the top of the left column says how it ended
(@fig-finished): for example "Optimization converged" and "BHE system 1: 134 m, 25 boreholes
(corrected from 135 m)". The charts show the final check in a grey band after a dotted line.
**Details and notes (n)** opens the full result with the notes. **Export layout (GeoJSON)**
saves the optimized positions.

Other endings read, for example, "Optimization finished, not converged" with "Iteration limit
reached (20)."; a simulated system of a joint run is marked as such, and a system that breaks a
limit is red. **Details and notes (n)** gives the outcome, the iterations, the lengths, why a
length search or the convergence thresholds ended the run, the broken limits with advice, and
the notes of the inputs and of the run.

![The optimization finished: the result card, the final check in the grey band and Export layout (GeoJSON).](img/en/49_optimization_finished.png){width=85%}{#fig-finished}

Click **Close**. The **Results** card opens the page **Optimization results** (section 12.5).
While another page is shown, the status bar at the bottom right says **Optimization running –
show** or **Optimization finished – show**; a click opens the run.

## When a calculation fails

Every run checks its inputs first and lists all problems at once. When a run cannot start or
fails, a message says in plain words what happened and which input it concerns
(@fig-error). **Show Details…** shows the technical text for support.

![An error message with Show Details…](img/en/24_error_details.png){width=55%}{#fig-error}

Each calculation also writes a run log in the folder `logs` of the program (or of the user
data folder when the program folder cannot be written). When you report a problem, send the
project file and the run log.

The list of problems starts with "Please correct these inputs before the calculation:", one
line each with the system and the page; a failure message ends with what to check ("Please
check: …"). A result that is not a valid number is never shown as "met". The run log records an
error with a code:

| Code | Meaning |
|---|---|
| E-INP | An input is not valid. |
| E-NUM | The calculation produced invalid numbers or cannot solve the case. |
| E-LAY | The layout or the limits cannot be met. |
| E-INT | Internal error. |
| E-MEM | Not enough memory. |
| E-IO | A file could not be read or written. |

## Joint runs of several systems

When more than one system is active, **Calculation** runs them together in one shared ground:

- One subsurface: each BHE system uses the soil values averaged down to its own depth, between
  two systems the layers down to the shallower depth (section 5.4); the temperature profile of
  the layers is the same for all.
- One time axis with the smallest time step of the systems.
- Every optimized system keeps its own fluid limits at its own point and its soil limit at its
  property boundary. A simulated system is fixed, not designed in the run: its limits are no
  constraints of the optimization (the optimized systems are not lengthened for it). Its
  temperatures are evaluated, a broken limit is reported as a note, and its boreholes count
  in the shared ground and in the hull limit (section 9.2). In a simulation of all systems
  every system's limits are checked and reported.
- Every active system takes part, so its boreholes influence the others; an inactive system
  does not.
- In an optimization the boreholes keep d_min also to the boreholes of the other systems.
- After the optimizer, the lengths of the optimized systems are corrected (section 9.4).

The results show all systems together or one at a time (**Show**, section 12.1).

# Results

There are two results pages:

- **Simulation results** opens right after a simulation: the key figures, the fluid
  temperature chart with the curves of saved scenarios, and the ground temperature map.
- **Results and borehole layout** opens from the **Results** card (also Calculation >
  Results) for every kind of run: the borehole layout, the fluid temperature and the thermal
  model. After an optimization this page is titled **Optimization results**.

The tool tip of the **Results** card names the page it opens.

## Simulation results

Right after a simulation the page **Simulation results** opens (@fig-simresults).

![The page Simulation results: (1) the key figures, which scroll for more; (2) the period of the chart; (3) the tab Ground temperature.](img/en/25_simulation_results.png){#fig-simresults}

- **Key figures** (1): the min. and max. fluid temperature at the point of **Limits apply
  to**, each with "✓ met" or "✗ not met" and its limit in grey; when the point is not the BHE
  outlet, the outlet values follow in small text. Then the max. ΔT in the ground temperature
  field (the largest change on the map, the borehole wall included; for display only), the
  extraction and injection per year and the peaks.
- **Fluid temperature**: the chart over the **Period** (2): **Entire period**, **Last
  simulation year**, or a range typed into **from** and **to**.
- **Fluid temperature chart** on the right: which temperatures are drawn (mean fluid
  temperature, borehole inlet, borehole outlet) and which saved **Scenarios** are compared.
- **Save** stores the results as a scenario.

The key figures scroll on their own (@fig-keyfigures). At their end: the averaging depth of the
soil values, notes such as laminar flow, **Notes (n)** (the notes of the run) and the permit
button.

![The whole column Key figures: (1) the permit button.](img/en/47_key_figures.png){width=20%}{#fig-keyfigures}

The **permit button** says whether all limits are kept (@fig-permit): **Permit criteria:
met** (green), **Permit criteria: not met** (red) or **Permit criteria: no limits** (grey).
Its tool tip lists what was checked: the fluid temperature limits and the ΔT at the property
boundary.

![The permit button after a run that keeps all limits.](img/en/29_permit_criteria.png){width=30%}{#fig-permit}

More key figures: **Free cooling** ("… of the cooling energy covered (limit … °C,
estimate)"; amber when passive cooling has hours above the limit or the share is below the
share entered; the tool tip gives those hours and the warmest fluid while cooling). A value
that is not a number shows "✗ not valid", never "met". With peaks of the monthly table the
min. and max. fluid temperature include the peaks (the tool tip names the peak), followed by
the range with the monthly mean load. With the variable flow the min. and max. are over the
hours with the pump running, **Borehole inlet min. / max. (pump running)** is added (unless
the limits already apply at the inlet), and **Flow: variable at a fixed spread …** gives the
flow range per borehole and the share of hours with the pump off. The specific values are
those of the larger direction in the first year.

For a joint run, **Show** above the columns chooses **All systems** (a block per system, the
values of all systems together with the soil ΔT on the hull of all areas, the permit criteria
of every system, each system in its colour) or one system (the ground temperature map then
draws the other systems' boreholes pale); laminar flow is noted per BHE system. **Notes (n)**
lists the notes of the run: the inputs used, the averaging depth, the rounding, the time step
and BHE pairs closer than d_min. Notes are shown in the language of the program, also for
results saved earlier; results saved before this version keep the language they were
calculated in. When another page is shown as the simulation ends, the status bar says so, and
the **Results** card opens the run on the page Results and borehole layout.

> **Note:** The page Simulation results opens only right after a simulation. Once it is
> closed, the **Results** card shows the run on the page Results and borehole layout.

## Fluid temperature chart

**Last simulation year** shows the last year by month (@fig-lastyear). The dashed lines are
the limits T_max and T_min; their labels name the point they apply to.

![The fluid temperature in the last simulation year, with the limits at the BHE inlet.](img/en/28_last_year_chart.png){width=70%}{#fig-lastyear}

Every chart has the same tools above it: reset view (or a double-click), pan, zoom to a
rectangle, zoom in and out, crop, and save as PNG, SVG or PDF (the chart as shown). The mouse
wheel zooms around the pointer.

The legends sit below the charts; the time axis reads "Time [a]", the chart of the last year
"Month of year N", and the checked curve is drawn on top. **Crop** redraws the cropped part at
once; reset view goes back. On the maps the borehole markers scale with the zoom, and a click
highlights a borehole.

## Ground temperature map

The tab **Ground temperature** shows a horizontal section of the ground at the depth stated
in its title (@fig-groundmap).

1. Choose **Temperature [°C]** or **Change ΔT [K]** (1), the change from the undisturbed
   ground (@fig-groundchange). The choice is remembered.
2. Tick or untick **Background map**.
3. To see another depth or extent, change **Section depth z**, **Buffer** or **Mesh** and
   click **Recompute map**. A recomputed map is for display only: it is not saved and not
   used in the report.

![The ground temperature map: (1) Temperature or change ΔT, here the temperature at z = 60 m.](img/en/26_ground_temperature_map.png){#fig-groundmap}

![The same map as change ΔT: the warming of the ground around the boreholes.](img/en/48_ground_temperature_change.png){width=80%}{#fig-groundchange}

The outline in the system colour is the available area; the dots are the boreholes. **Save**
in the chart tools writes the map as shown.

The map's depth is L/2 by default (for a joint run the mean L/2). It lies over the background
map chosen in the System configuration, with the source note of the layer in the corner, and
both results pages follow the choice of T or ΔT. The cursor text gives x, y and T (or ΔT)
under the mouse. While one system of a joint run is shown, the other areas are dashed.
**Map of the run** goes back from a recomputed map; recomputing needs the inputs of the run (a
run of this session or of a stored scenario), and the uniform model allows L/2 only. The map
tiles are kept in the folder `tile_cache` of the user data folder, which can be deleted at any
time; without an internet connection only maps seen in the last days have a background (an
OpenStreetMap tile is shown at most 7 days after it expired).

## Results and borehole layout

The **Results** card opens this page for every kind of run (@fig-resultslayout):

- **Results of**: the current results, or the run stored with a scenario.
- Tabs **Borehole layout** (the boreholes on the map), **Fluid temperature** and **Thermal
  model** (the ground temperature map with its inputs).
- **Borehole field configuration** on the right: the number of boreholes, the depth, the
  loads, the fluid temperatures and the depth the soil values were averaged to.
- **Show** (for a joint run): all systems or one system.
- **Export** writes the borehole positions (section 13.3).

![The page Results and borehole layout after a simulation.](img/en/44_results_borehole_layout.png){#fig-resultslayout}

The **Borehole layout** map uses the background map chosen in the System
configuration. With **Show** at **All systems** the
configuration has a block per system and then the boreholes, the drilled length and the soil ΔT
of all systems together; both maps and the fluid chart follow the choice. A run stored with a
scenario is shown without loading its inputs into the project. The configuration column
scrolls on its own; the charts and maps are as tall as the visible part of the window.

## Optimization results and adopting the design

After an optimization the page is titled **Optimization results** (@fig-optresults). The
right column adds **Rounded up (optimizer's length)**, the **Length correction** (for example
"135 → 134 m"), the ΔT at the property boundary and two buttons:

- **Re-optimize fully** optimizes again with the corrected length as the reference depth,
  starting from this layout.
- **Adopt into the project** (1) takes the optimized length (for a system design also the
  positions) into the inputs of the system.

![The page Optimization results: (1) Adopt into the project.](img/en/27_optimization_results.png){#fig-optresults}

**Adopt the optimized design:**

1. Click **Adopt into the project**. The question names the system and the change, for
   example "borehole length 120 m → 134 m" (@fig-adopt).
2. Leave **Save the current inputs and these results as a scenario first** ticked: loading
   that scenario undoes the adoption.
3. Click **Adopt**. The system now has **Simulation** ticked.
4. Save the project: nothing is written to the file before.

![The question Adopt into the project.](img/en/43_adopt_question.png){width=65%}{#fig-adopt}

For a system design the positions are adopted too; pilot boreholes keep their name and
position, and the question names the number of positions. The scenario is named "Before
adopting <date>". Afterwards the results say that the inputs changed since the run, and a
stored initial layout is outdated. **Adopt into the project** is off, with the reason as its
tool tip, for a run shown from a scenario (load the scenario first), when the inputs changed
since the run or are not known, for an inactive system, while the System configuration of the
system is open and while a calculation runs. For a joint run the right column gives per BHE
system the depths its soil values were averaged to, for example "100 m (optimization), 106 m
(final check)".

## Scenarios

The results of a calculation are kept only until the next calculation. To keep them with the
project, click **Save** on a results page: it stores them in a scenario, new or overwriting a
saved one. **Scenarios** in the project header (or the File menu) opens the scenarios of the
project: save the current state as a new scenario, load one (its inputs replace the current
inputs, after a question), rename, copy, delete, or compare two or three scenarios. A scenario
with stored results can be the recommended variant of the report.

A scenario stores its inputs and, when saved from a results page, its run. On a narrow window
the buttons of the Scenarios page stand in two rows. Opening and saving a project of an
earlier version does not mark its stored results as changed; choosing free cooling, monthly COP
values, hot water from the file or another pipe-distance definition does.

# Report and export

The **Report** card opens the report window. It writes two documents from the same data: the
**Report**, the full technical proof in 11 chapters and annexes, and the **Short report** on
3 to 5 pages (@fig-report).

![The report window with the settings on the left, the A4 preview in the middle and the report options on the right.](img/en/30_report_window.png){#fig-report}

## Write the report

1. Click **Report** on the project overview.
2. Choose the **Document**: **Report** or **Short report**.
3. Choose the **Report language**: **Deutsch** or **English**. The whole document follows it:
   texts, tables, chart labels, numbers and dates.
4. Choose the **Recommended variant**: the current results or the results stored with a
   scenario. All other results appear in the comparison of variants.
5. Click **Report details…** and enter what the program cannot know: company, version, date,
   status (Draft, Checked, Released), the people who prepared, checked and released the
   report, the task, the site and the open points. The line under the button says how many
   texts are still missing.
6. Under **Chapters**, tick the optional parts you want. Required parts are locked.
7. Check the **Report preview**: − and + zoom, **Fit width** fits the page.
8. Choose the **Report format**: PDF, HTML or DOCX, and click **Generate report**.

While the status is Draft or Checked, a missing text appears as a marked gap
"[To be completed: …]" (@fig-reportpages). Once Released, empty texts are left out.

![The first two pages of a report: the release table, the project data, chapter 1 with the result, and the site plan of the boreholes.](img/en/31_report_pages.png){width=56%}{#fig-reportpages}

The document, the language, the chapters, the recommended variant and the report details are
stored with the project: save the project after you set them.

**Several BHE systems in one report:** for the results of two or more BHE systems calculated
together, the report window shows one box per BHE system. The ticked systems are reported in full; the other systems are named as
neighbouring systems with their key data.

## Photos and plans

The card **Image documentation** on the page of a BHE system holds its photos and plans:

1. Click **Image documentation** on the system page.
2. Add photos (PNG, JPG) or plans (one page of a PDF), and edit their captions.
3. Change the order with the buttons or by drag and drop.
4. Click **Save**.

The images are stored inside the project file. The report shows them in the annex "Photo
documentation and plans".

A click on the preview, or a double-click in the list, shows an image large in a window of its
own. The images are reduced on import; they are not part of a scenario and not a calculation
input. The annex shows the photos of the reported BHE systems.

## Export

**Export** on the page **Results and borehole layout** or **Optimization results** writes the
borehole positions:

1. Choose the coordinate reference system: WGS 84, ETRS89 / UTM zone 32N or 33N, or DHDN /
   Gauss-Krüger zone 3 or 4. The default is the UTM zone of the site.
2. Choose the file type: GeoJSON, CSV or Shapefile.

Each borehole has its name, system and length, the local X / Y, latitude and longitude, and
the coordinates in the chosen system.

The EPSG codes are 4326 (WGS 84), 25832 and 25833 (UTM) and 31467 and 31468 (Gauss-Krüger).
The local X / Y are metres east and north of the project location, as in the table of the
System configuration. A message names the system used.

**Other exports:** the summary (**Export** in the Summary, chapter 10), the load table and
chart (**Export ▾** on the demand page, chapter 7), every chart and map (**Save** in its tools)
and the optimized positions (**Export layout (GeoJSON)**, chapter 11).

## What the report contains

The report computes nothing new: it reads the run's results, the inputs it used, the load
conversion of the demand page, the pipe distance with its definition and the project location
with its projected coordinates. Both documents put the result first: the number and depth of
the BHEs, the total drilling length, the fluid temperatures and whether the limits are kept.
Every fluid temperature is named at the point the limits apply to, for example "fluid
temperature at the BHE inlet (heat pump outlet)". The Short report gives the result, the
decisive inputs, the method, the proof and the validity conditions.

- **Language**: decimal comma in German, decimal point in English; dates 25.11.2026 /
  2026-11-25; the file name. A project without a choice starts in the language of the program;
  the window itself stays in the language of the program. The report details appear as entered
  (not translated). The notes of the calculation appear in the report's language; results
  saved before this version keep the language they were calculated in, and a line says so.
- **BHE systems in the report**: one box per system with its colour ("BHE system 1 ·
  optimized"). By default every optimized system is ticked, in a joint simulation every
  system; at least one stays ticked. The choice is stored with the project, and the boxes
  follow the results of the recommended variant. The other systems are named as neighbouring
  systems with their key data (calculation, number × depth, fluid temperatures, assessment) in
  the summary, in the table "BHE systems in the project" (chapter 3, whenever the project has
  more than one system), below the variants (chapter 8), in the preconditions of the Short
  report, and grey on the site plans. With two or three systems ticked, the key–value tables
  have one value column per system, the other tables a shaded row with each system's name,
  chapters 4 and 9 a section per system, and the validity conditions those of all systems and
  of each system; the Short report's long-term chart shows each system's fluid temperature at
  its point (the BHE outlet when the points differ). A system is named as on the project
  overview, else by its number.
- **Variants**: the comparison has the number and depth of the BHEs, the BHE distance, the
  flow, the flow regime, the heat pump operation, the cooling, T_min / T_max and the status;
  the recommended variant is marked. Chapter 8 "Variants examined" has one column per variant
  (the recommended one shaded); more than four variants continue in a second table
  "(continued)"; with several systems there is one table per system.
- **Report details…** also hold the place, the scope and assumptions, the list of documents
  (title, issuer, date, use), building use and energy concept, geology and hydrogeology, the
  origin of the heating, hot water and cooling data, the reason for the variants, the
  recommendation, further validity conditions (one per line) and the open points (point,
  responsible, due). The line under the button also shows the status and the version.
- **Chapters**: required are, in the Report, chapters 1, 5, 6, 7, 9, 10 and 11 with the result
  block and the long-term fluid temperatures, in the Short report all five blocks and the
  release. Optional figures: the site plan of the field, an OpenStreetMap overview map (needs
  the internet; off by default), the BHE cross section, a geological profile with the ground
  temperature, the monthly heat extraction and injection, the calculation chain, the layouts of
  the variants, the fluid temperatures and the ground temperature map, the final site plan with
  depths. Annexes: site plan, BHE coordinates (run frame, ETRS89 / UTM, latitude / longitude),
  inputs, simulation parameters, monthly values and peak loads, calculation record, photos and
  plans.
- **Texts**: the groundwater velocity is the heat-transport velocity v; a Darcy velocity q
  entered in the Subsurface page is listed with the factor ("calculated from q: v = 1.73 ·
  q"), entered k_f and i too, and the flow direction as an azimuth ("towards 225° (SW,
  azimuth)"). Free cooling is given as the run's estimate, else the temperature as a planning assumption.
  The heating peaks say whether they include the hot water. The annex table "Fluid temperature
  at peak load" lists the BHE outlet; a note there says when the start-of-month peaks of a
  joint run on a step longer than 1 h are approximate.
- **Validity conditions** are written from the run (minimum flow, ground loads, heat pump
  operation, ground parameters, BHE configuration, operating period, neighbouring systems); add
  your own in the report details. Monthly data without peak loads leaves "peak" and "full-load
  hours" of the energy table empty (a note says why). With a variable flow the regime is given
  at the minimum and at the design flow, each with its Reynolds number. With peaks of the
  monthly table, chapter 9 gives the fluid temperature at the BHE outlet at the peaks of the
  first and the last operating year.
- **Charts** are drawn by the same code as in the results, at their size on the A4 page, with
  the legends outside the plots. The fluid temperatures come as two figures: the whole period
  (by year, with peak markers) and the last year (by month); for a system that operates fewer
  years than the joint run both periods are given ("year a–b of the timeline"). The report
  states the depth of the ground temperature map.
- **Preview**: the PDF exactly as it is saved, page by page, with the running footer (project,
  document, version and status on the left, "Page n of N" on the right). − / + zoom in steps of
  10 % (50 to 200 %); **Fit width** is the default; "A4 preview · n pages" at the right. After
  a change the label "Updating the preview…" shows for a few seconds; the window can be used
  meanwhile. When the preview cannot be made, the label says why.
- **Tables** fit the page: a table too wide is set smaller (8.5 or 7.5 pt) with narrower
  cells; long tables continue on the next page and repeat their header row. The pages are never
  turned to landscape.
- **Generate report** writes PDF (the file of the preview), HTML or DOCX; a change still
  waiting is taken in first. The DOCX has the same content as the PDF; Word sets its own page
  breaks. File names: `<project>_Report_<date>` / `<project>_Short_report_<date>` in English,
  `<project>_Bericht_<date>` / `<project>_Kurzbericht_<date>` in German.

# Library and settings

## Library

The **Library** (list icon in the toolbar, or File > Library…) holds the entries the input
pages offer (@fig-library).

1. Choose the category (1): **Ground materials**, **Grouts**, **Fluids**, **BHE types** or
   **Load templates** (@fig-loadtemplates).
2. Entries supplied with the program can only be viewed.
3. **Add** (2) adds an entry of your own; **Edit** and **Delete** work on your own entries.

![The Library, category Ground materials: (1) the category; (2) Add an own entry.](img/en/32_library_materials.png){width=78%}{#fig-library}

![The Library, category Load templates: the monthly heating and cooling shares of the supplied curves.](img/en/45_library_templates.png){width=78%}{#fig-loadtemplates}

The columns have short headers with symbol and unit, for example λ [W/(m·K)]; the line above
the table and the tool tips of the headers give the full names.

Your own entries are stored on this computer only. A project stores the names and values it
uses, so it computes the same on another computer. The Library is locked while a Subsurface,
BHE or demand page is open. Own load templates can also be saved from the template window
(**Save as load template…**), own materials edited and deleted on the Subsurface page.

For BHE types the column **Pipe distance measured as** shows how the pipe distance is measured;
the form has the same choice under the pipe distance (a Single-U name offers the two "opposite"
definitions). The supplied Double-U types are marked **Centre distance of adjacent pipes**, the
Single-U types **Centre distance of opposite pipes**. Own BHE types saved before this choice
keep that meaning; a Double-U value taken from EED must be re-marked **Centre distance of
opposite pipes** (**Edit**).

## Settings

The **Settings** (gear icon, Ctrl+,) are stored for you on this computer, not in the project
(@fig-settings).

- **Language** (1): English or Deutsch. A report starts in this language; each project's
  report can choose its own.
- **Text size** (2): 100 % (default), 115 % or 130 %. A new size applies to all windows when
  you click **Save**.

![The Settings: (1) Language; (2) Text size.](img/en/33_settings.png){width=50%}{#fig-settings}

The toolbar buttons Library and Settings are hidden while an input page, a results page, the
report or the scenarios are shown: go **Back** to the project overview to use them.

A map keeps its text size until it is drawn again. The program works in SI units.

# Frequent messages and tips

| Message | What it means | What to do |
|---|---|---|
| "The calculation cannot start yet. Please correct these inputs:" | An input of an active system is missing or not valid. | Click **Open summary** and correct the red rows, or untick **Active** for that system. |
| "… is empty. Please enter a value (template value: …)." | A grout or fluid value or the volume flow is empty. | Type the value; the template value is only a hint. |
| "Value is missing" (yellow) | A required field is blank. | Fill it in; it blocks the calculation. |
| "13 fields need attention" | The page has marked fields. | Correct the red and yellow fields. |
| "2 BHEs overlap: move or delete one" | Two boreholes are closer than the borehole diameter. | Move or delete one with **Edit BHE layout**. |
| "… closer than the BHE distance d_min … Calculate anyway?" | Boreholes are closer than d_min. | **Calculate** to accept it, or **Cancel** and move the boreholes. |
| "The groundwater velocity is high (Peclet number …)" | v is above 1·10⁻⁵ m/s. | Check the value; for such sites the note recommends a numerical model. |
| "The groundwater velocity of … m/s … is outside the range the model can represent" | v is above 0.01 m/s. | Check the unit: the field expects the heat-transport velocity in m/s. |
| "Groundwater: v = … acts only in the layers marked as aquifer, … the calculation uses v_eff = …" | The marked layers cover only part of the ground down to the averaging depth. | For information: check the marks in the column Aquifer. |
| "No layer is marked as aquifer. Groundwater acts only in the aquifer layers …" | Groundwater is ticked with a velocity and no layer is marked. | Mark the water-bearing layers, or untick Groundwater; until then the calculation does not start. |
| "Laminar flow in the borehole pipes: Re = …" | The flow is too low for turbulent flow. | Raise the flow if the heat transfer matters. |
| "No initial layout yet. The system design needs one" | A system design has no initial layout. | Click **Initial layout for optimization** in the System configuration. |
| "Unsaved changes" | You leave a page with changes. | **Save**, **Discard** or **Cancel**. |
| "Project not saved" | The file does not hold the latest changes. | **Save project**, unless you want to drop them. |
| A message with **Show Details…** | A run failed. | Read the plain text; send the project file and the run log for support. |

**Tips:**

- A load profile of zeros is not calculated: enter the monthly energies or import a profile.
- Start with a **Length (depth only)** optimization; use a **System design** when the
  positions are free.
- Save results you want to keep as a scenario before you calculate again.
- Save the project often (Ctrl+S): the recovery copy does not replace saving.

# Appendix {-}

## A Terms {-}

| Term | Meaning |
|---|---|
| BHE | Borehole heat exchanger (German: Erdwärmesonde, EWS). |
| BHE system | A field of boreholes with its own inputs. A project has up to three. |
| BHE outlet (heat pump inlet) | The fluid that flows from the boreholes back to the heat pump. |
| BHE inlet (heat pump outlet) | The fluid that flows from the heat pump into the boreholes; in heating the coldest fluid. |
| Mean fluid temperature | The mean of BHE inlet and outlet (as in EED and GHEtool). |
| Limits apply to | The point where T_min and T_max are checked: BHE inlet, BHE outlet or mean. |
| Building load | The heating and cooling demand of the building. |
| Ground load | The heat the BHE field takes from the ground (extraction) or puts into it (injection). |
| COP (SCOP), EER | The coefficient of performance of the heat pump in heating, and of the chiller in cooling. |
| Base load | In the monthly table: the power in the hours of a month outside its peak. |
| Peak load | The highest power of a month, with its duration and position. |
| BHE distance (d_min) | The smallest distance between two boreholes. |
| Property distance | The smallest distance of the boreholes to the property boundary. |
| Property (available area) | The plot of land drawn in the System configuration. |
| Sensor locations | The points on the property boundary where the soil limit is checked. |
| Soil limit | The max. temperature change of the ground at the property boundary. |
| Pilot boreholes | Boreholes that stay where they are in a system design. |
| Initial layout for optimization | The layout a system design starts from, with one region per borehole. |
| Averaging depth | The depth down to which the layers are averaged. |
| Reference depth (optimization) | The averaging depth of an optimization (blank: the start length). |
| T0, qGEO, gradient | The undisturbed ground temperature at the surface, the geothermal heat flux, the rise of the temperature with depth. |
| Heat-transport velocity v | The speed at which groundwater carries heat through the ground; the velocity the calculation uses. |
| Darcy velocity q, k_f, i | Specific discharge q = k_f · i, from the hydraulic conductivity and the hydraulic gradient. |
| Azimuth | The direction the groundwater flows to, in degrees clockwise from north. |
| Iteration | One step of the optimization. |
| Length correction, final check | The check of the optimized layout at its own length, and its last simulation. |
| Joint run | The calculation of several active systems in one shared ground. |
| Scenario | A stored state of the inputs, with or without its results. |
| Permit criteria | Whether the fluid limits and the soil limit are kept. |
| Run notes, run log | The notes of a calculation in the program, and its log file for support. |

## B Keyboard shortcuts {-}

| Key | Action |
|---|---|
| F1 | Help > User manual |
| Ctrl+N | New project (start page) |
| Ctrl+O | Open project |
| Ctrl+S | Save project; in an input page: take the inputs into the project and write the file |
| Ctrl+Shift+S | Save the project under a new name (Save As) |
| Ctrl+, | Settings |
| Esc | Back (with a question when there are unsaved changes) |
| Enter | In an input page: next field. In a small question window: the default button |
| Enter on a button | Clicks the button that has the focus; in a table Enter works as in the table |
| Ctrl+C, Ctrl+V | In a table: copy the selected rows, paste cells from a spreadsheet |
| Delete | In the layer table: delete the selected rows |
| Double-click | On a system name: rename. On a layer: split it. On a layer handle ▶: remove the boundary. On a chart: reset the view |
| Right-click | On the profile: the layer menu. In a table: more actions |
| Mouse wheel | On a chart: zoom around the pointer |

A long check-box text wraps; a click on the text ticks the box. Pop-up windows (tables,
library, manual, report details, run notes) open centred over the program window.

## C Model limits {-}

- **Homogeneous ground.** The layers are averaged, weighted by their thickness, down to the
  averaging depth: the borehole length (simulation), the reference depth or start length
  (optimization) or the final length (final check). Below the layer table the deepest layer
  is extended.
- **Ground temperature.** It rises with depth by the heat flux (qGEO / λ in each layer). A T-log is
  shown for comparison only.
- **Groundwater.** One heat-transport velocity for the whole ground, scaled to the layers
  marked as aquifer (v_eff = v · h_aq / L); the scaled velocity acts uniformly over the
  borehole length, so for strong flow in a thin aquifer the benefit is still overstated. A
  joint calculation uses the smallest v_eff of its BHE systems. Thermal dispersion is not
  modelled, and the borehole wall has one temperature. Notes above 1·10⁻⁵ m/s and 1·10⁻⁴ m/s; refused
  above 0.01 m/s.
- **One design per system.** All boreholes of a system have the same type and the same
  length.
- **Peak loads of the monthly table** are short pulses on the monthly steps, as in EED. The
  lowered base load just before a peak is not checked. A time step longer than 1 h smooths
  the peaks of hourly data.
- **Fluid at the inlet and the mean** are calculated from the outlet with the flow and the
  load of the whole field.
- **Free cooling** is an estimate from one simulation; the covered share can be up to about 9
  percentage points too high.
- **Freezing point** is used for warnings only.
- **Ground temperature map** is for display; the soil limit is read at the sensor locations.
- **Not available yet:** the optimization goals Max. coverage and Cost, the Heat pump page
  and the Sensitivity analysis.
