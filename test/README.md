# OptiGeoS — Testdaten

Beispieldatensätze zum Testen der aktuellen Tool-Version. Alle Dateiauswahl-
Dialoge im Tool öffnen sich automatisch in diesem Ordner.

> Die Projektdateien in diesem Ordner (`Beispielprojekt.optigeos`,
> `stage_checks/*.optigeos`) sind Test- und Referenzprojekte des Repositorys
> (Prüfungen, Bilder des Handbuchs). Das Weitergabepaket
> (`scripts/make_share_zip.py`) enthält sie nicht.

Die Datensätze sind drei Referenzfälle in den Formaten, die die GUI importiert
(Lastprofil als CSV, Geometrie als Lat/Lon-GeoJSON, plus Untergrund-Schichten
und T-Log): ein Feld aus 25 Sonden im 30-m-Raster und eine Freifläche von etwa
80 × 80 m.

```
test/
├── Beispielprojekt.optigeos      ← fertiges Projekt mit zwei Anlagen, direkt öffnen
├── 01_Simulation/                ← 25 Sonden, feste Positionen
├── 02_Laengenoptimierung/        ← 25 Sonden, Ziel „Länge (nur Tiefe)“
├── 03_Systemdesign/              ← nur Freifläche, Ziel „Systemdesign“
├── additional examples/          ← weitere GeoJSON-Dateien zum Import (Sonden, Flächen)
├── checks/                       ← Prüfskripte: in Szenarien gespeicherte Ergebnisse (run_record_check.py), Messpunkte am Flächenrand (sensor_check.py), Bodenkarte einer Anlage: radiale Tabelle und exakter Randwert (soil_lookup_check.py, etwa 3 min), Bodenauswertung gemeinsamer Läufe: separierbare gegen die bisherige Form (soil_separable_check.py, etwa 1–2 min), Fluidwerte der Optimierer an den kritischen Stunden gegen die volle Zeitreihe (fluid_rows_check.py, etwa 3–4 min), Bodenauswertung mit eigener Tiefe je Messpunkt (ungünstigste Tiefe „argmax“, feste Tiefe einer Anlage): separierbare gegen die bisherige Form (soil_depth_check.py, etwa 3–6 min), Startanordnung der Optimierung: Berechnung, gespeicherte Anordnungen, wann sie veraltet ist (start_layout_check.py, etwa 1 min), Konvergenzschwellen (stop_threshold_check.py, etwa 20–30 s; mit --full etwa 9 min), Spitzenlasten der Monatstabelle: Puls gegen die Stundenrechnung und Gradienten (peak_pulse_check.py, etwa 1 min), Spitzenlasten in Simulation, gemeinsamem Lauf und Längensuche (peak_run_check.py, etwa 1 min), Eingabeschlüssel der Testprojekte nach Laden und Speichern des Bedarfsfensters (auch die T2-Schlüssel sparsam), die Monatstabelle und das T2-Bedarfsfenster: Ansicht ändert die Daten nie, Monatsansicht = 730-h-Blöcke, Import-Assistent mit deutscher CSV, Export (CSV, XLSX, PNG/SVG/PDF), Kühlart neuer und alter Lasten, Eingabeprüfung, Monats-COP, Rechenbeispiel Büro 150/60 MWh (demand_key_check.py, etwa 50 s); seit dem Boden- und Durchfluss-Batch: geschichtete Bodentemperatur und eigene Bodenkennwerte je EWS-Anlage im Rechenkern (multipop_soil_pairs_check.py, etwa 2–3 min), variabler Volumenstrom bei fester Spreizung und Laminar-Hinweis (flow_mode_check.py, etwa 3 min), Längenkorrektur und „Vollständig neu optimieren“ (length_correction_check.py, etwa 5 min), eigene Bodenkennwerte je EWS-Anlage in gemeinsamen Läufen (system_soil_check.py, etwa 2 min); seit Batch T2: Projektstandort: Geo-Funktionen (Entfernungen, Startansicht der Karten, Paarprüfung des Sondenabstands und Grenzabstand mit relativer Toleranz an S4_opt2), Ortssuche (URL, Antwort, Fehlercodes, Drosselung, Cache – nur gegen lokale Ports, ohne Internet), Fenster Projektstandort und Neues Projekt/Projektdetails (location_check.py, etwa 20 s), Projektkopf: schreibgeschützte Projektdetails außerhalb des Projektfensters und die Statusschaltfläche der letzten Berechnung (chrome_check.py, etwa 15 s; mit --final zusätzlich die Wortwahl „plant“ / „start layout“ in Code, Übersetzungen, Handbuch, README und KNOWN_ISSUES, keine unfertige Übersetzung und die T2-Ankertexte in app_de.ts), Rohrabstand mit Bezug (Mittelpunkt- oder lichter Abstand, gegenüberliegende oder benachbarte Rohre): Umrechnung, Geometrieprüfung, EWS-Fenster, Bibliothek, Querschnitt und Texte (pipe_spacing_check.py, etwa 10 s), Umrechnung Gebäudelast → Erdlast (bitidentisch zu vor T2 für alle 19 gespeicherten Lasten), Rechenbeispiel Büro 150/60 MWh, Spitzen mit Monatsfaktoren, Import (CSV deutsch/englisch, XLSX, Jahreswerte, Sperrgründe) und Export (demand_model_check.py, etwa 15 s), Karte der Untergrundtemperatur beider Ergebnisfenster: Kachelrechnung, Lage der OpenStreetMap-Hintergrundkarte, Offline-Cache, Zeichnung, Schalter „Hintergrundkarte“ und Fensterlayout (soil_map_view_check.py, etwa 35 s, ohne Internet), GUI-Adapter: Erdlast und demand_from_state bitidentisch zu vor T2, Eingabeschlüssel mit den neuen Schlüsseln, Rohrabstand mit Bezug bis zum Bohrlochwiderstand, Übersicht, Meldung bei unmöglicher Sondengeometrie, Warmwasser aus der Datei (adapter_t2_check.py, etwa 30 s), Sondenabstand und Karten der Anlagenkonfiguration: Paarprüfung mit Toleranz, Markierungen in Tabelle und Karte, Meldungen, Karte der Anlagenseite, wo die Karte öffnet (Berlin/München), map_context des Projektfensters (bhe_distance_check.py, etwa 15 s; die Karte lädt seit T3 das mitgelieferte Leaflet, auch offline), Formulare in 1, 2 oder 3 Spalten (EWS, Simulations- und Optimierungsparameter), Hinweise in den (i), (i) des Untergrunds, Speichern ohne Änderung (form_layout_check.py, etwa 10–20 s; --png ORDNER speichert die Formulare bei 1000 und 1800 px), Bericht und Kurzbericht: Gliederung, Pflichtkapitel, Speichern in project["report"], S5 mit Szenario „Variante B“, Nummerierung, Rohrabstand mit Bezug, Standort, Dezimalkomma, Lücken im Entwurf, Kurzbericht-PDF 3–5 Seiten, Berichtsfenster (report_check.py, etwa 50 s); seit Batch P2: Grundwasser nur in den Grundwasserleitern (v_eff = v · h_aq / L, Endkontrolle, gemeinsame Läufe, Bericht, Testprojekte alle markiert; aquifer_velocity_check.py, etwa 30 s, davon eine Optimierung von S2_length), Bodenkarte mit Punktringen um die Sonden: Punkte, Dreiecke, Zeichnung, Ablesen, Datensatz und S1 (soil_map_rings_check.py, etwa 15–20 s), Wiederherstellungskopie: Schreiben, Löschen und Angebot beim Start (recovery_check.py, etwa 20 s), Pflichteingaben eines Laufs – nie gespeicherte Fenster Untergrund, EWS und Optimierungsparameter, leere oder unlesbare T_min / T_max: Einrichtung des Laufs, Zusammenfassung, beide Grenzwertformulare und die Karten (required_inputs_check.py, etwa 20 s), eine Quelle für Handbuch-Fenster und PDF (die Markdown-Datei je Sprache in `docs/manual/pdf/`, Bilder passen ins Fenster, Inhalts- und Abbildungsverweise, übernommene Inhalte des früheren Programmhandbuchs) (manual_source_check.py, etwa 15 s)
├── gradient_checks/              ← Gradientenprüfung uniformes Modell gegen zentrale Differenzen (uniform_jacobian_fd.py)
└── stage_checks/                 ← Referenzprojekte und Prüfskript (siehe stage_checks/README.md); store_start_layouts.py rechnet die gespeicherten Startanordnungen nach (--check)
```

Jeder Fallordner enthält:

| Datei | Verwendung im Tool |
|---|---|
| `demand_hourly.csv` | Wärme-/Kältebedarf → „Import data from a file“ (8760 Werte, W, Erdlast) |
| `boreholes_latlon.geojson` | Anlagenkonfiguration → EWS-Shapefile importieren |
| `freiflaeche_latlon.geojson` | Anlagenkonfiguration → Polygon-Shapefile importieren |
| `untergrund_schichten.csv` | Untergrund → 🗐 Schichten-Tabelle → Öffnen… |
| `tlog.csv` | Untergrund → T-Log → Aus Datei importieren… |
| `parameters_referenz.yaml` | Referenzwerte (Boden/Fluid/Sonde), nicht direkt importierbar |

Die Geometrie liegt bei Garching b. München (48.2620 N, 11.6680 E), damit der
OpenStreetMap-Hintergrund sinnvoll zentriert ist.

## 1. Schnelltest — fertiges Projekt

1. `python main.py`
2. **Projekt öffnen** → `test/Beispielprojekt.optigeos`
   („Beispiel – 25 Sonden (Garching)“).
3. Das Projekt hat zwei aktive Anlagen mit einem gemeinsamen Untergrund
   (Schichten, Grundwasser, T-Log); Anlage 3 ist leer und nicht aktiv.

   | | Anlage 1 | Anlage 2 |
   |---|---|---|
   | Zeitachse | Jahr 20 → 25 | Jahr 0 → 10 |
   | Berechnung | **Optimierung**, Ziel *Systemdesign (Lage + Tiefe)*, 25 Sonden, Dauer 5 a, max. 20 Iterationen, L_min 50 m (Vorlage), L_max 150 m | **Simulation** |
   | Sonden | 25 Sonden à 120 m (Tabelle: die gespeicherte Startanordnung, siehe unten), Freifläche | 8 Doppel-U-Sonden à 100 m (Tabelle), Freifläche |
   | Lastprofil | reales Stundenprofil (8760 Werte, Erdlast) | Stundenprofil aus `03_Systemdesign/demand_hourly.csv` (8760 Werte, Erdlast) |
   | Durchfluss | 1,2 m³/h je Sonde | aus fester Spreizung 3 K |
   | Zeitschritt | 1 h | gespeichert 20 h: nicht möglich, es wird 24 h verwendet (mit Hinweis) |
   | Randbedingungen | T_min −3 °C, T_max 40 °C, ΔT 2 K, d_min 5 m | nicht erfasst (Vorlage; d_min 8 m wird beim Laden eingetragen, siehe Hinweise); seit Batch P2 T_min 0 °C und T_max 38 °C in den Simulationsparametern |

4. **Berechnung**: Beide Anlagen sind aktiv und haben eine Berechnung gewählt,
   also werden sie **gemeinsam** berechnet (ein gemeinsamer Untergrund, jede
   Anlage in ihren eigenen Jahren; der gemeinsame Zeitschritt ist 1 h).
   Anlage 1 wird optimiert, Anlage 2 simuliert; es öffnet sich das
   Live-Fenster der Optimierung; es zeigt vor der ersten Iteration die
   Startpositionen und ihre Bereiche.  Auf dem Entwicklungsrechner liegt die
   erste Iteration nach etwa 10 Sekunden vor, ein Lauf mit den gespeicherten
   max. 20 Iterationen dauert etwa 45 Sekunden (seit Batch 7, 15.11.2026:
   Fluidwerte nur an den kritischen Stunden, die Startanordnung vorab
   berechnet; vorher etwa 12 … 25 Minuten, vor Batch 6 etwa 30 Minuten).
   Eine gemeinsame Simulation beider Anlagen dauert etwa 10 Sekunden.

   Anlage 1 hat eine gespeicherte **Startanordnung** (Anlagenkonfiguration,
   Abschnitt Sondenfeld, „Start layout for the optimization“: zufälliger
   Start und strömungsgewichtete CVT, 25 Sonden, d_min 5 m, Grundwasser
   1e-7 m/s nach Norden).  Ihre Positionen stehen seit Batch 7 auch in der
   Sondentabelle; vorher stand dort ein 30-m-Raster, das die Optimierung
   nicht verwendete.

Die Lastprofile sind im Projekt eingebettet; das Projekt läuft also auch ohne
die CSV-Dateien (die gespeicherten Dateipfade werden dann nicht gebraucht).

Seit Batch 10 hat Anlage 2 drei Plausibilitätshinweise (gelb, sie sperren
nicht): 5,02 m³/h je Sonde, Spitzen-Erdlast 174,7 W/m und jährlicher
Wärmeeintrag 241,4 kWh/(m·a).  Sie sind berechtigt: 8 Sonden à 100 m mit einem
Lastprofil für etwa 25 Sonden und fester Spreizung 3 K.  Die Karte *Summary*
zeigt deshalb Hinweise („Notes to check“); Anlage 1 hat keine.

Erwartete Größenordnung, wenn beide Anlagen simuliert werden (Anlage 1 auf
*Simulation* umstellen, jede Anlage in ihren Jahren der Zeitachse):
Anlage 1 Austrittstemperatur ca. **9,2 … 21,4 °C** (seit Batch 7 auf den
Positionen der Startanordnung, die enger stehen; auf dem früheren 30-m-Raster
9,2 … 20,5 °C);
Anlage 2 ca. **−1,3 … 51,0 °C** (seit dem 11.11.2026: die oberste Schicht
0–30 m ist „Ton/Schluff, wassergesättigt“ mit gespeichertem λ / cᵥ; das
gemeinsame mittlere λ bis 120 m (tiefste Anlage) ist 2,61 statt
2,91 W/(m·K); vorher wurde die Schicht „Ton“ ohne Werte
weggelassen und es ergaben sich 9,2 … 19,9 und −1,0 … 49,0 °C, vor der
Korrektur des Durchflusses je Sonde vom 10.11.2026 8,5 … 21,6 und
−1,5 … 50,2 °C).  Anlage 2 hat keine
eigenen Randbedingungen (Vorlage: Austritt 0 … 38 °C) und verletzt sie mit
ihrem vollen Lastprofil (für etwa 25 Sonden ausgelegt) schon allein; eine
gemeinsame Optimierung lässt eine solche Grenze einer simulierten Anlage nach
ihrer Vorprüfung mit einem Hinweis fallen (siehe `stage_checks/README.md`).  In
den Stage-Checks (S3) ist die Last von Anlage 2 deshalb auf 35 % skaliert.

## 2. Importtest — Daten von Hand laden

Neues Projekt anlegen und in **Bearbeiten** die Dateien aus einem Fallordner
importieren (Reihenfolge wie in der Tabelle oben). So lässt sich jeder
Import-Pfad einzeln prüfen.

Was eine Berechnung braucht (fehlt etwas, nennt die Übersicht es, und die
Berechnung startet nicht):

- ein **Lastprofil**: importiert, aus einer Vorlage oder als Monatsenergien in
  die Monatstabelle des Fensters Wärme-/Kältebedarf eingetippt (Monatswerte,
  wahlweise mit Spitzenlasten je Monat; siehe Abschnitt 5).  Die alte
  Monatstabelle ohne Einheiten älterer Projekte wird nicht verwendet;
- **Sondenpositionen** für eine Simulation oder eine Längenoptimierung;
- ein **Grundstück** (die verfügbare Fläche, in der Anlagenkonfiguration
  „Property (available area)“) und eine gespeicherte **Startanordnung** für ein
  Systemdesign (Anlagenkonfiguration, Abschnitt Sondenfeld, Knopf „Start layout for the
  optimization“; siehe Abschnitt 3).  Ohne Startanordnung sperrt die Übersicht
  die Berechnung; eine veraltete (Fläche, Sondentabelle, d_min, Abstand zur
  Grundstücksgrenze, Grundwasser oder Nachbarsonden seither geändert) meldet sie
  als Warnung, und die Optimierung startet dann von den Tabellenpositionen mit
  neu berechneten Zellen.  Eine Längenoptimierung ohne Grundstück läuft ohne die
  Bodengrenze an der Grundstücksgrenze (mit Hinweis).

Sperrt eine Eingabe die Berechnung, ist die Karte *Summary* im Projektfenster
rot („Inputs to fix“) und die Karte *Calculation* gesperrt; bei Hinweisen, die
nicht sperren, ist sie gelb („Notes to check“).

Ungewöhnliche Werte (außerhalb der typischen Bereiche in
`data/plausibility_ranges.json`, ein Entwurf zur Durchsicht durch the project partner) markieren
die Formulare gelb mit einem Hinweis: λ / cᵥ der Schichten, Verfüllmaterial,
Fluid, Volumenstrom je Sonde, Sondentiefe, d_min, Abstand zur Grundstücksgrenze,
Min. / Max. Tiefe, Lasten je Meter (nur bei fester Länge, also simulierten
Anlagen) und die Spreizung bei Spitzenlast.  Die Übersicht listet sie als
Hinweise.  Sie sperren weder das Speichern noch die Berechnung.

## 3. Optimierung

| Fall | Ziel in *Bearbeiten → Optimierung* | Was passiert |
|---|---|---|
| `02_Laengenoptimierung` | **Länge (nur Tiefe)** | Positionen bleiben fest, nur die Sondenlänge wird gesucht |
| `03_Systemdesign` | **Systemdesign (Lage + Tiefe)** | Positionen und Länge werden gemeinsam optimiert.  Vorher in der Anlagenkonfiguration (Abschnitt Sondenfeld) „Start layout for the optimization“: Anzahl der Sonden, Modus (zufälliger Start und strömungsgewichtete CVT / CVT ab den Tabellenpositionen / nur die Zellen der Tabellenpositionen), Grundwasser (Schalter, Geschwindigkeit, Richtung wie im Fenster Untergrund) → *Calculate* → *Save*; d_min und den Mindestabstand zur Grundstücksgrenze nimmt das Panel aus dem Abschnitt Sondenfeld.  Die Startpositionen und ihre Zellen (Bereiche, in denen sich jede Sonde bewegen darf) zeigt das Live-Fenster vor der ersten Iteration. |

Die Startanordnung ist ein Vorverarbeitungsschritt: sie wird einmal berechnet
und mit der Anlage gespeichert, nicht bei jedem Lauf.  Die Modi „zufällig“ und
„ab Tabelle“ schreiben die Startpositionen in die Sondentabelle (eine Simulation
rechnet dann mit ihnen); „nur Zellen“ behält die Tabelle.  Das Grundwasser des
Panels geht beim Speichern in den gemeinsamen Untergrund aller Anlagen (mit
Hinweis auf der Karte).  d_min und der Mindestabstand zur Grundstücksgrenze
werden seit Batch 9 nur im Abschnitt Sondenfeld der Anlagenkonfiguration
eingegeben (neue Anlage: d_min 6 m; leerer Abstand = d_min/2, wie bisher).  Die
Optimierung, „Maximum in area“ und die Startanordnung halten beide ein; der
Streifen näher an der Grenze ist auf der Karte schattiert, Sonden darin sind
markiert (eine Warnung unter dem Feld und in der Übersicht, keine Sperre).  Die
Optimierungs-Einstellungen zeigen beide Werte nicht mehr.

Gerechnet wird mit dem Rechenkern `optigeos_v2` (Standard: gekoppeltes
1D-Modell).  Referenzzahlen für diese Fälle stehen in
[`stage_checks/README.md`](stage_checks/README.md); das Skript
`stage_checks/run_checks.py` rechnet die Referenzprojekte ohne Fenster nach.

## 4. Neu seit Batch 12 — zum Ausprobieren mit dem Beispielprojekt

Keine Rechenergebnisse bestehender Projekte ändern sich; neu sind Eingaben,
Anzeigen und Ausgaben.

- **Hilfe** (Batch 17): *Help > User manual* (F1) öffnet das Benutzerhandbuch
  in der Sprache der Oberfläche: denselben Text wie das PDF-Handbuch
  (`docs/manual/pdf/`, mit Bildern), mit Inhaltsverzeichnis oben und Suche.  Die kleinen *i*-Symbole neben den Eingaben (Untergrund, Sonde,
  Anlagenkonfiguration, Wärme-/Kältebedarf, Simulations- und
  Optimierungsparameter, Wärmepumpe) erklären die Eingabe (Maus darüber oder
  Klick).
- **Wärme-/Kältebedarf** (Batch 12):
  - *Warmwasser* (standardmäßig aus): Jahressumme [MWh/a] und eigener COP; die
    Summe wird als konstante Leistung über alle Stunden verteilt, das Erdreich
    liefert Leistung × (1 − 1/COP), addiert zu jedem Wert der Erdlast (auch bei
    einem als Erdlast eingegebenen Profil).  Beispiel: 20 MWh/a mit COP 3 ergibt
    +1,52 kW bei jedem Wert, also 13,3 MWh/a aus dem Erdreich.  Fehlt die Summe
    oder ist der COP kleiner als 1, sperrt die Übersicht die Berechnung.
  - *Repeat the last year*: Daten für die gesamte Simulation, die 2 oder mehr,
    aber nicht alle Betriebsjahre abdecken (z. B. 2 Jahre Stundenwerte bei 5
    Betriebsjahren), werden ergänzt, indem das letzte Jahr wiederholt wird (im
    Diagramm schattiert, Hinweis im Lauf).  Ohne Haken lehnt die Berechnung
    solche Daten ab, wie bisher.
  - Diagramm: positive Werte (Heizen / Entzug) rot, negative (Kühlen /
    Einspeisung) blau; Gebäudelast durchgezogen, Erdlast gestrichelt.
  - Im Vorlagen-Dialog folgen die Summen dem Schalter Gebäudelast / Erdlast.
- **Ergebnisse** (Batch 14), z. B. nach einer gemeinsamen Simulation beider
  Anlagen:
  - Beide Ergebnisfenster: eine Auswahl *Show* (*All systems* oder eine
    Anlage, siehe Abschnitt 6); das Fluidtemperatur-Diagramm wählt die
    Temperaturen (Mittel, Sondeneingang, Sondenausgang).
  - Untergrundtemperaturkarte: Titel und Bericht nennen die Schnitttiefe z;
    *Recompute map* rechnet die Karte des Endzustands in anderer Tiefe, mit
    anderem Puffer oder Gitter neu (nur Anzeige; der Lauf, seine gespeicherte
    Karte und der Bericht bleiben unverändert).
  - Ergebnisfenster: *Results of* zeigt die mit einem Szenario
    gespeicherten Ergebnisse, ohne dessen Eingaben zu laden.
  - Zuschneiden (*Crop*) speichert nicht mehr, sondern zeigt nur den
    gewählten Ausschnitt; *Save* speichert das Diagramm wie angezeigt.  Jedes
    Diagramm hat die Werkzeugleiste.
  - Sondenmarker skalieren mit dem Zoom; ein Klick hebt eine Sonde hervor.
- **Übersicht und Export** (Batch 15):
  - Die Übersicht zeigt jede Schicht (Tiefe, Material, λ, cᵥ, Grundwasser),
    die Wärmestromdichte, Rohr-, Verfüll- und Fluiddaten, den Durchfluss und
    das Warmwasser.  *Open* in jedem Abschnitt öffnet das zugehörige Fenster;
    *Export* speichert die Übersicht als PDF oder HTML (kein Projekt, nicht
    ladbar).
  - *Export* im Ergebnisfenster schreibt die Sondenpositionen (bei einem
    gemeinsamen Lauf aller Anlagen) als GeoJSON, CSV oder Shapefile, im
    gewählten Koordinatensystem: WGS 84 (EPSG 4326), ETRS89 / UTM 32N oder 33N
    (25832, 25833), DHDN / Gauß-Krüger Zone 3 oder 4 (31467, 31468); Vorschlag
    ist die UTM-Zone des Standorts (Garching: 25832).  Je Sonde: Name, Anlage,
    Länge, lokale X/Y, Breite / Länge und die Koordinaten im gewählten System.
  - Ein Import von Flächen oder Sonden in Metern ohne Koordinatensystem (ohne
    `.prj`, GeoJSON ohne `crs`) fragt nach dem System; der Vorschlag „am
    Projektstandort platzieren“ ist das frühere Verhalten.
- **Bericht und Fotos** (Batch 16):
  - Im Berichtsfenster: *Results of* (aktuelle Ergebnisse oder ein Szenario),
    die Vorlagen und die Liste *Report sections*; die Auswahl
    wird mit dem Projekt gespeichert, die Überschriften werden fortlaufend
    nummeriert.  Der Abschnitt Wärme-/Kältebedarf zeigt die Erdlast, wie die
    Berechnung sie verwendet (Gebäudelast umgerechnet, Warmwasser, wiederholtes
    Jahr), mit Entzug und Einspeisung getrennt.
  - Karte *Image documentation* auf der Anlagenseite: Fotos und Pläne (PNG,
    JPG, PDF-Seiten) mit Bildunterschrift und Reihenfolge.  Die Bilder werden auf
    1600 px verkleinert und in der Projektdatei gespeichert (mit *Save
    project*); der Bericht zeigt sie im Abschnitt „Fotodokumentation und Pläne“.
    Sie sind keine Rechengröße und stehen nicht in Szenarien oder
    Protokollen.

## 5. Neu in Batch 13 — Monatstabelle mit Spitzenlasten

Projekte ohne Spitzenlasten rechnen wie bisher: gleiche Zahlen (S1–S4 der
Stage-Checks unverändert) und gleicher Eingabeschlüssel.

- **Monatstabelle** im Fenster Wärme-/Kältebedarf unter dem Diagramm (Knopf
  *Table* blendet sie ein und aus): je Monat für Heizen und Kühlen Energie
  [MWh], Spitze [kW], Dauer [h] (1–729, Standard 6 h), Lage (Monatsende,
  Monatsmitte, Monatsanfang; Standard Monatsende) und die berechnete Grundlast
  (Energie − Spitze × Dauer) / (730 h − Dauer); dazu eine Zeile *Year*.
  - Ohne Profil (neue EWS-Anlage): Energien direkt eintippen; die erste Energie
    legt *Monthly values (1 year)* an.
  - Monatswerte für 1 Jahr (Datei oder Vorlage): Energien änderbar.  Für die
    gesamte Simulation: Jahresauswahl, Energien schreibgeschützt, Spitzen
    änderbar.
  - Stundenwerte (z. B. Beispielprojekt): Tabelle ausgeblendet; eingeblendet
    schreibgeschützt mit Energie und höchster Leistung je Monat.
  - *Relative distribution*: Anteile in %; eine geänderte Jahressumme skaliert
    die zwölf Monate dieser Lastart.
  - Vorlage: die Felder *Heating peak* / *Cooling peak* [kW] und *Duration* [h]
    setzen die Spitze in jedem Monat mit Energie (am Monatsende); Monate, die
    eine Regel verletzen, nennt eine Meldung.
  - Diagramm: ▲ rot Heizspitze, ▼ blau Kühlspitze an Monat und Lage.
- **Regeln:** Spitze ≥ Monatsmittel, Spitze × Dauer ≤ Monatsenergie, Energie
  im Monat, Dauer ganzzahlig 1–729 h, Lage Ende / Mitte / Anfang.  Ein Verstoß
  färbt die Zelle und die Bedarfskarte rot, die Übersicht zeigt eine sperrende
  Zeile *Peak loads*, die Berechnung startet nicht; gespeichert wird trotzdem.
- **Rechnung:** weiter in Monatsschritten mit den Monatsmitteln; jede Spitze
  als kurzer Puls darüber, die Monatsenergie bleibt erhalten; Heiz- und
  Kühlspitzen getrennt (wie EED); während einer Heizspitze pausiert die Kühlung
  des Monats und umgekehrt; Warmwasser läuft weiter.  Min./max.
  Austrittstemperatur (Kennwerte, Grenzprüfung, Optimierungen, Übersicht,
  Bericht) enthalten die Spitzen; die Ergebnisse zeigen zusätzlich den Bereich
  mit den Monatsmitteln, im Tooltip die maßgebende Spitze und Marker im
  Fluiddiagramm (▼ Heizspitze, ▲ Kühlspitze).
- **Feste Temperaturspreizung:** Mit Spitzen wird der Durchfluss an der größten
  Erdlast einschließlich der Spitzen bemessen (deutlich mehr Durchfluss als
  bisher, z. B. S5-ähnlich das 2,9-fache); ohne Spitzen unverändert.

**Spitzenlasten prüfen, Schritt für Schritt** (`stage_checks/S5_monthly_peaks`:
das Sondenfeld von S1, 25 × 120 m, 10 Jahre, Erdlast als 12 Monatswerte aus
dem Stundenprofil von S1 mit 18,2 / 193,1 MWh/a; Spitzen = größter Stundenwert
je Monat, 6 h, April 4 h und Oktober 5 h; Heizspitze im Februar am
Monatsanfang, Kühlspitze im August in der Monatsmitte; erzeugt von
`stage_checks/make_s5_monthly_peaks.py`):

1. `stage_checks/S5_monthly_peaks.optigeos` öffnen, *Heating / cooling demand*:
   7 Heiz- und 12 Kühlspitzen, keine rote Zelle; Februar Heizen *Start of
   month*, August Kühlen *Middle of month*; Marker im Diagramm.
2. *Summary*: Profilzeile „12 monthly values; peaks in 7 heating and 12 cooling
   months“, Zeitschritt mit „… added as short pulses“; keine sperrende Zeile.
3. *Calculation* (Simulation, etwa 5 s): Austritt min. **8,78 °C** (Heizspitze
   Februar, Jahr 1), max. **20,96 °C** (Kühlspitze Juli, Jahr 10); mit den
   Monatsmitteln 11,26 … 17,30 °C; 190 Spitzen (70 Heiz-, 120 Kühlspitzen).
   Das Ergebnisfenster zeigt drei Zeilen (min./max. mit Spitzenlasten, Bereich
   mit Monatsmitteln), der Tooltip nennt die Spitze, das Diagramm die Marker.
4. *Report*: Tabelle „Monatswerte (Erdreich)“, der Satz zum Verfahren,
   „Maximale Entzugsleistung (Erdreich) … (Spitzenlast)“ und die Tabelle
   „Fluidtemperatur bei Spitzenlast“ für Betriebsjahr 1 und 10.
5. Fehler zeigen: im Juli die Kühlspitze auf 1 kW setzen → rote Zelle, Hinweis
   unter der Tabelle („July injection: the peak (1.00 kW) is below the monthly
   mean …“), rote Bedarfskarte, sperrende Zeile *Peak loads* in der Übersicht.
6. Direkte Eingabe: neues Projekt, im Bedarfsfenster ohne Import zwölf
   Energien und einige Spitzen eintippen, speichern, Übersicht und Simulation.
7. Ohne Fenster: `python test/stage_checks/run_checks.py S5` (vergleicht mit
   `expected.json`, zusätzlich `outlet_series_min_C` / `outlet_series_max_C`
   und `peaks`), `python test/checks/peak_pulse_check.py`,
   `python test/checks/peak_run_check.py`, `python test/checks/demand_key_check.py`.

Bekannte Grenzen (Handbuch Abschnitt 7.6, `KNOWN_ISSUES.md`): der Fensteranfang
einer Spitze wird nicht geprüft (wie EED, in S1 etwa 0,03 K); gemeinsame Läufe
auf 3–24-h-Schritten verschieben eine Spitze um bis zu einen Schritt; ältere
Programmversionen übergehen die Spitzen ohne Meldung.

## 6. Testrunde vom 23.11. — was sich geändert hat

Keine Rechenergebnisse ändern sich; geändert sind Fenster und Bericht.

- **Startseite:** unter „Design. Simulate. Optimize.“ steht „Borehole heat
  exchanger systems.“ (deutsch „Erdwärmesondenanlagen.“); die Karte *New
  project* sagt „Create a new project“ („Neues Projekt anlegen“) und wird nicht
  mehr abgeschnitten, auch bei 130 %.
- **Untergrund:** kein Reiter *Chart* mehr, nur der Profil-Editor.
- **Anlagenkonfiguration:** die linke Spalte scrollt für sich, Karte und Tabelle
  behalten die Fensterhöhe; die Knöpfe sind nicht mehr abgeschnitten.
  Erklärungen stehen hinter den *i*-Symbolen; Hinweiszeilen erscheinen nur,
  wenn sie etwas sagen.  Neu: eine Warnung unter dem Abstand zur
  Grundstücksgrenze, solange Sonden näher an der Grenze liegen.
- **Optimierungsparameter:** ohne die grauen Zeilen d_min und Abstand zur
  Grundstücksgrenze (beide nur in der Anlagenkonfiguration).
- **Berechnung:** während einer Optimierung ein drehender grüner Kreis mit
  „Optimization is running…“ statt der langen Hinweisliste (die steht hinter
  *Notes (n)*); das Fortschrittsfenster einer Simulation zeigt nur den
  Schritt.  Kein *Open log* und kein *Help > Open log folder* mehr; die
  Protokolle werden weiter geschrieben (Ordner `logs`).
- **Ergebnisse:** in beiden Ergebnisfenstern eine Auswahl *Show*: *All systems*
  (je Anlage ein Block mit Kennwerten und Grenzmarken, dann alle Anlagen
  zusammen mit dem Boden-ΔT auf der Hülle; der Permit-Test prüft jede Anlage)
  oder eine Anlage.  Probieren mit `stage_checks/S3_multi_simulation.optigeos`:
  *Calculation*, dann *Results*.
- **Bericht:** Diagramme in Druckgröße; die Fluidtemperaturen als zwei
  Abbildungen (ganzer Zeitraum, letztes Jahr nach Monaten); Anlage 2 eines
  gemeinsamen Laufs nennt ihre Betriebsjahre auf der Zeitleiste.

## 7. Neu im Boden- und Durchfluss-Batch

Projekte ohne Schichtentabelle (oder mit einem λ, oder qGEO 0) und mit
Volumenstrom-Eingabe rechnen wie bisher (S4 der Stage-Checks unverändert).
Projekte mit Schichten rechnen bis etwa 0,37 K wärmer, und Optimierungen
korrigieren ihre Länge (siehe `stage_checks/README.md`, Abschnitt „Boden- und
Durchfluss-Batch“).

- **Längenkorrektur:** nach der Optimierung und dem Aufrunden prüft das Programm
  die letzte Anordnung mit der Physik der Endkontrolle (Bodenkennwerte bis zur
  geprüften Länge gemittelt, geschichtete Bodentemperatur, gegebenenfalls
  variabler Volumenstrom) und ändert die Länge in ganzen Metern, die Positionen
  bleiben.  Probieren: `stage_checks/S2_systemdesign.optigeos` optimieren
  (etwa 3 min): Ergebnis 71 m statt 62 m, alle Grenzwerte eingehalten.  Die
  Live-Seite zeigt „Correcting the length for the final check…“ und eine
  gepunktete Linie im Längendiagramm, das Ergebnisfenster die Kennzahl *Length
  correction* „62 → 71 m“ (Tooltip: der Hinweis des Laufs), die Rundungszeile
  heißt dann „Rounded up (optimizer's length)“; der Bericht nennt die Korrektur
  bei „Optimale Sondenlänge“, in einem Absatz und als gestrichelte Linie im
  Konvergenzdiagramm.
- **Vollständig neu optimieren:** Knopf *Re-optimize fully* im Ergebnisfenster
  der Optimierung; nach Bestätigung läuft die Optimierung erneut mit der
  korrigierten Länge als Referenztiefe, ausgehend von den gefundenen Positionen.
  Das Formular Untergrund bleibt unverändert.  Der Knopf ist gesperrt (Grund im
  Tooltip) für ein aus einem Szenario gezeigtes Ergebnis, nach geänderten
  Eingaben, für einen abgebrochenen Lauf und während einer Berechnung.
- **Eigene Bodenkennwerte je EWS-Anlage in gemeinsamen Läufen:**
  `stage_checks/S3_multi_simulation.optigeos` rechnen; die Hinweise nennen je
  EWS-Anlage die Mitteltiefe und λ (120 m und 100 m); zwischen zwei EWS-Anlagen
  gelten die Schichten bis zur geringeren Tiefe.  Das Fenster Untergrund sagt es
  in einem Hinweis, wenn mehrere EWS-Anlagen gemeinsam rechnen.
- **Geschichtete Bodentemperatur:** im Fenster Untergrund knickt die
  gestrichelte Linie an jeder Schichtgrenze; die Zeile Temperaturgradient zeigt
  je Schicht qGEO / λ („38.2 / 28.3 / 19.1 mK/m“ bei S3).
- **Variabler Volumenstrom:** im Fenster Sonde *Fixed temperature spread*
  wählen, Spreizung Heizen und Kühlen eintragen (Kühlen leer = Heizen), *Variable
  flow* ankreuzen, *Minimum flow* (Standard 10 %).  Mit dem Beispielprojekt
  (Anlage 1, Stundenprofil) und 3 K: eine Simulation dauert etwa 16 s statt
  5 s; die Pumpe läuft in 56 % der Stunden; die Ergebnisse zeigen Austritt
  min./max. und *Borehole inlet min. / max. (pump running)* über die Stunden mit
  laufender Pumpe und eine Zeile *Flow: variable …*.  Monats- oder Tageswerte
  (z. B. S5): das Fenster Sonde sagt, dass der konstante Volumenstrom bleibt, der
  Lauf ebenso (Hinweis).
- **Laminar-Hinweis:** bei Re je Rohr unter 2300 warnen das Fenster Sonde, die
  Hinweise des Laufs und die Ergebnisse (gelber Chip).  Das Beispielprojekt und
  die meisten Stage-Check-Projekte (1,2 m³/h je Doppel-U-Sonde mit Glykol) haben
  Re 2126 und zeigen ihn immer.
- **Ohne Fenster:** `python test/checks/flow_mode_check.py`,
  `python test/checks/length_correction_check.py`,
  `python test/checks/system_soil_check.py`,
  `python test/checks/multipop_soil_pairs_check.py` und
  `python test/stage_checks/run_checks.py`.

Bekannte Grenzen (`KNOWN_ISSUES.md`): die Längenkorrektur behält die
Positionen der Optimierung (S2: 71 m statt etwa 70 m bei neuer Optimierung;
`S3_multi_systemdesign` endet bei 110 m); beim Mindestvolumenstrom sind die
Stundenwerte Näherungen.

## 8. Neu in Batch T2

Was sich ändert, steht im Handbuch (`docs/manual/`) und in `README.md` (Abschnitt
„Batch T2“); bekannte Grenzen in `KNOWN_ISSUES.md`.  Die Ergebnisse bestehender
Projekte und alle Stage-Check-Zahlen bleiben gleich: Projekte ohne die neuen
Bedarfs- und Rohrabstand-Schlüssel rechnen wie bisher.  Neu für neue Eingaben:
eine neue Gebäudelast beginnt mit freier Kühlung, ein neu eingetippter
Sondentyp mit dem Rohrabstand als Mittelpunktabstand gegenüberliegender Rohre
(wie EED).

- **Ohne Fenster** (offscreen, ohne Internet, je einmal):
  `python -B test/checks/location_check.py`,
  `python -B test/checks/chrome_check.py` (mit `--final` die Wortwahl und die
  Übersetzungen), `python -B test/checks/pipe_spacing_check.py`,
  `python -B test/checks/demand_model_check.py`,
  `python -B test/checks/soil_map_view_check.py`,
  `python -B test/checks/adapter_t2_check.py`,
  `python -B test/checks/bhe_distance_check.py`,
  `python -B test/checks/form_layout_check.py`,
  `python -B test/checks/report_check.py`.
- `location_check.py`: unter Windows dauert die Ablehnung des geschlossenen
  lokalen Ports etwa 4 s.  `form_layout_check.py` setzt unter Windows selbst
  `QT_QPA_FONTDIR` auf `%WINDIR%\Fonts` (offscreen findet Qt sonst keine
  Schriften, und jeder Text wäre viel zu breit).  `bhe_distance_check.py` setzt
  `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu`.
- `start_layout_check.py` erwartet jetzt die Texte „initial layout“, „system
  configuration“, „BHE distance“ und „neighbouring BHE systems“.

## 9. Neu in Batch T3

Was sich ändert, steht im Handbuch (`docs/manual/`) und in `README.md`
(Abschnitt „Batch T3“); bekannte Grenzen in `KNOWN_ISSUES.md`. Die Ergebnisse
gespeicherter Projekte und alle Stage-Check-Zahlen bleiben gleich (nur
Rundungsunterschiede im Weg des Optimierers, siehe `stage_checks/README.md`).
Alle Prüfungen laufen offscreen (`QT_QPA_PLATFORM=offscreen`,
`QT_QPA_FONTDIR=C:/Windows/Fonts`) und mit eigenem `OPTIGEOS_DATA_DIR`;
`report_output_check.py` und `report_check.py` brauchen außerdem
`QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu`, `location_check.py` läuft ohne diese
Einstellung.

- `core_grad_check.py [--part b,c,d,peaks]` – Längensuche über die Längenspalte
  allein (S2_length mit L_min 10 m: Newton-Schritte, Länge wie vor T3),
  Bodengrenze mit gemeinsamer Tiefe (Mitteltiefe L/2, feste Tiefe) in
  separierbarer Form gegen die bisherige, ungünstigste Tiefe mit
  Bereichserweiterung je Messpunkt und soil_by_time je Lesezeit, Spitzenlasten
  zu ihren wahren Zeiten auf groben gemeinsamen Schritten mit Warnung (etwa
  1,5–2 min).
- `core_speed_check.py [--part cancel,a,e,f,g]` – Abbruchpunkte des Rechenkerns
  (ohne Abbruch bitgleich, Abbruch in Karte und Randwert,
  Mehrpopulationsmodell), Längenkorrektur (Multipol-Reihen einmal je Rohrpaar,
  Speicher der EWS-Lösungen), Coupled 2D mit vielen EWS, Bodenkarten in
  Punktblöcken, Startanordnung mit allen Schwerpunkten auf einmal (Speed-up F) –
  bitgleich bzw. auf Rundungsniveau gegen die Referenzen (etwa 6 min, < 0,8 GB).
- `data_hygiene_check.py [--part
  uitext,lang,notes,crs,paths,settings,lint,xlsx]` – sprachneutrale Hinweise
  (UiText), Darcy-Hilfe und Berichtseinstellungen (Sprache, Anlagen),
  Qt-Standardknöpfe auf Deutsch, Hinweise in Läufen und Datensätzen,
  Koordinatensystem der Lauf-Ordner-Dateien, relative Projektpfade,
  Einstellungs-Vorlage = Standardwerte, pylint-Teilmenge, XLSX-Export (50 Jahre
  stündlich < 15 s) (etwa 1–2 min).
- `ui_base_check.py [--part guard,boxes,wrap,textsize,popup,canvas]` – Rückfrage
  vor dem Verlust von Formulareingaben (`GuardedForm`) und die drei Fragen von
  `leave_guard`, umbrechende Kontrollkästchen (`wrap_check`), Textgröße live
  (`gui/style/live.py`), Platzierung der Pop-ups (`setup_popup`, `popup_scroll`)
  und `quiet_canvases` (etwa 10 s).
- `location_check.py [--native [--offline]] [--png ORDNER]` – seit T3
  zusätzlich: gebündelte Web-Bibliotheken (SHA-256, NOTICE, CSS-Verweise,
  folium-Seite ohne CDN), Kartenprofil mit Festplatten-Cache, Offline-Ortsliste
  (Vorschläge, Adresssuche, Postleitzahlen), Ersatzsuche ohne Suchdienst,
  Hinweis auf fehlende Kacheln, Warten auf das Vorladen, Basiskarte höchstens 7
  Tage nach Ablauf (offscreen etwa 35 s, ohne Internet). Am echten Bildschirm
  (ohne `QT_QPA_PLATFORM`) mit `--native`: Neues Projekt → Auf der Karte wählen…
  → Standort übernehmen → Projekt erstellen, das App-Fenster bleibt bedienbar
  (etwa 25 s, braucht Internet); danach `--native --offline` im selben
  `OPTIGEOS_DATA_DIR`: Kacheln aus dem Cache, Kachel-Hinweis, Vorschläge,
  Ersatzsuche (etwa 40 s).
- `report_output_check.py [--part
  layout,lang,document,fit,pdf,preview,docx,details,requirements]` –
  Berichtsausgabe: A4-Seite und Ränder, PDF-Druck mit Fußzeile „Seite n von N“
  und Hintergrunddrucker, Tabellen passen auf die Seite (Messung in Chromium),
  DOCX aus demselben HTML (Inhaltsgleichheit, Breiten, Fußzeile),
  Berichtssprache Deutsch/Englisch, PDF-Vorschau = gespeichertes PDF,
  Berichtsangaben-Fenster, python-docx in `requirements.txt` (etwa 60 s).
- `backend_t3_check.py [--part cancel,reports,peaks,gw,files]` – Abbruch einer
  Simulation (S1 in jedem Schritt, gemeinsame Simulation S3 in der Bodenkarte:
  kein Ergebnis, Manifest „cancelled“), Live-Meldungen der gemeinsamen
  Längenkorrektur, Hinweise zu Spitzenlasten auf gemeinsamen Zeitschritten,
  Darcy-Geschwindigkeit ohne Einfluss auf Lauf und Eingabeschlüssel, englische
  Texte in Laufordnern, CSV-Spalten mit Koordinatensystem (etwa 2 min).
- `app_shell_check.py [--part startup,project,cancel,textsize,screens,canvas]` –
  Start (Splash vor dem Fenster, Vorwärmen: 16 Module einzeln, Web-Ansicht mit
  dem Kartenprofil zuletzt, Angebot der Wiederherstellungskopien einmal nach dem
  Start, Frage auf „Später“ gestellt), Rückfragen beim Schließen/Öffnen (Projekt,
  Ergebnisse, laufende Berechnung), Abbruchtexte der Simulation, Textgröße live,
  kleine Fenster (Übersicht 1366 × 698, Startseite 1280 × 730, Szenarien 1100 px
  Deutsch 130 % im Unterprozess), kein RuntimeError beim Schließen einer Seite
  mit Diagramm (etwa 1–2 min).
- `form_layout_check.py [--part ...]` – seit T3 zusätzlich: Fragen vor dem
  Verlassen aller Formulare (Speichern/Verwerfen/Abbrechen) in S2_systemdesign
  und im Beispielprojekt, schmale Parameterformulare (100 %/130 %,
  Unterprozess), Spreizungs-Beschriftungen, Anlagenkonfiguration bei 1366 × 698,
  Wärmepumpe, Darcy-Hilfe, Grundwasser aus der Anlagenkonfiguration (etwa 2
  min).
- `opt_page_check.py [--part live,results]` – Optimierungsseite (Iteration 0,
  Endkontrolle im grauen Band, keine Bodenlinie der simulierten Anlage,
  Ergebniskarte, „Details und Hinweise“, kein Bildlauf bei 1366 × 698) mit
  nachgebildeter Rechnung und rechte Leiste der Simulationsergebnisse
  (S3_multi_simulation, EN/DE, 100 %, live 130 % und 130 % in eigenem Prozess;
  dieser endet unter Windows nach bestandenen Prüfungen mit Code 0xC0000005,
  gewertet wird seine Zeile „CHILD_SUMMARY“) (etwa 1,5 min).
- `report_check.py [--part
  outline,settings,calls,lang,texts,documents,english,joint,pdf,window]` – seit
  T3 Bericht und Kurzbericht auf Deutsch und Englisch: Variantentabelle mit
  einer Spalte je Variante, jede Tabelle eingepasst, Grundwasser als
  Wärmetransportgeschwindigkeit, S5 auf Englisch (keine deutschen Wörter,
  Dezimalpunkt, Darcy-Zeile, Spitzenlast-Hinweis), gemeinsamer Lauf
  S3_multi_length (Nachbaranlage, zwei Anlagen mit Spalten und Gruppenzeilen,
  Kurzbericht höchstens 6 Seiten), Berichtsfenster mit S5 und S3 (`--part
  window`: Sprache, EWS-Anlagen, Dateiname, Vorschau zweier Anlagen über 1,5 MB)
  (etwa 35 s ohne window, window etwa 40 s).
- `chrome_check.py --final` prüft seit T3 auch die deutschen Ankertexte der
  T3-Fenster (Rückfragen, Abbruch, Ergebniskarte, Berichtsfenster) und fragt die
  laufende Optimierung über `leave_guard.ask_stop_calculation` ab.
  `system_soil_check.py` erwartet seit T3 im Fall mit eigenen Grenzen 6
  Live-Meldungen (das Ergebnis am Ende noch einmal).

## 10. Neu in Batch P2

Was sich ändert, steht im Handbuch (`docs/manual/pdf/`) und in `README.md`
(Abschnitt „Batch P2“); bekannte Grenzen in `KNOWN_ISSUES.md`.  Die
Stage-Check-Zahlen bleiben gleich bis auf `soil_dT_max_K` von S1 und S5 (Karte
mit Punktringen, +0,021 / +0,017 K, innerhalb der Toleranz; siehe
`stage_checks/README.md`).  Die Testprojekte haben alle Schichten als
Grundwasserleiter markiert.  Alle Prüfungen laufen offscreen mit eigenem
`OPTIGEOS_DATA_DIR` wie in Abschnitt 9.

- `aquifer_velocity_check.py [--part profile,final,run,joint,report,stage]` –
  Grundwasser nur in den Grundwasserleitern: v_eff = v · h_aq / L bei der
  Mittelungstiefe, erneut bei der Endlänge (Endkontrolle, Längenkorrektur),
  eine Geschwindigkeit in gemeinsamen Läufen, Bericht, Testprojekte alle
  markiert (etwa 30 s, davon eine Optimierung von S2_length).
- `soil_map_rings_check.py` – Punktringe um die Sonden und Gitter dazwischen
  (erster Ring an der Bohrlochwand, 16 bzw. 8 Punkte je Ring, Budget), Dreiecke,
  Zeichnung mit tricontourf und Ablesen, Datensatz hin und zurück, alte Karten
  wie bisher, S1 mit 1,3076 K (etwa 15–20 s).
- `recovery_check.py` – Wiederherstellungskopie (Entscheidung 15): keine Kopie
  ohne Änderung, Zeitgeber 5 min, Kopie nach einer Änderung (Inhalt wie beim
  Speichern, nicht in den zuletzt geöffneten Projekten, Projektdatei
  unverändert), vor Simulation und Optimierung, gelöscht nach Speichern und nach
  Schließen mit „Nicht speichern“; Kopien eines Unterprozesses ohne normales
  Ende (neueste zuerst, nicht die laufende Kopie, keine unlesbare); Angebot beim
  Start: Später, Wiederherstellen (mit und ohne Projektdatei), Kopie löschen;
  Texte der Frage (etwa 20 s).
- `required_inputs_check.py [--part setup,summary,forms]` – Pflichteingaben
  eines Laufs (Entscheidung 17a erweitert): nie gespeicherte Fenster Untergrund,
  EWS und Optimierungsparameter, leere oder unlesbare T_min / T_max: Einrichtung
  des Laufs, Zusammenfassung, beide Grenzwertformulare und die Karten (etwa
  20 s).
- `manual_source_check.py` – eine Quelle für Handbuch-Fenster und PDF
  (Entscheidung 13): die Markdown-Datei je Sprache in `docs/manual/pdf/`, Bilder
  passen ins Fenster, Inhalts- und Abbildungsverweise, übernommene Inhalte des
  früheren Programmhandbuchs (etwa 15 s).
- **Ohne Fenster:** `python -B test/checks/aquifer_velocity_check.py`,
  `python -B test/checks/soil_map_rings_check.py`,
  `python -B test/checks/recovery_check.py`,
  `python -B test/checks/required_inputs_check.py`,
  `python -B test/checks/manual_source_check.py`.

## Hinweise


- Das Lastprofil ist eine **Erdlast** (Entzug/Einspeisung in W) und für ein Feld
  von ca. 25 Sonden ausgelegt. Bei deutlich weniger Sonden steigen die
  Fluidtemperaturen entsprechend.
- `Max. Iterationen` in den Optimierungs-Einstellungen: ohne gespeicherten Wert
  gilt der Standard des Rechenkerns, 150.  Das Beispielprojekt speichert für
  Anlage 1 den Wert 20, damit ein Testlauf kurz bleibt (das Ergebnis ist dann
  meist *nicht konvergiert*).
- Die Konvergenzschwellen darunter (Längenänderung 0,5 m, Lageänderung 0,1 m;
  leeres Feld = Standard, 0 = aus) beenden einen Lauf vorher, wenn sich in zwei
  aufeinanderfolgenden Iterationen keine Länge um 0,5 m oder mehr ändert,
  keine Sonde um 0,1 m oder mehr verschiebt und alle Grenzwerte (0,02 K)
  eingehalten sind; das Ergebnis gilt dann als *konvergiert*.  Die
  Längensuche einer einzelnen Anlage endet, sobald die Länge auf die
  Längenschwelle genau bekannt ist.
- `Min. Tiefe` in den Optimierungs-Einstellungen ist die untere Grenze der
  optimierten Länge; ohne gespeicherten Wert gilt 50 m aus der Vorlage.  Hält
  schon diese Tiefe alle Grenzwerte ein, endet die Optimierung dort (so
  `S2_length` in den Stage-Checks); bei einer einzelnen Anlage sagt das
  Ergebnis dann, dass auch eine kürzere Sonde sie einhalten könnte.
- Ältere Projekte (vor Batch 4, damals Min. Tiefe 10 m aus der Vorlage) mit
  einer gespeicherten `Max. Tiefe` von 50 m oder weniger und ohne `Min. Tiefe`
  starten keine Optimierung mehr: die Projektübersicht markiert die Min. Tiefe
  („Muss größer als 0 und kleiner als die max. Tiefe sein“) und sperrt die
  Berechnung.  Abhilfe: in den Optimierungs-Einstellungen eine kleinere
  `Min. Tiefe` eintragen (z. B. die früheren 10 m).
- Projekte früherer Versionen (Projektversion 0.1; auch `Beispielprojekt.optigeos`
  und die Stage-Check-Projekte) rechnen wie bisher: beim Laden werden die
  damaligen Werte eingetragen, wo nichts gespeichert ist (d_min 8 m, Tiefe der
  Bodenrandbedingung einer Optimierung L/2, keine Bodenprüfung einer Simulation,
  deren Untergrundtemperaturkarte aus war, die frühere Zeitachse; auch in den
  Szenarien).  Projekte vor Version 0.3 werden mit ausgeschaltetem
  Warmwasser geladen (Summe und COP bleiben erhalten), weil frühere Versionen es
  zwar speicherten, aber nicht rechneten.  Gespeichert wird das Projekt dann als
  Version 0.3.  Neue Anlagen beginnen mit d_min 6 m, der ungünstigsten Tiefe je
  Messpunkt (Gleichförmiges Modell: L/2) und 50 Betriebsjahren.
- Die Fluidgrenzen gelten für die Austrittstemperatur der Sonde.  Die
  Bodengrenze an der Grundstücksgrenze prüft eine Simulation seit Batch 8 auch
  ohne Untergrundtemperaturkarte (eigene Karte „Soil temperature limit“ in den
  Simulationsparametern).
- Die Ziele „Kosten“ und „max. Deckungsgrad“ sind noch nicht verfügbar: sie sind
  ausgegraut, und eine Anlage, die eines davon gespeichert hat, startet keine
  Optimierung (die Übersicht sperrt die Berechnung).
- Bodenkennwerte (seit Batch 11): eine Simulation mittelt λ und cᵥ der Schichten
  über die Sondenlänge.  Eine Optimierung mittelt bis zur „Reference depth
  (optimization)“ im Fenster Untergrund (leer, der Standard: die Startlänge);
  die Längenkorrektur und die Endkontrolle (Simulation der letzten Anordnung)
  mitteln erneut bei der Länge, die sie prüfen.  Ergebnisse und Bericht nennen
  beide Tiefen; verletzt erst die Endkontrolle noch einen Grenzwert, warnen sie.
  In gemeinsamen Läufen mittelt jede EWS-Anlage bis zu ihrer eigenen Tiefe
  (seit dem Boden- und Durchfluss-Batch; vorher bis zur tiefsten Anlage).
  Reicht die Schichtentabelle nicht so tief, wird die tiefste Schicht
  verlängert (Hinweis im Fenster Untergrund, Zeile in Übersicht und Bericht).
  Deshalb ändern sich einige Stage-Check-Werte (siehe `stage_checks/README.md`,
  Abschnitte „Batch 11“ und „Boden- und Durchfluss-Batch“).  Seit Batch P2
  wirkt Grundwasser nur in den als Grundwasserleiter markierten Schichten
  (v_eff = v · h_aq / L, wie λ gemittelt und bei der Endlänge erneut geprüft);
  Grundwasser ohne markierte Schicht sperrt die Berechnung.
- Optimierte Längen werden vor der Endkontrolle und dem Bericht auf ganze Meter
  aufgerundet (nie über die Max. Tiefe; Schalter in den
  Optimierungs-Einstellungen, standardmäßig an); die Ergebnisse sagen, um wie
  viel.
- Fluide haben einen Gefrierpunkt (Fenster Sonde und Bibliothek; Wasser 0 °C,
  MEG 25 % −10,8 °C, MPG 25 % −10,9 °C, interpoliert).  Ergebnisse, Übersicht und
  Bericht warnen, wenn die niedrigste Fluidtemperatur darunter fällt oder ihm
  näher als 1 K kommt.  Gerechnet wird damit nicht.
- Jede Anlage hat eine Farbe (Farbfeld neben *Edit* im Anlagenfeld der
  Projektübersicht); Zeitachse, Karten, Ergebnisfenster, Anlagenseite und das
  Layout-Bild im Bericht übernehmen sie.  Sie ist keine Rechengröße.
- Die Textgröße (100, 115 oder 130 %) steht in den Einstellungen und gilt seit T3 sofort in allen offenen Fenstern.  Statt der Menüs „Home“ und „Project“ gibt es die Knöpfe
  *Start page* (Projektübersicht) und *Back to project* (Startseite).
