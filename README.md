# OptiGeoS BHE Planning Tool

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25195800.svg)](https://doi.org/10.5281/zenodo.25195800)

OptiGeoS is a desktop program for planning borehole heat exchanger (BHE) fields for shallow
geothermal energy.  You describe the subsurface, the borehole heat exchanger, the property and
the borehole layout on a map, and the heating and cooling demand of the building.  OptiGeoS
then

- simulates the fluid and ground temperatures over the operating years,
- optimizes the borehole length for fixed positions, or the positions and the length together,
  while keeping the fluid temperature limits and the limit of the ground temperature change at
  the property boundary,
- calculates several BHE systems of one project together in a shared ground, for example
  neighbouring systems on adjacent properties, with groundwater flow,
- writes a full report and a short report (PDF, HTML, DOCX; German or English) and exports the
  borehole positions (GeoJSON, CSV, Shapefile).

The program is available in English and German.

## System requirements

- Windows 10 or 11 (64-bit) for the installation package.  Running from source needs only
  Python and the packages below; it is tested on Windows.
- Python 3.11 or newer (tested with Python 3.13).
- About 1.5 GB of free disk space for the program and its Python packages.
- An internet connection for the installation, the background maps (OpenStreetMap) and the
  online address search.  Without a connection the program calculates as usual; the address
  search then offers the towns and postal codes of Germany, Austria and Switzerland.
- A screen of at least 1536 × 864 pixels (1920 × 1080 recommended).

## Installation

### Windows: installation package

1. Download the file `OptiGeoS_…_windows.zip` of the latest release from the **Releases**
   page of this repository.
2. Unzip it to a folder you can write to, for example `Documents\OptiGeoS`.
3. Install Python 3.13 from https://www.python.org/downloads/ and tick **Add python.exe to
   PATH** in the Python installer.
4. Double-click `install_windows.bat` in the unzipped folder.  It creates a Python environment
   in the folder `.venv`, installs the packages (a few minutes) and puts an **OptiGeoS**
   shortcut on the desktop and in the Start menu.
5. Start OptiGeoS with the shortcut.  `start_optigeos.bat` starts it with a console window
   that shows error messages.

To update, unzip the new version to a new folder and run `install_windows.bat` there.  Your
projects (`*.optigeos` files) and your own library entries are kept.

### From source

```
git clone https://github.com/SHalilovic/OptiGeoS-Tool.git
cd OptiGeoS-Tool
python -m venv .venv
.venv\Scripts\activate            (Windows; on Linux or macOS: source .venv/bin/activate)
python -m pip install -r requirements.txt
python main.py
```

`requirements-lock.txt` lists the exact versions the program was tested with.  The optional
package `numba` makes the "Maximum in area" layout faster: `python -m pip install numba`.

## First steps

1. On the start page click **New project**, enter a name and set the project location with
   **Choose on map…**, then click **Create project**.
2. In the project overview tick **Active** for BHE system 1 and choose **Simulation** or
   **Optimization**; then click the pencil (**Edit**) of the system.
3. Fill in the cards of the system page: **Subsurface**, **BHE**, **System configuration**
   (draw the property on the map, cut out buildings, place the boreholes, for example with a
   layout template), **Heating / cooling demand** and **Simulation parameters** or
   **Optimization parameters**.
4. Go **Back** to the project overview.  **Summary** lists what is still missing; then click
   **Calculation**.
5. Look at the **Results**, write the **Report**, and save the project with **Save project**.

## User manual

- English: [`docs/manual/OptiGeoS_User_Manual.pdf`](docs/manual/OptiGeoS_User_Manual.pdf)
- German: [`docs/manual/OptiGeoS_Benutzerhandbuch.pdf`](docs/manual/OptiGeoS_Benutzerhandbuch.pdf)

In the program: **Help > User manual** (F1) and **Help > User manual (PDF)**.

Developers find the program's structure, the checks and the translations in
[`docs/DEVELOPER_GUIDE.md`](docs/DEVELOPER_GUIDE.md).

## Team

Smajil Halilovic (TUM), Oliver Heinzel (TUM), Syed Bilal Haider (TUM), Petr Novak (geoENERGIE
Konzept GmbH), Konstanze Zschoke (geoENERGIE Konzept GmbH), Mona Ribbers (BauGrund Süd
ErdEnergie Management GmbH), Lena Frühschütz (BauGrund Süd ErdEnergie Management GmbH),
Muhammad Asad (TUM), Kai Zosseder (TUM), Moke Rao (TUM), Thomas Hamacher (TUM), Michael Ulbrich
(TUM); TUM: Technical University of Munich.  The copyright note: [`AUTHORS.md`](AUTHORS.md).

## Funding

OptiGeoS was developed within the joint research project OptiGeoS – Optimization of
Closed-Loop Shallow Geothermal Systems, funded by the German Federal Ministry for Economic
Affairs and Energy (BMWE) on the basis of a decision by the German Bundestag (grant number
03EE4053).  Partners: Technical University of Munich, geoENERGIE Konzept GmbH, BauGrund Süd
ErdEnergie Management GmbH.

## Publications

- O. Heinzel, S. Halilovic, T. Hamacher, M. Ulbrich (2026): Fast Gradient-Based Framework for
  Spatial and Length Optimization of Geothermal Borehole Fields.  arXiv:2611.30496,
  https://doi.org/10.48550/arXiv.2611.30496
- O. Heinzel, S. Halilovic, T. Hamacher, M. Ulbrich (2026): Optimization of Closed-Loop
  Shallow Geothermal Systems Using Analytical Models.  Proceedings, 51st Workshop on Geothermal
  Reservoir Engineering, Stanford University, Stanford, California, February 9–11, 2026,
  SGP-TR-230.  https://pangea.stanford.edu/ERE/pdf/IGAstandard/SGW/2026/Heinzel.pdf (also
  arXiv:2603.24957, https://doi.org/10.48550/arXiv.2603.24957)

## How to cite

If you use OptiGeoS in a publication, please cite the paper and the software:

> Heinzel, O., Halilovic, S., Hamacher, T., & Ulbrich, M. (2026). Fast gradient-based framework
> for spatial and length optimization of geothermal borehole fields. arXiv preprint
> arXiv:2611.30496. https://doi.org/10.48550/arXiv.2611.30496

> Halilovic, S., Heinzel, O., Haider, S. B., Novak, P., Zschoke, K., Ribbers, M., Frühschütz,
> L., Asad, M., Zosseder, K., Rao, M., Hamacher, T., & Ulbrich, M. (2026). OptiGeoS BHE
> Planning Tool [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.25195800

The DOI stands for all versions; each version has its own DOI on Zenodo.

GitHub's **Cite this repository** button (from [`CITATION.cff`](CITATION.cff)) gives these in
other formats.

```bibtex
@misc{heinzel2026optigeos,
  author        = {Heinzel, Oliver and Halilovic, Smajil and Hamacher, Thomas and Ulbrich, Michael},
  title         = {Fast Gradient-Based Framework for Spatial and Length Optimization of Geothermal Borehole Fields},
  year          = {2026},
  eprint        = {2611.30496},
  archivePrefix = {arXiv},
  primaryClass  = {math.OC},
  doi           = {10.48550/arXiv.2611.30496}
}

@software{halilovic2026optigeostool,
  author  = {Halilovic, Smajil and Heinzel, Oliver and Haider, Syed Bilal and Novak, Petr and Zschoke, Konstanze and Ribbers, Mona and Frühschütz, Lena and Asad, Muhammad and Zosseder, Kai and Rao, Moke and Hamacher, Thomas and Ulbrich, Michael},
  title     = {OptiGeoS BHE Planning Tool},
  year      = {2026},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25195800},
  url       = {https://github.com/SHalilovic/OptiGeoS-Tool}
}
```

## Contact

OptiGeoS Project Team.  Contact: Smajil Halilovic (smajil.halilovic@tum.de).

## Licence

OptiGeoS BHE Planning Tool is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software Foundation,
either version 3 of the License, or (at your option) any later version (GPL-3.0-or-later); see
[`LICENSE`](LICENSE).  It is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR
PURPOSE.

*This licence is preliminary and will be reviewed; it will most likely be updated in a future
release.*

The third-party libraries, data and online services the program uses keep their own licences:
see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).  Map data © OpenStreetMap
contributors.
