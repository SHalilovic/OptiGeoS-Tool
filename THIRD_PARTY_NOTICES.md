# Third-party notices

OptiGeoS BHE Planning Tool is licensed under the GNU General Public License, version 3
or (at your option) any later version (GPL-3.0-or-later); see [`LICENSE`](LICENSE).
*This licence is preliminary and will be reviewed; it will most likely be updated in a
future release.*

The tool uses the components below.  Each keeps its own licence; the licence texts come
with the components (the Python packages in their installed `*.dist-info` folders, the
bundled files next to them in this repository).

## Python packages

Installed from PyPI with `requirements.txt` (not part of this repository).  Versions: the
ones the tool was tested with.

| Package | Version | Licence |
|---|---|---|
| PySide6 (Qt for Python) with Qt 6 and Qt WebEngine | 6.10.2 | LGPL-3.0-only (or GPL-2.0-only / GPL-3.0-only); Qt WebEngine contains Chromium, whose components have their own (mostly BSD-style) licences |
| numpy | 2.3.1 | BSD-3-Clause |
| scipy | 1.16.0 | BSD-3-Clause |
| pandas | 3.0.1 | BSD-3-Clause |
| openpyxl | 3.1.5 | MIT |
| shapely (with GEOS) | 2.1.2 | BSD-3-Clause (GEOS: LGPL-2.1) |
| geopandas | 1.1.3 | BSD-3-Clause |
| pyogrio (with GDAL) | 0.12.1 | MIT (GDAL: MIT) |
| pyproj (with PROJ) | 3.7.2 | MIT (PROJ: MIT) |
| Pint | 0.25.3 | BSD-3-Clause |
| PyYAML | 6.0.3 | MIT |
| matplotlib | 3.10.3 | Matplotlib License (PSF-based) |
| folium | 0.20.0 | MIT |
| branca | 0.8.2 | MIT |
| python-docx | 1.2.0 | MIT |
| lxml (with libxml2 / libxslt) | 6.1.3 | BSD-3-Clause (libxml2, libxslt: MIT) |
| numba, optional (with llvmlite) | 0.66.0 | BSD-2-Clause (llvmlite: BSD-2-Clause and Apache-2.0 WITH LLVM-exception) |

Packages these bring along: Jinja2 and MarkupSafe (BSD-3-Clause), requests
(Apache-2.0), urllib3 (MIT), idna (BSD-3-Clause), charset-normalizer (MIT), certifi
(MPL-2.0), Pillow (MIT-CMU), fonttools (MIT), contourpy (BSD-3-Clause), kiwisolver
(BSD-3-Clause), cycler (BSD-3-Clause), pyparsing (MIT), python-dateutil (Apache-2.0 or
BSD-3-Clause), tzdata (Apache-2.0), six (MIT), packaging (Apache-2.0 or BSD-2-Clause),
typing_extensions (PSF-2.0), et_xmlfile (MIT), xyzservices (BSD-3-Clause), flexcache and
flexparser (BSD-3-Clause), platformdirs (MIT).

## Web libraries bundled for the maps (`gui/resources/web/`)

Unchanged copies, each with its licence file; `gui/resources/web/NOTICE.txt` lists the
sources and copyright lines.

| Library | Version | Licence |
|---|---|---|
| Leaflet | 1.9.3 | BSD-2-Clause |
| Leaflet-Geoman Free | 2.17.0 | MIT |
| jQuery | 3.7.1 | MIT |
| Bootstrap (with Popper) | 5.2.2 | MIT |
| Leaflet.awesome-markers | 2.0.2 | MIT |
| Font Awesome Free | 6.2.0 | icons CC BY 4.0, fonts SIL OFL 1.1, code MIT |
| folium `leaflet.awesome.rotate.css` | 0.20.0 | MIT |

## Data bundled (`data/places/`)

Towns and postal codes of Germany, Austria and Switzerland for the address search without
internet, made from GeoNames data (https://www.geonames.org), licensed under Creative
Commons Attribution 4.0 (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/).
`data/places/NOTICE.txt` names the source files and the changes made.

## Online services used while the tool runs (not bundled)

- **Map tiles:** `https://tile.openstreetmap.org`.  Map data © OpenStreetMap
  contributors, available under the Open Database License (ODbL 1.0,
  https://www.openstreetmap.org/copyright).  Every map shows this attribution.  The use
  of the tile server is subject to the OpenStreetMap Foundation's Tile Usage Policy
  (https://operations.osmfoundation.org/policies/tiles/): normal interactive use only,
  no bulk downloading.
- **Address search:** `https://nominatim.openstreetmap.org`.  Results © OpenStreetMap
  contributors (ODbL 1.0); the use is subject to the Nominatim Usage Policy
  (https://operations.osmfoundation.org/policies/nominatim/): at most one request per
  second, no bulk geocoding.

## Computation core (`optigeos_v2/`)

The research code OptiGeoS v2 of the OptiGeoS project, included with the permission of
its authors; see [`optigeos_v2/VENDORED.md`](optigeos_v2/VENDORED.md).
