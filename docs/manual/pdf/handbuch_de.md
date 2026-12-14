---
title: OptiGeoS – Benutzerhandbuch
subtitle: Planung von Erdwärmesondenfeldern
version: Stand: Dezember 2026
---

# Einleitung

Dieses Handbuch zeigt Schritt für Schritt, wie Sie mit OptiGeoS ein Feld von Erdwärmesonden (EWS) planen: vom neuen Projekt über die Eingaben bis zu Ergebnis und Bericht. Jedes Kapitel nennt den Zweck des Schritts, die Handgriffe in nummerierten Schritten und zeigt das zugehörige Fenster. Die roten Nummern auf den Bildern erklärt die Bildunterschrift.

Die Bilder zeigen ein Beispielprojekt „Beispiel – 25 Sonden (Garching)“. Für einzelne Bilder wurden Eingaben geändert, damit eine Meldung sichtbar wird; die Bildunterschrift sagt das dann.

## Was OptiGeoS berechnet

Für jede EWS-Anlage geben Sie ein, wo gebohrt werden kann (Grundstück und Sondenpositionen), wie der Untergrund aufgebaut ist, welche Sonde und welches Wärmeträgerfluid verwendet werden und wie viel Wärme das Gebäude braucht oder abgibt. OptiGeoS berechnet daraus die Temperatur des Fluids in den Sonden und die Temperatur im Untergrund über alle Betriebsjahre und vergleicht sie mit Ihren Grenzwerten.

- **Simulation**: Die Anlage wird so gerechnet, wie sie eingegeben ist (Positionen, Sondentiefe, Last). Das Ergebnis sagt, ob die Grenzwerte eingehalten werden.
- **Optimierung**: OptiGeoS sucht die kleinste gesamte Sondenlänge, die alle Grenzwerte einhält. Bei **Länge (nur Tiefe)** bleiben die Positionen fest; bei **Systemdesign (Lage + Tiefe)** werden Positionen und Länge gemeinsam bestimmt.
- **Mehrere Anlagen**: Ein Projekt hat bis zu drei EWS-Anlagen im selben Untergrund. Jede aktive Anlage ist Teil jeder Berechnung; ihre Sonden beeinflussen die der anderen Anlagen.

**Das gekoppelte Modell in Kürze.** OptiGeoS rechnet die Sonde (Fluid, Rohre, Verfüllung) und den umgebenden Untergrund gemeinsam. In jedem Zeitschritt bestimmt es, wie viel Wärme jede Sonde in jeder Tiefe mit dem Untergrund austauscht. Daraus folgen die Fluidtemperatur am Sondeneingang und am Sondenausgang und die Temperatur im Untergrund, auch an der Grundstücksgrenze. Benachbarte Sonden beeinflussen sich gegenseitig; Grundwasser trägt Wärme ab oder heran. Das empfohlene Modell **Gekoppelt 1D** lässt die Wärmelast mit der Tiefe variieren; **Gekoppelt 2D** zusätzlich von Sonde zu Sonde (genauer in dichten Feldern, aber langsamer). Nach einer Optimierung prüft OptiGeoS die endgültige Anordnung noch einmal (Längenkorrektur und Endkontrolle, Kapitel 9.3).

> Hinweis: **Grenzen des Modells.** Der Untergrund wird mit Mittelwerten seiner Schichten gerechnet. Grundwasser wirkt nur in den als Grundwasserleiter markierten Schichten: Die Berechnung skaliert die Geschwindigkeit auf v_eff = v · h_aq / L (h_aq: die markierte Mächtigkeit bis zur Mittelungstiefe L). Alle Sonden einer Anlage haben denselben Typ und dieselbe Länge. Spitzenlasten werden wie in EED als kurze Pulse gerechnet. Wärmepumpe, Sensitivitätsanalyse und die Ziele max. Deckungsgrad und Kosten sind noch nicht verfügbar. Einzelheiten: Anhang C.

## Installation und Start

OptiGeoS läuft unter Windows mit Python (getestet mit Python 3.13). Die Einrichtung ist einmalig:

1. Entpacken Sie den Programmordner an einen Ort Ihrer Wahl, zum Beispiel unter Dokumente.
2. Installieren Sie Python 3.13 von python.org; setzen Sie im Installationsprogramm das Häkchen bei „Add python.exe to PATH“.
3. Doppelklicken Sie im Programmordner auf `install_windows.bat`. Das Skript legt im Ordner `.venv` eine eigene Python-Umgebung an, installiert die Pakete (einige Minuten, einmal Internet nötig) und legt die Verknüpfung **OptiGeoS** auf dem Desktop und im Startmenü an. Nach einem Update des Programmordners führen Sie es erneut aus.
4. Starten Sie OptiGeoS mit der Verknüpfung **OptiGeoS**. Die Startseite öffnet sich (Kapitel 2).

> Tipp: `start_optigeos.bat` startet OptiGeoS mit einem Konsolenfenster, das Fehlermeldungen zeigt. Das hilft, wenn das Programm nicht startet.

Hilfe gibt es im Menü **Hilfe** (@fig-help), hinter den kleinen **i**-Symbolen neben vielen Feldern (Mauszeiger darauf oder anklicken) und in den Meldungen, die sagen, was zu tun ist.

![Menü Hilfe. (1) Benutzerhandbuch (PDF) öffnet dieses Handbuch als PDF-Datei; Benutzerhandbuch (F1) zeigt das Handbuch im Programm, mit Suchfeld.](img/de/38_help_menu.png){width=50%}{#fig-help}

## Der Arbeitsablauf in Kürze

1. Ein Projekt anlegen und den Projektstandort setzen (Kapitel 2).
2. In der Projektübersicht die EWS-Anlagen wählen: **Aktiv** und **Simulation** oder **Optimierung** (Kapitel 3).
3. Je Anlage die Fenster ausfüllen: **Anlagenkonfiguration** (Kapitel 4), **Untergrund** (5), **EWS** (6), **Wärme-/Kältebedarf** (7) und **Simulationsparameter** (8) oder **Optimierungsparameter** (9).
4. Mit **Zusammenfassung** die Eingaben prüfen (Kapitel 10), mit **Berechnung** rechnen (11) und die **Ergebnisse** ansehen (12).
5. Den **Bericht** erstellen (Kapitel 13) und das Projekt speichern.

## Autoren, Förderung und Zitieren

OptiGeoS wird vom OptiGeoS-Projektteam entwickelt: Smajil Halilovic, Oliver Heinzel, Syed Bilal Haider, Petr Novak, Konstanze Zschoke, Mona Ribbers, Lena Frühschütz, Muhammad Asad, Kai Zosseder, Moke Rao, Thomas Hamacher und Michael Ulbrich (Technische Universität München, geoENERGIE Konzept GmbH, BauGrund Süd ErdEnergie Management GmbH).

Entwickelt wurde es im Verbundvorhaben OptiGeoS – Optimierung von geschlossenen oberflächennahen geothermischen Systemen, gefördert durch das Bundesministerium für Wirtschaft und Energie (BMWE) aufgrund eines Beschlusses des Deutschen Bundestages (Förderkennzeichen 03EE4053).

Wenn Sie OptiGeoS in einer Veröffentlichung verwenden, zitieren Sie bitte: Heinzel, O., Halilovic, S., Hamacher, T., & Ulbrich, M. (2026). Fast gradient-based framework for spatial and length optimization of geothermal borehole fields. arXiv:2611.30496, sowie die Software (siehe „How to cite“ unter github.com/SHalilovic/OptiGeoS-Tool).

# Startseite

Auf der Startseite legen Sie ein neues Projekt an, öffnen eine Projektdatei oder setzen ein zuletzt verwendetes Projekt fort.

![Startseite. (1) Neues Projekt; (2) Projekt öffnen (eine Projektdatei); (3) Letzte Projekte, rechts das Suchfeld. Oben rechts: Bibliothek (Listensymbol) und Einstellungen (Zahnrad).](img/de/01_start_page.png){width=70%}{#fig-start}

Die Menüs: **Datei** mit **Neues Projekt**, **Projekt öffnen…**, **Bibliothek…** und **Beenden**, in einem Projekt statt **Neues Projekt** mit **Projekt speichern**, **Speichern unter…** und **Szenarien**; **Berechnung** (im Projekt) mit **Berechnung starten**, **Ergebnisse** und **Bericht**; **Hilfe** mit **Benutzerhandbuch**, **Benutzerhandbuch (PDF)** und **Über OptiGeoS** (Kontakt und Lizenz: GPL-3.0-or-later, vorläufig). In einem niedrigen Fenster wird die Startseite kompakter, sodass sie ohne Scrollen passt.

## Neues Projekt anlegen

1. Klicken Sie auf **Neues Projekt** oder drücken Sie Strg+N.
2. Geben Sie den **Projektnamen** ein (Pflicht). **Projektnummer**, **Kunde** und **Adresse** erscheinen später im Bericht.
3. Geben Sie unter **Projektstandort** **Breitengrad** und **Längengrad** ein (Pflicht; WGS 84, Dezimalgrad, zum Beispiel 48.262 und 11.668), oder klicken Sie auf **Auf der Karte wählen…** (Kapitel 2.2).
4. Klicken Sie auf **Projekt erstellen**. Die Projektübersicht öffnet sich (Kapitel 3).

![Neues Projekt. (1) Projektname (Pflichtfeld); (2) Breiten- und Längengrad (WGS 84, Dezimalgrad); (3) Auf der Karte wählen… öffnet die Karte des Projektstandorts.](img/de/02_new_project.png){width=36%}{#fig-new}

Ein neues Projekt ist noch nicht als Datei gespeichert. Beim ersten **Projekt speichern** fragt OptiGeoS nach Ordner und Dateinamen (Kapitel 3.5).

## Projektstandort auf der Karte wählen

Der Projektstandort ist der Bezugspunkt des Projekts: Die Karten der EWS-Anlagen öffnen sich dort, und die X/Y-Koordinaten der Sondentabelle werden in Metern von ihm aus gemessen.

1. Geben Sie im Fenster **Projektstandort** einen Ort, eine Postleitzahl oder eine Adresse ein und klicken Sie auf **Suchen** (oder Enter). Beim Tippen erscheinen Vorschläge.
2. Klicken Sie in die Karte oder ziehen Sie die Stecknadel an die genaue Stelle. Breiten- und Längengrad folgen ihr; die Zeile darunter nennt die Stelle in UTM-Koordinaten.
3. Klicken Sie auf **Standort übernehmen**.

![Projektstandort. (1) Ort suchen; (2) die Stecknadel (in die Karte klicken oder ziehen); (3) Standort übernehmen. Unter der Karte: Breiten- und Längengrad und die Lage in ETRS89 / UTM.](img/de/34_project_location.png){width=60%}{#fig-location}

Die Suche sendet nur den eingegebenen Text an den Suchdienst von OpenStreetMap. Ohne Internet sucht OptiGeoS in einer eingebauten Liste der Orte in Deutschland, Österreich und der Schweiz, und die Karte zeigt nur zuletzt gesehene Kacheln. Später ändern Sie den Standort unter **Projektdetails** in der Projektübersicht; das verschiebt keine Fläche und keine Sonde.

Hat das Projekt schon EWS-Anlagen, sind sie gestrichelt in der Karte eingezeichnet; **Zu den EWS-Anlagen** setzt die Stecknadel in die Mitte ihrer Flächen. Offline sagt die Statuszeile „Der Suchdienst ist nicht erreichbar. Aus der Offline-Ortsliste: …“; tragen mehrere Orte den Namen, wählen Sie einen aus einer Liste. Fehlen Kacheln, sagt es eine Zeile unter der Karte. Breiten- und Längengrad lassen sich immer eingeben. Die **Projektdetails** haben dieselbe Schaltfläche **Auf der Karte wählen…**; eine orange Zeile sagt, wenn die Flächen der EWS-Anlagen mehr als 10 km vom Projektstandort entfernt liegen.

## Projekt öffnen und letzte Projekte

- **Projekt öffnen** (oder Strg+O) öffnet eine Projektdatei mit der Endung `.optigeos`.
- **Letzte Projekte** listet die zuletzt geöffneten Dateien mit Name, Auftraggeber, Standort und letzter Änderung. **Öffnen** öffnet das Projekt; **Projekte suchen…** filtert die Liste.
- Ist schon ein Projekt offen, fragt OptiGeoS zuerst nach dessen ungespeicherten Änderungen. Solange ein Projekt offen ist, führt **Zurück zum Projekt** von der Startseite zurück.
- Die Zeile des geöffneten Projekts hat **Anzeigen**: Sie zeigt das Projekt wieder, ohne die Datei neu zu lesen. Eine Datei, die sich nicht lesen lässt, bleibt grau in der Liste; ihr Tooltip nennt den Grund.

Lässt sich eine neue Datei nicht lesen, sagt eine Meldung, warum (die Datei fehlt, OptiGeoS darf sie nicht lesen, sie ist beschädigt oder kein OptiGeoS-Projekt; eine GeoJSON-Datei importieren Sie in der Anlagenkonfiguration), und das offene Projekt bleibt offen. Eine mit dem Editor gespeicherte Datei (UTF-8 mit BOM) öffnet sich. Ein Projekt einer neueren Version öffnet sich mit einem Hinweis: Eingaben, die diese Version nicht kennt, werden nicht gezeigt und gehen beim Speichern hier verloren.

# Projektübersicht

Die Projektübersicht ist die Hauptseite eines Projekts. Hier wählen Sie, welche EWS-Anlagen berechnet werden, öffnen ihre Eingabefenster, starten die Berechnung und öffnen Ergebnisse und Bericht.

## Aufbau der Seite

![Projektübersicht. (1) EWS-Anlagen, eine Karte je Anlage; (2) die Kästchen Aktiv, Simulation und Optimierung; (3) Karte: die Stecknadel-Schaltfläche zeigt wieder alle Anlagen; (4) Simulationsdauer: Start- und Endjahr je Anlage; (5) Zusammenfassung (Eingaben prüfen); (6) Berechnung (starten); (7) Ergebnisse; (8) Bericht.](img/de/03_project_overview.png){#fig-overview}

- **Kopfzeile**: **Startseite** (das Projekt bleibt geöffnet), **Projektdetails** (Name, Kunde, Adresse, Standort, Beschreibung), **Projekt speichern** und **Szenarien** (Kapitel 12.7).
- **EWS-Anlagen**: bis zu drei. Jede Karte hat die Menüschaltfläche **⋯** (Kapitel 3.4), eine Farbschaltfläche (die Farbe der Anlage in Karten, Diagrammen und Bericht) und den Stift **Bearbeiten** (Kapitel 3.3). Ein Klick auf eine aktive Anlage zoomt die Karte zu ihr.
- **Simulationsdauer**: Tragen Sie über dem Balken jeder Anlage das Startjahr (oberes Feld) und das Endjahr (unteres Feld) ein. Die Jahre zählen ab 0; ein neues Projekt beginnt mit 0 bis 50. Dieselbe Dauer steht als **Simulationsdauer [Jahre]** in den Simulations- und Optimierungsparametern. In einer gemeinsamen Berechnung hat jede Anlage ihre Last nur in ihren eigenen Jahren.
- **Fußleiste**: Sie bleibt immer sichtbar. **Ergebnisse** und **Bericht** sind grau, bis es ein Ergebnis gibt.
- **Statusleiste** unten rechts: die letzte Berechnung. **Optimierung läuft – anzeigen** / **Optimierung beendet – anzeigen** öffnet ihre Berechnungsseite wieder (ist sie geschlossen, ihre Ergebnisse), **Simulation beendet – anzeigen** die Ergebnisse.

Die Karte zeigt auch die Überlagerungen, die in der Anlagenkonfiguration gewählt sind (Kapitel 4.2), mit einer Ebenenauswahl, wenn es mehrere gibt; nach einer Optimierung zeigt sie die optimierte Anordnung nur, solange die Anlagenkonfiguration unverändert ist. Kopf- und Fußleiste bleiben sichtbar: In einem niedrigen Fenster scrollt nur der mittlere Teil. Die **Projektdetails** lassen sich nur hier ändern; alle anderen Seiten zeigen sie nur an. Eine Simulation schließt eine beendete Berechnungsseite; eine laufende Optimierung wird erst nach Rückfrage abgebrochen. Die Farbschaltfläche bietet acht Farben; die Farbe ist keine Berechnungseingabe.

## Aktiv, Simulation und Optimierung

Eine **aktive** EWS-Anlage gehört zum Projekt und ist Teil jeder Berechnung: Ist **Optimierung** angekreuzt, wird sie optimiert, sonst mit ihren Eingaben simuliert. Ohne Häkchen bei **Aktiv** bleibt eine Anlage bei allen Berechnungen außen vor.

1. Setzen Sie **Aktiv** bei jeder Anlage, die gebaut wird oder schon besteht und berücksichtigt werden soll. Mit **Aktiv** wird **Simulation** angekreuzt.
2. Kreuzen Sie **Optimierung** an, wenn OptiGeoS Länge oder Anordnung dieser Anlage bestimmen soll. Eines von beiden ist immer gewählt.
3. Prüfen Sie die Beschriftung der Karte **Berechnung**: **Simulation starten**, **Optimierung starten**, **Gemeinsame Simulation starten** oder **Gemeinsame Optimierung starten**. **Nichts ausgewählt** heißt: Keine Anlage ist aktiv.

In @fig-overview wird EWS-Anlage 1 optimiert und EWS-Anlage 2 simuliert, beide gemeinsam. EWS-Anlage 3 ist nicht aktiv; ihre Kästchen sind ausgegraut.

Eine Anlage mit beiden Häkchen zählt als Optimierung. Ein Projekt, das mit einer aktiven Anlage ohne eines der beiden Häkchen gespeichert wurde, öffnet mit angekreuzter **Simulation**, und die Statusleiste nennt die Anlage.

> Hinweis: Die Eingaben jeder aktiven Anlage werden geprüft. Solange eine aktive Anlage unvollständig ist, blockiert die Zusammenfassung die Berechnung: Ergänzen Sie die Eingaben oder nehmen Sie das Häkchen **Aktiv** weg. Die **Sensitivitätsanalyse** ist noch nicht verfügbar.

## Die Seite einer EWS-Anlage

**Bearbeiten** (der Stift auf der Karte der Anlage) öffnet ihre Seite. Jede Karte dort öffnet ein Eingabefenster.

![Seite einer EWS-Anlage. (1) Untergrund (gilt für alle Anlagen); (2) EWS (die Erdwärmesonde); (3) Anlagenkonfiguration; (4) Wärme-/Kältebedarf; (5) Optimierungsparameter. Die Simulationsparameter sind hier grau, weil die Anlage optimiert wird.](img/de/46_system_page.png){width=62%}{#fig-systempage}

1. Arbeiten Sie die Karten in dieser Reihenfolge ab: **Anlagenkonfiguration**, **Untergrund**, **EWS**, **Wärme-/Kältebedarf**, dann **Simulationsparameter** oder **Optimierungsparameter**.
2. **Speichern** unten rechts in einem Fenster übernimmt die Eingaben ins Projekt; **Zurück** führt zur Anlagenseite.
3. Die Farbe einer Karte zeigt ihren Zustand: gespeichert, mit Hinweis, mit Problem, noch leer, oder grau (nicht verfügbar oder bei der gewählten Berechnung nicht verwendet).

**Bilddokumentation** nimmt Fotos (PNG, JPG) und Pläne (eine Seite eines PDF) mit Bildunterschriften auf. Sie werden in der Projektdatei gespeichert und erscheinen im Bericht.

## Anlagen umbenennen

![Menü einer EWS-Anlage. (1) Die Schaltfläche ⋯; (2) Umbenennen… (auch Doppelklick auf den Namen).](img/de/04_system_menu.png){width=22%}{#fig-menu}

**Umbenennen:** Klicken Sie auf **⋯** > **Umbenennen…** oder doppelklicken Sie auf den Namen. Geben Sie höchstens 40 Zeichen ein und klicken Sie auf **OK**; ein leeres Feld ergibt wieder „EWS-Anlage n“. Der Name erscheint in Karten, Ergebnissen und Bericht; die Berechnung ändert sich nicht.

![EWS-Anlage umbenennen.](img/de/35_rename_system.png){width=40%}{#fig-rename}

Ein Name, der zu lang für die Anlagenkarte ist, endet mit „…“; sein Tooltip zeigt den ganzen Namen.

## Speichern

1. **Speichern** unten in einem Eingabefenster übernimmt die Eingaben ins Projekt. Die Datei ändert sich dabei noch nicht.
2. **Projekt speichern** in der Kopfzeile (oder Strg+S) schreibt die Projektdatei. Ein neues Projekt fragt nach dem Dateinamen.

Strg+S in einem Eingabefenster tut beides. Solange die Datei nicht den aktuellen Stand enthält, steht in der Kopfzeile **Nicht gespeichert** (@fig-notsaved).

![Kopfzeile mit ungespeicherten Änderungen. (1) Nicht gespeichert; (2) Projekt speichern (Strg+S).](img/de/05_not_saved_badge.png){#fig-notsaved}

Nach **Speichern** meldet die Statusleiste „Ins Projekt übernommen – „Projekt speichern“ (Strg+S) schreibt die Datei.“ Muss zuerst ein Feld korrigiert werden, bleibt das Fenster bei Strg+S offen („Nicht gespeichert: Bitte korrigieren Sie zuerst die markierten Felder.“). In der Projektübersicht schreibt Strg+S die Datei. Ein neues Projekt zeigt **Nicht gespeichert**, bis es zum ersten Mal gespeichert ist; Speichern unter beginnt im Ordner des Projekts mit dem Projektnamen.

Das Projekt wird zuerst in eine temporäre Datei `<Name>.optigeos.saving` geschrieben, die dann die Projektdatei ersetzt. Schlägt das Speichern fehl (Datei schreibgeschützt oder in einem anderen Programm geöffnet, Ordner nicht mehr vorhanden, Datenträger voll), bietet eine Meldung **Speichern unter…** an, und die Datei auf dem Datenträger bleibt, wie sie war; eine nach einem Absturz übrig gebliebene `.saving`-Datei kann gelöscht werden. Ein Projekt einer früheren Version wird beim Öffnen auf den aktuellen Stand gebracht: Die Werte, mit denen die frühere Version gerechnet hat, werden eingetragen, sodass seine Ergebnisse gleich bleiben. Eine Lastdatei oder ein T-Log im Ordner des Projekts (oder darunter) wird relativ zur Projektdatei gespeichert; der Ordner lässt sich so mit seinen Daten verschieben oder kopieren.

OptiGeoS fragt, bevor eine Änderung verloren ginge:

- **Nicht gespeicherte Änderungen**, wenn Sie ein Fenster mit Änderungen verlassen: **Speichern**, **Verwerfen** oder **Abbrechen**. Das gilt für jedes Fenster einer EWS-Anlage, auch für Optimierungsparameter, Bilddokumentation und Wärmepumpe; **Speichern** lässt ein Fenster mit einer ungültigen Eingabe offen.
- **Projekt nicht gespeichert** beim Beenden oder beim Öffnen eines anderen Projekts: **Projekt speichern**, **Nicht speichern** oder **Abbrechen**. Die Frage nennt auch die Ergebnisse der letzten Berechnung, wenn kein Szenario sie enthält; gibt es nur solche Ergebnisse, bietet sie **Ohne sie fortfahren** oder **Abbrechen**.
- **Berechnung läuft** bei denselben Aktionen oder beim Start einer Berechnung, während eine läuft: **Berechnung abbrechen** oder **Weiterrechnen** (Voreinstellung).

Als Änderung zählt, was im Projekt steht: gespeicherte Fenster, Szenarien, Fotos, Berichtsangaben, Farben, Namen und der Simulationszeitraum. Ein Projekt, das noch nie in einer Datei gespeichert wurde, fragt immer; **Projekt speichern** öffnet dann Speichern unter.

> Achtung: Solange das Projekt nicht gespeicherte Änderungen hat, schreibt OptiGeoS alle 5 Minuten und vor jeder Berechnung eine Wiederherstellungskopie in den Ordner `recovery` des Benutzerdatenordners (`%LOCALAPPDATA%\OptiGeoS\recovery`). Sie enthält, was im Projekt übernommen ist (die Eingaben eines Fensters nach seinem **Speichern**), nicht die Felder eines noch offenen Fensters. Normales Speichern oder Schließen löscht sie, auch **Nicht speichern**. Nach einem Absturz bietet OptiGeoS die Kopie beim nächsten Start an (**Nicht gespeicherte Änderungen wiederherstellen?**): **Wiederherstellen** öffnet sie mit noch nicht gespeicherten Änderungen, **Kopie löschen** entfernt sie, **Später** behält sie für den nächsten Start. Die Kopie ersetzt das Speichern nicht: Speichern Sie regelmäßig. Beim Schließen eines Fensters mit Änderungen und beim Beenden fragt OptiGeoS nach. Ergebnisse speichert die Projektdatei nur als Szenario (Kapitel 12.7).

## Der Berechnungszeitraum und die Zeitachse

Eine Änderung der **Simulationsdauer [Jahre]** in den Simulations- oder Optimierungsparametern ändert das Endjahr auf der Zeitachse, und umgekehrt. Eine Simulation beginnt im Startjahr der Anlage. Endet eine andere aktive Anlage später, läuft die Berechnung bis dahin weiter; die Anlage hat in diesen Jahren keine Last, sodass sich der Untergrund erholen kann. Eine Optimierung einer Anlage umfasst ihre eigenen Betriebsjahre; in einem gemeinsamen Lauf teilen sich alle Anlagen eine Zeitachse. Die Berechnung startet nicht, solange die Jahre auf der Zeitachse nicht gültig sind; eine Meldung sagt, was zu korrigieren ist.

# Anlagenkonfiguration

In der Anlagenkonfiguration legen Sie fest, wo die Anlage liegt: Grundstück, Sondenpositionen, Sondentiefe und Abstände. Für ein Systemdesign berechnen Sie hier auch die Startanordnung.

![Anlagenkonfiguration. (1) Linke Spalte: Grundstück, Sondenfeld, Sondentiefe und Abstände (die Spalte scrollt; darunter folgen die Messpunkte); (2) das Kartenfeld mit Karte und Raster; (3) EWS-Tabelle mit X/Y in Metern vom Projektstandort; (4) Sondenabstand d_min.](img/de/06_system_configuration.png){#fig-config}

Die Karte zeigt das Grundstück (grün), die Sonden (rot), den Projektstandort, bei Grundwasser einen Pfeil in Fließrichtung und die Bereiche der Startanordnung (Schalter **Bereiche**). **Tabelle** öffnet die Sondentabelle zum Bearbeiten, mit Kopieren und Einfügen wie in Excel. **Speichern** übernimmt alles ins Projekt.

Die Karte einer EWS-Anlage öffnet bei ihrer eigenen Fläche und ihren EWS. Eine Anlage ohne beides öffnet am Projektstandort mit den anderen Anlagen in der Nähe, oder bei deren Flächen, wenn der Projektstandort mehr als 10 km entfernt liegt (ein Hinweis sagt das). Der Projektstandort (Stecknadel) und die anderen aktiven Anlagen (gestrichelt, in ihren Farben) dienen der Orientierung; sie lassen sich hier nicht bearbeiten. Karte und Tabelle behalten die Höhe des Fensters. Die Zeilen unter den Schaltflächen zeigen nur, was für die Anlage gilt (eine gespeicherte, fehlende oder veraltete Startanordnung, gespeicherte Messpunkte, zu nahe EWS).

## Grundstück zeichnen oder importieren

Zeichnen Sie das **ganze Grundstück**, nicht nur den Teil, in dem gebohrt werden darf: Auf seiner Grenze liegen die Messpunkte der Bodentemperaturgrenze, und die Sonden halten den Grenzabstand zu ihr ein.

1. Klicken Sie auf **Fläche zeichnen/bearbeiten**.
2. Wählen Sie **Polygon zeichnen**, **Rechteck zeichnen** oder **Kreis zeichnen** und zeichnen Sie in die Karte. **Eckpunkte bearbeiten**, **Formen verschieben** und **Form löschen** korrigieren die Fläche.
3. Bereiche, in denen nicht gebohrt werden darf (Gebäude, Bäume), schneiden Sie mit **Ausschneiden** aus.
4. Klicken Sie auf **Bearbeitung beenden** und bestätigen Sie.

**Flächenpolygon importieren** liest ein Polygon aus Shapefile, GeoPackage oder GeoJSON. Fehlt bei Koordinaten in Metern das Koordinatenbezugssystem, fragt OptiGeoS danach (ETRS89 / UTM, DHDN / Gauß-Krüger oder „lokale Meter“ ab dem Projektstandort).

Die EPSG-Codes sind 25832 und 25833 (UTM Zone 32N, 33N) sowie 31467 und 31468 (Gauß-Krüger Zone 3, 4); nach jedem Import nennt eine Meldung das verwendete System. Ausgeschnittene Teile halten den Grenzabstand ein, sind aber keine Grundstücksgrenze für die Bodentemperaturgrenze.

## Hintergrundkarte

Das kleine Feld oben rechts auf der Karte hat die Häkchen **Karte** (OpenStreetMap unter der Anordnung) und **Raster** (ein metrisches Raster); sobald eine Startanordnung gespeichert ist, zeigt **Bereiche** ihre Bereiche. Die Wahl wird gemerkt und gilt für alle Karten des Programms: die Anlagenkonfiguration, den Projektstandort, die Projektübersicht, die Karten der Ergebnisse und der Untergrundtemperatur und die Übersichtskarte des Berichts. **Fläche zeichnen/bearbeiten** zeigt immer die Karte; während EWS-Layout, Pilotbohrungen oder eine Vorlage bearbeitet werden, liegt das metrische Raster darüber.

## Sonden setzen

Die **Sondentiefe** links ist die Länge der Sonden: Eine Simulation rechnet mit ihr, eine Optimierung beginnt mit ihr.

### Im Editor

1. Klicken Sie auf **EWS-Layout bearbeiten**. Die Karte zeigt ein metrisches Raster und das Werkzeugmenü (@fig-editor).
2. **Auswählen / verschieben**: Ziehen Sie eine Sonde an ihren Platz. **EWS hinzufügen**: Klicken Sie in die Karte. **EWS löschen**: Klicken Sie auf eine Sonde.
3. Klicken Sie auf **Bearbeitung beenden** und bestätigen Sie. Die Tabelle folgt den Änderungen.

![EWS-Layout bearbeiten. (1) Werkzeugmenü: Auswählen / verschieben, EWS hinzufügen, EWS löschen, Bearbeitung beenden. Unten auf der Karte steht, was die Maus tut; die linke Spalte ist gesperrt, solange der Editor offen ist.](img/de/07_layout_editor.png){width=80%}{#fig-editor}

Genaue Positionen geben Sie in der **Tabelle** ein (X und Y in Metern östlich und nördlich des Projektstandorts). **EWS-Layout importieren** liest Sondenpunkte aus Shapefile, GeoPackage oder GeoJSON.

### Mit einer Vorlage

1. Klicken Sie auf **EWS-Layoutvorlagen**.
2. Wählen Sie eine Form: **Einzeln**, **Linie**, **Rechteck**, **Offenes Rechteck**, **L-Form**, **U-Form**, **Versetzt**, **Kreis** oder **Maximum in der Fläche** (so viele Sonden, wie mit Sonden- und Grenzabstand in das Grundstück passen).
3. Stellen Sie die Werte ein. Die Karte zeigt die Anordnung sofort; ziehen Sie eine Sonde, um die ganze Anordnung zu verschieben. Nur bei **Maximum in der Fläche** klicken Sie auf **Berechnen**.
4. Klicken Sie auf **Bearbeitung beenden** und bestätigen Sie mit **Speichern**, dass die Vorlage die Tabelle ersetzt.

![Layoutvorlagen. (1) Feld EWS-Layoutvorlage mit den Formen und den verwendeten Abständen; (2) Maximum in der Fläche: hier 921 Sonden mit mindestens 5 m Abstand und mindestens 2,5 m von der Grundstücksgrenze.](img/de/09_layout_templates.png){width=80%}{#fig-templates}

### Pilotbohrungen

Pilotbohrungen sind Sonden, deren Ort feststeht, zum Beispiel weil sie schon gebohrt sind. Ein Systemdesign lässt sie an ihrem Ort. Klicken Sie auf **Pilotbohrungen setzen**, dann auf jede solche Sonde (ein zweiter Klick hebt die Markierung auf), und auf **Bearbeitung beenden**.

## Abstände prüfen

- **Sondenabstand** (d_min): kleinster Abstand zweier Sonden. Eine neue Anlage beginnt mit 6 m.
- **Grenzabstand**: kleinster Abstand einer Sonde zur Grundstücksgrenze. Leer bedeutet den halben Sondenabstand; das Feld zeigt den Wert grau an.

Optimierung, **Maximum in der Fläche** und Startanordnung halten beide Abstände ein. Eine Simulation und eine Längenoptimierung rechnen mit den Positionen, wie sie eingegeben sind. Darum markiert OptiGeoS:

- **Sonden näher als d_min**: roter Ring und gestrichelte Linie auf der Karte, rosa Zeile in der Tabelle und eine Zeile unter dem Feld, zum Beispiel „3 EWS-Paar(e) näher als 5 m“. Vor einer Berechnung fragt OptiGeoS, ob mit ihnen gerechnet werden soll.
- **Überlappende Sonden** (näher als der Bohrlochdurchmesser): rote Zeile und „2 EWS überlappen sich: eine verschieben oder löschen“. Sie werden nie berechnet.
- **Sonden zu nah an der Grenze**: gelber Ring und gelbe Zeile; nur ein Hinweis.

![Zu nahe und überlappende Sonden (für das Bild: BHE-2 liegt 0,1 m und BHE-3 4 m von BHE-1). (1) Markierte Zeilen der Tabelle; (2) die Zeilen unter dem Sondenabstand; (3) das Paar auf der Karte mit der gestrichelten Linie.](img/de/08_layout_overlap.png){width=80%}{#fig-overlap}

Verschieben oder löschen Sie eine der Sonden im Editor oder in der Tabelle, oder setzen Sie das Layout mit einer Vorlage neu.

Der Tooltip einer rosa Zeile nennt die nächste EWS und den Abstand; Pilotbohrungen zählen mit. Macht eine Änderung eines Abstands mehr EWS zu nah, sagt eine kurze Meldung auf der Karte das, und die Speichern-Frage nach dem Editor, einer Vorlage oder einer Startanordnung nennt die Paare. Die Karte der Anlagenkonfiguration auf der Anlagenseite wird gelb („Sondenabstand nicht eingehalten: 17 Paar(e)“, „Grenzabstand nicht eingehalten: 1 EWS“), und die Zusammenfassung führt sie als Hinweis auf. Die Karte setzt oder legt keine EWS so nah an eine andere, dass sie sich überlappen; eine Vorlage, deren EWS sich überlappen würden, wird nicht gesetzt. Die Tabellenzeile sagt dann „Überlappt BHE-3 (… m Abstand)“, und die Zusammenfassung hat eine blockierende Zeile **Überlappende Sonden**.

Mit **Vor dem Berechnen fragen** nennt der Start, wie viele Paare näher liegen und wie nah das engste Paar ist. Ein Systemdesign prüft nur seine Pilotbohrungen. Die Prüfungen lassen 0,5 % des Abstands zu (mindestens 1 mm): X/Y der Tabelle geben Abstände um bis zu etwa 0,2 % zu kurz wieder, während die Berechnung die Abstände in UTM einhält.

## Messpunkte und Startanordnung

**Messpunkte.** An den Messpunkten auf der Grundstücksgrenze prüft OptiGeoS, wie stark sich die Temperatur im Untergrund an der Grenze ändert. Ohne eigene Messpunkte nimmt die Berechnung alle 10 m einen Punkt entlang der ganzen Grenze. **Messpunkte festlegen** setzt sie im gewählten Abstand; mit **Grundwasserströmung berücksichtigen** nur auf der Grenze stromabwärts, im **Winkelbereich ± [°]** um die Fließrichtung. **Messpunkte bearbeiten** fügt einzelne Punkte hinzu oder löscht sie.

**Startanordnung für die Optimierung.** Ein **Systemdesign** braucht eine Startanordnung: eine erste Verteilung der Sonden und für jede Sonde einen **Bereich**, in dem die Optimierung sie bewegen darf.

1. Klicken Sie auf **Startanordnung für die Optimierung**.
2. Wählen Sie **Zufälliger Start + CVT** (zufällig gesetzt, dann gleichmäßig über die Fläche verteilt), **Tabellenpositionen als CVT-Start** oder **Tabellenpositionen beibehalten (nur Bereiche)**.
3. Geben Sie die **Anzahl EWS** an und klicken Sie auf **Berechnen** (bei vielen Sonden bis zu einer Minute), dann auf **Speichern**, und bestätigen Sie die Rückfrage.

Die Zeile unter der Schaltfläche nennt die gespeicherte Startanordnung, zum Beispiel „25 EWS (zufälliger Start + CVT), Sondenabstand 5 m“. Meldet sie, dass die Startanordnung veraltet ist, berechnen Sie sie neu.

Die Fließrichtung in diesen Feldern ist dieselbe wie im Fenster Untergrund: ein Azimut, die Richtung, in die das Wasser fließt (0° = Nord, 90° = Ost); eine Änderung hier wird dort für alle EWS-Anlagen gespeichert. Die Texte zur Grundwasserströmung und die Abstandszeile stehen hier hinter einem **i**. Die Geschwindigkeit ist 0 oder größer (für die Gegenrichtung 180° zur Richtung addieren); ein Projekt mit gespeicherter negativer Geschwindigkeit wird als dieselbe Strömung mit positiver Geschwindigkeit gezeigt und so gespeichert.

# Untergrund

Das Fenster **Untergrund** beschreibt den Boden: Schichten und Materialien, die ungestörte Untergrundtemperatur und das Grundwasser. Es gilt für alle EWS-Anlagen des Projekts.

![Untergrund. (1) Materialbibliothek; (2) Geologisches Profil mit der Spalte Grundwasserleiter und den Temperaturen; (3) Schichtentabelle; (4) T-Log (gemessene Temperaturen); (5) Grundwasserströmung; (6) Untergrundtemperatur.](img/de/11_subsurface_page.png){width=85%}{#fig-subsurface}

## Schichten und Materialien

1. Wählen Sie links ein Material und klicken Sie dann auf eine Schicht, oder wählen Sie es in der Auswahlliste der Schicht.
2. Ziehen Sie den grünen Griff einer Schichtgrenze nach oben oder unten, oder tippen Sie die Tiefe in das Feld daneben.
3. **+ Schicht** fügt unten eine 10 m mächtige Schicht an. Ein Doppelklick auf eine Schicht teilt sie; ein Doppelklick auf einen Griff entfernt die Grenze.
4. Ein Rechtsklick auf eine Schicht öffnet weitere Befehle (@fig-profilemenu).

![Kontextmenü des Profils: Schicht hier teilen, Schicht löschen, Schicht darunter anfügen (+10 m), Markierung als Grundwasserleiter entfernen, Material zuweisen.](img/de/12_profile_menu.png){width=40%}{#fig-profilemenu}

Eine Grenze hält 0,5 m vor ihrer Nachbarin an, und beide Teile einer geteilten Schicht behalten das Material. Dünne Schichten werden mit einer Mindesthöhe gezeichnet; die Achse sagt dann „schematischer Tiefenmaßstab“, und die Tiefenfelder zeigen die echten Tiefen.

**+ Material** legt ein eigenes Material an (Name, λ, cᵥ); **Import** liest Materialien aus einer CSV- oder Textdatei. **Ändern…** und **Löschen…** wirken nur auf eigene Materialien. Das Projekt speichert λ und cᵥ jeder Schicht und rechnet daher auf jedem Rechner gleich.

Das Formular nimmt ein Dezimalkomma an; ein Name, den Ihre Bibliothek schon hat, zeigt seine Werte und wird nach einer Rückfrage ersetzt. Beim Ändern lässt sich ein Material nicht umbenennen: unter dem neuen Namen speichern und das alte löschen. **Ändern…** und **Löschen…** stehen auch im Rechtsklickmenü eines Materials; Schichten mit einem gelöschten Material behalten ihr λ und cᵥ.

> Hinweis: Die Berechnung mittelt λ und cᵥ der Schichten, gewichtet mit ihrer Mächtigkeit, bis zur Mittelungstiefe: bei einer Simulation bis zur Sondenlänge, bei einer Optimierung bis zur **Referenztiefe (Optimierung)** (leer: die Startlänge). Das Feld **Effektivwerte** rechts unten zeigt das Ergebnis.

Die Effektivwerte sind λ, cᵥ und α = λ / cᵥ. Unterhalb des Endes der Schichtentabelle wird die tiefste Schicht bis zur Mittelungstiefe verlängert (ein Hinweis im Fenster, eine Zeile in Zusammenfassung und Bericht). Das **i** neben den Effektivwerten nennt die Mittelungstiefen dieser Anlage. Längenkorrektur und Endkontrolle einer Optimierung mitteln erneut bei der Länge, die sie prüfen (Kapitel 9.3). In einem gemeinsamen Lauf mittelt jede EWS-Anlage bis zu ihrer eigenen Tiefe; zwischen zwei Anlagen gelten die Schichten bis zur geringeren der beiden Tiefen, auch für die Messpunkte und die Karte, und ein Hinweis im Fenster Untergrund sagt das.

## Schichtentabelle

1. Klicken Sie unter dem Profil auf **Schichtentabelle**.
2. Tragen Sie je Schicht **Endtiefe (m)**, **Material**, λ und cᵥ ein. Strg+V fügt einen aus Excel kopierten Block ein, Strg+C kopiert markierte Zeilen; **Zeile einfügen** und **Zeilen löschen** (oder Entf) ändern die Zeilen.
3. **Speichern** prüft die Tabelle und schließt sie. Fehlen Endtiefen, sind zwei gleich oder nehmen sie nicht nach unten zu, nennt eine Liste die Fehler, und nichts wird übernommen.

![Schichtentabelle mit drei Schichten und einer leeren Zeile.](img/de/39_layer_table.png){width=45%}{#fig-layertable}

Abgelehnt werden auch λ oder cᵥ, die keine Zahl sind oder außerhalb der Grenzen liegen („Bitte korrigieren Sie die Tabelle; es wurde nichts übernommen:“); Zeilen werden nicht sortiert. Das Rechtsklickmenü bietet dieselben Befehle und **Einfügen**; ein eingefügter Block darf Tabulatoren oder Semikolons zwischen den Zellen haben. Die T-Log-Tabelle und die Tabelle der Sondenpositionen funktionieren genauso, ohne diese Prüfungen.

## Untergrundtemperatur und T-Log

**T0** ist die ungestörte Temperatur an der Oberfläche. Mit der Tiefe steigt sie mit dem Wärmestrom **qGEO** in W/m² (65 mW/m² sind 0,065 W/m²): in jeder Schicht mit qGEO / λ dieser Schicht; die Zeile darunter nennt den Gradienten je Schicht.

![Untergrundtemperatur: T0 und der Wärmestrom qGEO.](img/de/13_ground_temperature.png){width=38%}{#fig-groundtemp}

Ein **T-Log** (gemessene Temperaturen über die Tiefe) geben Sie unter **T-Log** mit **Tabelle** oder **Import** ein. Es erscheint als rote Linie im Profil und dient nur dem Vergleich; die Berechnung rechnet mit der blau gestrichelten Linie. Passen beide nicht zusammen, ändern Sie T0 oder qGEO.

Es gilt T(z) = T0 + qGEO · ∫dz/λ(z): Die gestrichelte Linie knickt an jeder Schichtgrenze, und unterhalb der Schichtentabelle gilt das λ der tiefsten Schicht. Ein Projekt mit Schichten rechnet bis etwa 0,4 K wärmer als mit dem einen Gradienten früherer Versionen. Das **i** bei **T-Log** erklärt die gestrichelte Linie. qGEO über 0,5 W/m² ist rot (wohl in mW/m² eingegeben); T0 über 40 °C ist rot, mit einem Kelvin-Hinweis für Werte über 200. Ein rotes Feld muss korrigiert sein, bevor das Fenster speichert.

## Grundwasser

Fließendes Grundwasser trägt Wärme von den Sonden weg oder zu ihnen hin und verbessert meist die Leistung des Feldes.

1. Setzen Sie **Grundwasserströmung berücksichtigen**.
2. Geben Sie **v** in m/s ein: die Wärmetransportgeschwindigkeit, mit der die Berechnung rechnet.
3. Oder geben Sie **k_f** (m/s) und **i** (zum Beispiel 0,002) ein: Das Fenster rechnet daraus die Darcy-Geschwindigkeit q = k_f · i und v. Auch **Darcy q** allein ist möglich.
4. Geben Sie die **Fließrichtung** als Azimut ein: die Richtung, in die das Wasser fließt, im Uhrzeigersinn von Norden (0° = Nord, 90° = Ost, 180° = Süd).
5. Markieren Sie die wasserführenden Schichten in der Spalte **Grundwasserleiter** (Klick auf den Kreis). Grundwasser wirkt nur in ihnen.

![Grundwasser (für das Bild: k_f = 5e-3 m/s, i = 0,003). (1) v, hier gelb, weil hoch; (2) k_f und i ergeben q und v; (3) Fließrichtung als Azimut; (4) die Umrechnung q = k_f · i → v.](img/de/14_groundwater.png){width=27%}{#fig-groundwater}

| Geschwindigkeit v | Was OptiGeoS tut |
|---|---|
| bis 1·10⁻⁵ m/s | kein Hinweis |
| über 1·10⁻⁵ m/s | Hinweis auf die Grenzen des Modells |
| über 1·10⁻⁴ m/s | deutlicher Hinweis mit der Darcy-Geschwindigkeit in m/Tag; Einheit prüfen |
| über 0,01 m/s | abgelehnt: die Berechnung startet nicht |

> Achtung: Die Grundwasserströmung wirkt nur in den als **Grundwasserleiter** markierten Schichten. Die Berechnung skaliert die Geschwindigkeit: v_eff = v · h_aq / L, h_aq die markierte Mächtigkeit bis zur Mittelungstiefe L (unterhalb der Schichtentabelle zählt die tiefste Schicht). Eine Optimierung verwendet v_eff bei ihrer Mittelungstiefe; die Endkontrolle verwendet v_eff bei der Endlänge und korrigiert die Länge, wenn es abweicht. Ein Hinweis unter dem Block nennt v_eff, solange die markierten Schichten nur einen Teil des Untergrunds abdecken. Ist Grundwasser angekreuzt, v nicht 0 und keine Schicht markiert, ist der Hinweis rot und die Berechnung startet nicht. Eine gemeinsame Berechnung hat eine Geschwindigkeit für alle EWS-Anlagen: die kleinste ihrer wirksamen Geschwindigkeiten.

> Tipp: Das Feld v erwartet die Wärmetransportgeschwindigkeit in m/s, nicht k_f und nicht m/Tag. In üblichen Böden ist v etwa das 1,5- bis 2-Fache der Darcy-Geschwindigkeit q.

Ist das Kästchen aus, sagt eine Zeile „Aus: Die Berechnung läuft ohne Grundwasserströmung.“ Mit Häkchen gelten v und die Fließrichtung für den ganzen Untergrund und alle EWS-Anlagen; beide sind Pflichtfelder. v ist die Geschwindigkeit einer bewegten Linienquelle: v = q · ρc des Wassers / ρc des Untergrunds, mit ρc des Wassers 4,18 MJ/(m³·K) und ρc des Untergrunds aus den Schichten gemittelt. Eine Eingabe in q löscht k_f und i, eine Eingabe in v löscht q, k_f und i; k_f, i und q bleiben zur Information und für den Bericht gespeichert. Nach einer Änderung der Schichten q neu eingeben. Eine negative Geschwindigkeit lässt sich nicht eingeben: für die Gegenrichtung 180° zur Richtung addieren. Ein Projekt mit gespeicherter negativer Geschwindigkeit wird mit |v| und um 180° gedrehter Richtung gezeigt, mit einem Hinweis; ein von einer früheren Version, die von Osten zählte, als „90“ gespeicherter Wert zeigt „0“. In einem gemeinsamen Lauf rechnet das Fenster q mit dem Untergrund der Anlage um, aus der es geöffnet wurde (meist etwa 1 % Unterschied).

Starke Strömung wird ohne numerische Fehler berechnet (geprüft bis 0,001 m/s für eine EWS-Anlage und 3·10⁻⁵ m/s für mehrere Anlagen und die Karten); die Karte der Untergrundtemperatur ist auch bei Strömung auf wenige Zehntausendstel Kelvin genau.

# Erdwärmesonde

Das Fenster **Erdwärmesonde** (Karte **EWS**) beschreibt Sondentyp und Geometrie, Verfüllung, Wärmeträgerfluid und Durchfluss. Alle Sonden einer Anlage haben denselben Typ. Die vier Karten stehen je nach Fensterbreite in einer, zwei oder drei Spalten.

## Prüfung der Felder

![Fenster Erdwärmesonde einer neuen Anlage: leere Felder der Geometrie sind gelb („Wert fehlt“), leere Felder von Verfüllung, Fluid und Volumenstrom rot mit dem Vorlagenwert. Unten links: „13 Felder müssen geprüft werden“.](img/de/40_bhe_new_window.png){width=70%}{#fig-bhe}

Jedes Feld wird beim Tippen geprüft:

- **Rot**: keine Zahl, ein Wert außerhalb der Grenzen, eine leere Wärmekapazität oder Dichte der Verfüllung, ein leerer Wert des Fluids oder ein leerer Volumenstrom. Die Meldung nennt den Vorlagenwert als Hinweis (@fig-emptyfield); OptiGeoS setzt ihn nicht selbst ein.
- **Gelb „Wert fehlt“**: ein leeres Pflichtfeld der Geometrie oder λ der Verfüllung.
- Leer bleiben dürfen nur der **Gefrierpunkt** (dann unbekannt) und bei fester Temperaturspreizung **Spreizung – Kühlen** und **Mindestvolumenstrom** (Kapitel 6.3).

Rote Felder und leere Pflichtfelder blockieren die Berechnung; ein gelb markierter ungewöhnlicher Wert ist nur ein Hinweis. **Speichern** speichert trotzdem; die Fußzeile nennt die Zahl der zu prüfenden Felder.

Rot sind auch ein Bohrlochdurchmesser außerhalb von 50 bis 400 mm, eine Rohrwand von halbem Außendurchmesser oder mehr und Werte der Verfüllung oder des Fluids außerhalb der Grenzen aus der Bibliothek. Eine Meldung lautet zum Beispiel „Dichte Wärmeträgerfluid ist leer. Bitte geben Sie einen Wert ein (Vorlagenwert: 1026 kg/m³).“

![Ein leeres Feld (für das Bild geleert). (1) Die Wärmekapazität der Verfüllung ist rot und blockiert die Berechnung; die Meldung nennt den Vorlagenwert c · ρ = 3,9 MJ/(m³·K).](img/de/15_bhe_empty_field.png){width=70%}{#fig-emptyfield}

## Sonde, Verfüllung und Fluid

1. **Sondentyp**: Wählen Sie einen Typ aus der Bibliothek oder tippen Sie einen Namen ein. Ein Name mit „1U“, „Einfach“ oder „Single-U“ ist eine Einfach-U-Sonde, jeder andere eine Doppel-U-Sonde.
2. Prüfen Sie **Außendurchmesser**, **Wandstärke**, **Rohrabstand**, **Wärmeleitfähigkeit** des Rohrs und **Bohrlochdurchmesser**. Wählen Sie unter dem Rohrabstand, wie er gemessen ist (EED gibt bei Doppel-U den **Mittelpunktabstand gegenüberliegender Rohre** an); die Zeichnung zeigt es. Bei Doppel-U wählen Sie unter **Vorläufe (Doppel-U)** **Nebeneinander** oder **Diagonal**.
3. **Verfüllung**: ein Material aus der Liste oder **Wärmeleitfähigkeit**, **Wärmekapazität** und **Dichte**.
4. **Wärmeträgerfluid**: ein Fluid aus der Liste oder Wärmeleitfähigkeit, Wärmekapazität, Dichte, **Viskosität** und **Gefrierpunkt**. Der Gefrierpunkt dient nur Warnungen: wenn die niedrigste Fluidtemperatur darunter fällt oder ihm näher als 1 K kommt.

Überlappen sich die Rohre oder ragen sie aus dem Bohrloch, warnt das Fenster, und die Berechnung startet nicht. Das Speichersymbol neben einer Liste legt den Eintrag in Ihrer eigenen Bibliothek ab.

Der Rohrabstand ist ein Mittelpunkt- oder lichter Abstand, gegenüberliegender oder benachbarter Rohre. Eine neue Sonde beginnt mit **Mittelpunktabstand gegenüberliegender Rohre**; ein Sondentyp aus der Bibliothek bringt seinen eigenen Bezug mit, und eine Einfach-U-Sonde bietet nur die beiden Bezüge „gegenüberliegend“. Vor dieser Wahl gespeicherte Projekte behalten ihre Bedeutung (Einfach-U: Mittelpunkte der beiden Rohre; Doppel-U: Mittelpunkte benachbarter Rohre). Ein Wechsel des Bezugs behält die Zahl und liest sie neu; das **i** neben **Rohrabstand** nennt dieselbe Geometrie in jedem Bezug. Die Maßlinie der Zeichnung zeigt, was der Wert misst, und die Warnung nennt den Rohrabstand oder Bohrlochdurchmesser, der passen würde. Eine unmögliche Geometrie stoppt die Berechnung mit einer Meldung wie „Die Sondengeometrie ist nicht möglich: die Rohre überlappen sich (Rohrabstand 70 mm, Mittelpunktabstand gegenüberliegender Rohre; Außendurchmesser 50 mm; Bohrlochdurchmesser 180 mm). Bitte im Fenster EWS korrigieren.“; in einem gemeinsamen Lauf steht der Name der EWS-Anlage davor.

**Vorläufe (Doppel-U)** legt fest, welche zwei Rohre den Vorlauf nach unten führen. Die Berechnung verwendet die volumetrische Wärmekapazität der Verfüllung, Wärmekapazität × Dichte. Die Viskosität wird in mPa·s eingegeben.

Ein Projekt speichert die Namen von Verfüllung und Fluid mit ihren Werten. Ein Projekt ohne Namen (mit einer älteren Version gespeichert oder von einem Skript geschrieben) zeigt den Bibliothekseintrag mit denselben Werten; passt keiner, steht im leeren Namensfeld „Eigene Werte (nicht aus der Bibliothek)“.

## Volumenstrom oder Temperaturspreizung

- **Je Sonde** oder **Je Sondenfeld**: der **Volumenstrom** in m³/h (höchstens 20 m³/h je Sonde).
- **Feste Temperaturspreizung**: **Spreizung – Heizen** (Pflicht) und **Spreizung – Kühlen** (leer: wie beim Heizen). OptiGeoS bemisst daraus einen konstanten Volumenstrom an der größten Last. Optional **Variabler Volumenstrom (die Pumpe hält die Spreizung in jeder Stunde)** mit **Mindestvolumenstrom** (leer: 10 %); das braucht ein stündliches Lastprofil und den Zeitschritt 1 h.

> Hinweis: Liegt die Reynolds-Zahl je Rohr unter 2300, meldet das Fenster „Laminare Strömung bei diesem Volumenstrom“; Ergebnisse und Bericht warnen ebenfalls. Der Wärmeübergang ist dann schlechter; ein höherer Volumenstrom ergibt turbulente Strömung.

Der Volumenstrom muss über 0 liegen, die Spreizung höchstens 30 K. Ein Volumenstrom wird mit der Fluiddichte zum Massenstrom. Ein leerer Volumenstrom nennt den Vorlagenwert („Volumenstrom ist leer. Bitte geben Sie einen Wert ein (Vorlagenwert: … m³/h je Sonde).“); Text, 0 oder ein negativer Wert wird abgelehnt. Der Auslegungsvolumenstrom einer festen Spreizung ist der größere Wert aus Heizspitze / (c · Spreizung Heizen) und Kühlspitze / (c · Spreizung Kühlen), mit den Spitzenlasten der Monatstabelle; bei kleineren Lasten ist die Spreizung kleiner.

Mit **Variabler Volumenstrom** gelten Stunden ohne Erdlast als Pumpe aus: Ihre Temperaturen werden gezeigt, aber nicht gegen die Grenzen geprüft. Bei Monats- oder Tageswerten sagt das Fenster das, und die Läufe behalten den konstanten Auslegungsvolumenstrom (mit Hinweis). Simulationen sowie Längenkorrektur und Endkontrolle einer Optimierung verwenden den variablen Volumenstrom; die Optimierung selbst rechnet mit dem konstanten. Läufe dauern länger (eine 10-jährige Stundensimulation etwa dreimal so lange). Beim Mindestvolumenstrom sind die Temperaturen Näherungen; ein Hinweis sagt das, wenn das Fluid länger als eine Stunde durch eine Sonde braucht. Mit variablem Volumenstrom nennt die Warnung zur laminaren Strömung den Anteil der Stunden; das mitgelieferte Beispiel (1,2 m³/h je Doppel-U-Sonde mit Glykol) hat Re 2126.

# Heiz- und Kühlbedarf

Das Fenster **Wärme-/Kältebedarf** enthält die Last der Anlage: was das Gebäude an Heizung, Kühlung und Warmwasser braucht, und wie daraus die Last für das Erdreich wird. Ohne Lastprofil startet keine Berechnung. Es gibt drei Wege zu einem Lastprofil: eine Vorlage (7.1), eine Datei (7.2) oder die Monatstabelle (7.3).

![Wärme-/Kältebedarf nach einer Vorlage (Wohngebäude, Heizen 120 MWh/a, Heizspitzen 60 kW) mit Warmwasser 15 MWh/a. Links die Karten Lastdaten und Umrechnung in Erdlast; rechts Anzeigen, Auflösung und Zeitraum, die Energien des Jahres, das Diagramm (Gebäudelast rot gefüllt, Erdlast gestrichelt, Spitzenlasten als Dreiecke) und die Monatstabelle.](img/de/16_demand_window.png){#fig-demand}

**Speichern** unten ist immer sichtbar. **Tabelle** schaltet zwischen dem Diagramm (zuerst angezeigt) und der Monatstabelle um. Die Karte **Lastdaten** zeigt schreibgeschützt, woher die Daten kommen (Datei und Blatt oder Vorlage, Auflösung, Jahre, Lastart, Spalten, Einheit, Importdatum); das ändert sich nur durch einen neuen Import, eine neue Vorlage oder Eingaben in der Monatstabelle. Ein vor dem Import-Assistenten gespeichertes Profil zeigt „Vor dem Import-Assistenten gespeichert: die Auflösung ergibt sich aus der Anzahl der Werte.“ Ohne Lastdaten oder mit in die Tabelle eingegebenen Werten wählen die Optionen **Die Werte in der Tabelle sind: Gebäudelast / Erdlast** die Lastart. Ein Hinweis unter der Karte nennt die Rechenschritte von Monats- oder Tageswerten, einen entfallenen 29. Februar und wie die Jahre wiederholt werden.

## Lastdaten aus einer Vorlage

Eine Vorlage verteilt Jahressummen mit einer typischen Lastkurve auf die Monate; das genügt für eine frühe Planung.

1. Klicken Sie auf **Aus Vorlage**.
2. Wählen Sie unter **Die Summen sind** **Gebäudelast** (Bedarf des Gebäudes) oder **Erdlast**, dann die **Lastkurve** (Wohngebäude, Bürogebäude, Schule oder eine eigene).
3. Geben Sie Heiz- und Kühlbedarf in MWh/a ein, optional Heiz- und Kühlspitze in kW mit **Dauer [h]** (Standard 6 h). Ein leeres Feld setzt keine Spitze.
4. Prüfen Sie rechts die **Monatliche Verteilung [%]**; jede Spalte mit einer Jahressumme muss 100 % ergeben (**Auf 100 % skalieren**). **Als Lastvorlage speichern…** legt eine eigene Verteilung in der Bibliothek ab.
5. Klicken Sie auf **Übernehmen**.

![Lastvorlage. (1) Art der Summen: Gebäudelast oder Erdlast; (2) Lastkurve; (3) Jahressummen; (4) Monatsverteilung in Prozent, änderbar.](img/de/17_demand_template.png){width=50%}{#fig-template}

> Achtung: Eine Vorlage ersetzt die Lastdaten und die Spitzenlasten der Monatstabelle. Warmwasser gehört nicht zu den Summen der Vorlage; Sie geben es in der Karte **Umrechnung in Erdlast** ein (7.4).

Das Feld der Heizspitze heißt **Heizspitze des Gebäudes, ohne Warmwasser [kW]**, mit Häkchen bei **Heizspitzen enthalten Warmwasser** im Bedarfsfenster **Heizspitze inkl. Warmwasser (Wärmepumpenleistung) [kW]**, bei einer Erdlast **Entzugsspitze, ohne Warmwasser [kW]**. Eine Spitze wird in jedem Monat mit Energie dieser Lastart am Monatsende gesetzt; Monate, in denen sie eine Regel aus Kapitel 7.3 verletzen würde, werden ausgelassen und genannt. Die Anteile müssen auf ± 0,1 % genau 100 % ergeben.

## Lastdaten aus einer Datei

Messdaten oder Ergebnisse einer Gebäudesimulation lesen Sie aus CSV, TXT oder Excel (.xlsx), mit Stunden-, Tages-, Monats- oder Jahreswerten.

1. Klicken Sie auf **Aus Datei importieren** und wählen Sie die Datei.
2. Prüfen Sie unter **1 Was die Daten sind** **Lastart**, **Zeitliche Auflösung**, **Jahre in den Daten** und **Einheit**.
3. Wählen Sie unter **2 Welche Spalte was ist** über jeder Spalte die Verwendung: Heizen, Kühlen, Warmwasser, Nettolast oder Nicht verwendet.
4. Prüfen Sie die Energien des ersten Jahres und klicken Sie auf **Importieren**. Ist die Schaltfläche gesperrt, nennt das Fenster den Grund in Rot.

Ein Import ersetzt das Lastprofil und die Spitzenlasten der Monatstabelle. Alte .xls-Dateien speichern Sie zuerst in Excel als .xlsx.

OptiGeoS nimmt jede Angabe an; prüfen Sie sie:

- **Lastart**: eine Gebäudelast, außer kein Spaltenkopf nennt Heizen oder Kühlen und einer nennt das Erdreich (Entzug, Einspeisung, Erdlast).
- **Zeitliche Auflösung**: 8760 Stunden-, 365 Tages- oder 12 Monatswerte je Jahr (8784 / 366 im Schaltjahr; der 29. Februar entfällt) oder Jahreswerte (eine Zeile je Jahr, bis 100 Zeilen), die mit der Kurve einer Lastvorlage (**Monatsverteilung**) auf die Monate verteilt werden, Warmwasser gleichmäßig. Die Zeile nennt, was erkannt wurde, z. B. „Erkannt aus 8760 Zeilen: Stundenwerte, 1 Jahr. Bitte prüfen.“
- **Jahre in den Daten**: 1 Jahr (für jedes Betriebsjahr verwendet) oder die Jahre der Datei; Daten für 2 bis N − 1 der N Betriebsjahre brauchen **Letztes Jahr für die Jahre … bis … wiederholen**; überzählige Werte werden mit einer Meldung abgeschnitten.
- **Einheit**: W, kW, MW (mittlere Leistung) oder Wh, kWh, MWh je Wert, aus den Spaltenköpfen („[kW]“, „kWh“, …); ohne Angabe kW für Stunden- und Tageswerte, MWh für Monats- und Jahreswerte. Jahreswerte brauchen eine Energieeinheit.
- **Spalten**: Zeitspalten, Zähler und Spitzenspalten werden nicht verwendet; Spalten mit gleicher Verwendung werden addiert; von Heiz- und Kühlspalten zählen die Beträge (eine Spalte mit beiden Vorzeichen bekommt eine Meldung). Die **Nettolast** ist Heizen + und Kühlen −, mit **Vorzeichen der Nettospalte**; ohne Kopfzeile ist die erste Zahlenspalte die Nettolast. Bei einer Erdlast heißen die Verwendungen Entzug, Einspeisung und Nettolast.

Dateien: CSV und TXT (Trennzeichen „;“, Tabulator, „,“ oder Leerzeichen; Dezimalkomma oder -punkt; UTF-8, UTF-16 oder Windows-1252) und .xlsx (das Blatt mit den meisten Zahlenzeilen wird zuerst angeboten). Die Kopfzeile ist die letzte Zeile ohne Zahl über den Daten. Eine einzelne Spalte deutscher Zahlen („12,5“) wird auch dann als eine Spalte gelesen, wenn einzelne Werte ganze Zahlen sind.

**Importieren** sperren: keine Spalte für Heizen, Kühlen oder die Nettolast; eine Nettospalte zusammen mit Heiz- oder Kühlspalten; Jahreswerte mit einer Leistungseinheit; eine verwendete Zelle ohne Zahl (die ersten 10 werden mit ihrer Zeile genannt); zu wenige Werte. Ein erneuter Import derselben Datei beginnt mit den Angaben des letzten Imports. Ein Import ersetzt auch Lastart und Herkunft; eine Warmwasserspalte schaltet **Warmwasser hinzufügen → Aus der Datei** ein.

## Monatstabelle und Spitzenlasten

Monatswerte geben die mittlere Last jedes Monats; kurze hohe Lasten gehen darin unter. Darum können Sie je Monat eine **Spitzenlast** angeben, wie in EED.

1. Ohne Lastprofil tragen Sie die Monatsenergien direkt in **Energie [MWh]** ein; das legt ein Monatsprofil für ein Jahr an.
2. Tragen Sie je Monat die **Spitze [kW]** ein (leer: keine), die **Dauer [h]** (Standard 6 h) und die **Lage**: **Monatsende** (Standard, meist der ungünstigste Fall), **Monatsmitte** oder **Monatsanfang**.
3. Die **Grundlast [kW]** berechnet OptiGeoS: die Leistung in den übrigen Stunden, sodass die Energie des Monats gleich bleibt.

Eine Spitze muss mindestens das Monatsmittel sein, und Spitze × Dauer darf die Monatsenergie nicht übersteigen; sonst wird sie rot und blockiert die Berechnung. Der Schalter **MWh | %** zeigt Energien oder Anteile am Jahr.

Die Grundlast ist B = (E − P · d) / (730 h − d), mit der Energie E des Monats, der Spitze P und der Dauer d; ohne Spitze ist sie das Monatsmittel. Je Monat gibt es eine Heiz- und eine Kühlspitze; sie gelten für jedes Jahr des Profils. Eine Spitze dauert eine ganze Zahl von 1 bis 729 h.

Die Energie der Zeile **Jahr** lässt sich eingeben und skaliert die zwölf Monate dieser Lastart. Eine Zelle mit Text wird rot; eine geleerte Zelle wird gelb und gilt nicht als 0 (geben Sie 0 für keine ein); das Fenster speichert erst, wenn jede Zelle übernommen ist. Eine Tabelle nur mit Nullen ergibt eine Warnung, und die Berechnung lehnt sie ab. Monatswerte eines Jahres sind änderbar (eine Änderung entfernt Vorlagenname oder Datei); bei mehreren Jahren sind die Energien schreibgeschützt und die Spitzen gelten für jedes Jahr; bei Stunden- oder Tageswerten zeigt die Tabelle schreibgeschützt die Energie und die höchste Leistung jedes 730-h-Blocks. Bei Monatswerten ist die Tabelle zunächst eingeblendet; in anderen Ansichten zeigt **Tabelle** eine schreibgeschützte Tabelle in der gewählten Auflösung, die Zeilen, die Exportieren schreibt. Werte der alten Tabelle ohne Einheiten aus Projekten vor der Monatstabelle werden nicht verwendet.

> Tipp: Stunden- und Tageswerte enthalten ihre Spitzen schon. Rechnen Sie dann mit dem Zeitschritt 1 h; die Spitzenspalten werden nicht verwendet.

## Umrechnung in Erdlast und Warmwasser

Das Sondenfeld sieht die Erdlast: die Wärme, die dem Erdreich entzogen (Entzug) oder eingespeist (Einspeisung) wird. Eine Gebäudelast rechnet die Karte **Umrechnung in Erdlast** um.

![Umrechnung in Erdlast. (1) Keine Kühlung; (2) Warmwasser hinzufügen, hier 15 MWh/a; (3) Heizspitzen enthalten Warmwasser. Unten die Erdlast des ersten Jahres.](img/de/18_demand_conversion.png){width=25%}{#fig-conversion}

1. **Heizen: COP (JAZ)**: die Jahresarbeitszahl. Das Erdreich liefert Heizen × (1 − 1/COP). **Monatlich…** setzt zwölf Monatswerte.
2. **Kühlen**:
   - **Keine Kühlung**: Kühllasten werden nicht an das Erdreich weitergegeben.
   - **Freie Kühlung (passiv)**: Die Kühlenergie geht unverändert ins Erdreich.
   - **Kältemaschine / reversible Wärmepumpe**: zusätzlich die Verdichterwärme (Faktor 1 + 1/EER).
   - **Beides, Anteil freie Kühlung**: ein Anteil in % frei, der Rest mit der Kältemaschine.
3. Bei freier Kühlung: **Max. Temperatur für freie Kühlung [°C]**. Jede Berechnung schätzt damit, welcher Anteil der Kühlung frei gedeckt wird (Kapitel 12.2).
4. **Warmwasser hinzufügen**: **Jahresmenge** (MWh/a, gleichmäßig verteilt) oder **Aus der Datei**, mit **COP Warmwasser**.
5. **Heizspitzen enthalten Warmwasser (Wärmepumpenleistung, wie in EED)**: bei einem neuen Bedarf angehakt.

> Hinweis: Mit diesem Häkchen ist jede Heizspitze der Monatstabelle die Leistung der Wärmepumpe einschließlich Warmwasser; die Spalte heißt dann **Spitze inkl. WW [kW]** (der volle Name im Tooltip). Ohne Häkchen ist sie die Heizlast des Gebäudes, und das Warmwasser kommt hinzu. Das Häkchen wirkt nur, solange **Warmwasser hinzufügen** an ist. Prüfen Sie nach dem Einschalten des Warmwassers, ob Ihre Spitzenwerte dazu passen.

Die letzte Zeile der Karte nennt die Erdlast des ersten Jahres, wie die Berechnung sie verwendet. Eine Erdlast wird unverändert verwendet.

- **Monatlich…** setzt zwölf COP- und EER-Werte (Monate zu 730 h, keine Kalendermonate); ein leerer Monat nutzt den Einzelwert, und die Karte zeigt z. B. „Monats-COP 3.9–5.2“.
- **Keine Kühlung** lässt die Kühlung in den Lastdaten, gibt aber keine an das Erdreich weiter: EER, Anteil und Temperatur für freie Kühlung sind gesperrt, die Kühlspalten der Monatstabelle grau, und ein Hinweis nennt die weggelassene Kühlenergie.
- **Beides, Anteil freie Kühlung** s: × (1 + (1 − s)/EER). Dieselben Faktoren gelten für die Spitzenlasten der Monatstabelle. Die Temperatur für freie Kühlung ändert die Erdlast nicht; der Bericht nennt sie.
- Eine neue Gebäudelast beginnt mit freier Kühlung. Lastdaten ohne Kühlung wählen **Keine Kühlung**; neue Lastdaten mit Kühlung bei gewählter **Keine Kühlung** setzen **Freie Kühlung (passiv)**, und eine Meldung sagt das. Ein Bedarf, der gespeichert wurde, bevor die Kühlart berechnet wurde, behält seine Umrechnung (Kühlen mit dem EER) und sagt das.
- Der COP muss 1 oder größer sein, der EER größer als 0 und der Anteil 0 bis 100 %; sonst wird das Fenster nicht gespeichert.
- Warmwasser aus der Datei wird je Zeitschritt addiert, eine Jahresmenge als konstante Leistung; das Erdreich liefert Warmwasser × (1 − 1/COP Warmwasser), auch bei einer Erdlast.
- Mit Häkchen bei **Heizspitzen enthalten Warmwasser** ist der Heizanteil einer Spitze die Spitze minus das Warmwasser dieses Monats; ein vor dieser Wahl gespeicherter Bedarf bleibt ohne Häkchen.
- Die letzte Zeile ist der Nettowert je Zeitschritt: Ein Schritt mit Heizen und Kühlen zählt nur die Differenz. Eine Warmwasserspalte, die nicht zum Lastprofil passt (andere Länge, leerer oder negativer Wert), stoppt die Berechnung: die Datei erneut importieren.

## Ansicht und Export

**Anzeigen** (Gebäudelast, Erdlast, Beide), **Auflösung** (Stündlich bis Jährlich) und **Zeitraum** ändern nur die Ansicht, nie die Daten. Heizen und Entzug sind rot, Kühlen und Einspeisung blau. **Exportieren** schreibt **Tabelle als CSV…**, **Tabelle als Excel (XLSX)…** oder **Diagramm als Bild (PNG, SVG, PDF)…**, jeweils wie gerade angezeigt.

**Auflösung** beginnt bei der Auflösung der Daten; die Werte werden nur für die Anzeige gemittelt (Leistung) oder summiert (Energie). **Zeitraum** ist ein Jahr oder die gesamte Simulation: Stunden- und Tagesansichten der gesamten Simulation zeigen die gespeicherten Jahre, Monats- und Jahresansichten jedes Betriebsjahr (ein gespeichertes Jahr wiederholt, „Letztes Jahr wiederholen“ angewandt); wiederholte Jahre sind schattiert. Die Zeile über dem Diagramm nennt die Energien des Jahres für Gebäude und Erdreich; Heizen enthält das Warmwasser. Stunden- und Tagesansicht zeigen die mittlere Leistung je Schritt (die Erdlast als Nettowert), die Monatsansicht die mittlere Leistung jedes 730-h-Monats (die Erdlast als Entzug und Einspeisung), die Jahresansicht Balken in MWh je Betriebsjahr. In der Monatsansicht von Monatswerten sind die Spitzenlasten Markierungen an ihrem Monat und ihrer Lage: ▲ rot für Heizen, ▼ blau für Kühlen (die Markierungen der Erdlast enthalten Umrechnung und Warmwasser).

Die CSV-Datei ist deutsch („;“ und Dezimalkomma) oder englisch („,“ und Punkt), im Dateidialog gewählt; die XLSX-Datei hat die Blätter „Lastprofil“, „Monatswerte“ und „Einstellungen“ (Herkunft und Zuordnung der Daten, COP, Kühlart, EER, Anteil, Warmwasser, Exportdatum, Programmversion); ein PNG hat 200 dpi. Die Tabelle wird in der angezeigten Auflösung und dem angezeigten Zeitraum geschrieben:

| Auflösung | Spalten |
|---|---|
| Stündlich, täglich | mittlere Leistung [kW]: Heizen, Kühlen, Warmwasser und die Erdlast je Schritt |
| Monatlich | Energien [MWh]: Heizen, Kühlen, Warmwasser, Entzug und Einspeisung; die Spitzen der Monatstabelle (bei Stunden- oder Tageswerten die höchste Leistung jedes Monats) |
| Jährlich | Energien [MWh] und Spitze Entzug und Einspeisung |

Monatswerte ohne Spitzenlasten der Monatstabelle haben keine Jahresspitze (ein Monatsmittel ist keine Spitze). Eine Erdlast hat keine Heiz-/Kühlspalten; bei eingeschaltetem Warmwasser stehen ihre Erdreichspalten zweimal da: wie eingegeben und „mit Warmwasser“, die Last der Berechnung. Die Spalten nennen Last und Einheit, sodass sich ein Export wieder importieren lässt. Dateinamen: `<Projekt>_<Anlage>_Lastprofil_<Auflösung>.<Endung>`.

## Wie Spitzenlasten gerechnet werden

Die Berechnung läuft in Monatsschritten mit den Monatsmitteln; jede Spitzenlast fügt einen kurzen Puls hinzu: Im Fenster der Spitze ist die Last die Spitze, in den übrigen Stunden des Monats die Grundlast, sodass die Energie des Monats gleich bleibt. Die Fluidtemperatur am Ende jedes Spitzenlastfensters ist das Monatsergebnis plus die Antwort des Sondenfelds auf diesen Puls und auf jeden früheren Puls derselben Art. Heiz- und Kühlspitzen werden getrennt berechnet, als zwei Szenarien (wie in EED).

- **Nettoregel**: Während einer Heizspitze pausiert die Kühlung des Monats (ihre Energie verschiebt sich in die übrigen Stunden), und umgekehrt. Das liegt auf der sicheren Seite und ist für Tabellen aus Stundenwerten genau.
- **Gebäudelast**: Eine Spitze wird wie das Profil umgerechnet (COP, Monatswerte, Faktor der Kühlart). Warmwasser läuft weiter: Seine Erdleistung kommt zur Grundlast und zur Spitze gleichermaßen hinzu; mit **Heizspitzen enthalten Warmwasser** wird nur der Heizanteil der Spitze umgerechnet und das Warmwasser einmal addiert.
- **Regeln**: Eine Spitze braucht Energie in ihrem Monat; P ≥ E / 730 h und P · d ≤ E (Gleichheit ist erlaubt). Ihr Tooltip sagt, warum sie rot ist; der Hinweis unter der Tabelle nennt das erste Problem, die Bedarfskarte ist rot, und die Zusammenfassung hat eine blockierende Zeile **Spitzenlasten**; das Fenster speichert trotzdem. Daten für die gesamte Simulation werden Jahr für Jahr geprüft.
- **Grenzwerte**: Die Fluidgrenzen gelten mit den Spitzenlasten; Sondeneingang und Mittelwert werden bei einer Spitze mit der Last der Spitze berechnet. Ergebnisse, Bericht, Endkontrolle und Optimierung verwenden diese Werte; die Ergebnisse nennen außerdem den Bereich mit den Monatsmitteln allein, markieren die Spitzen im Fluiddiagramm (▼ Heizspitze, ▲ Kühlspitze; hohl für den Eingang) und nennen die Spitze, die den niedrigsten oder höchsten Wert bestimmt.
- **Durchfluss**: Eine feste Temperaturspreizung bemisst den Volumenstrom an der größten Erdlast einschließlich der Spitzen; die Plausibilitätshinweise zu den Lasten je Meter und zur Spreizung verwenden denselben Wert.
- **Stunden- und Tageswerte**: Ein längerer Zeitschritt als 1 h glättet kurze Spitzen und die extremen Fluidtemperaturen; Spitzen, die bei solchen Daten eingegeben werden, werden nicht gespeichert.

Nicht abgedeckt:

- Die gesenkte Grundlast kurz vor einer Spitze und die Monatsenden von Spitzen in der Monatsmitte oder am Monatsanfang werden nicht geprüft (wie in EED); in einem Testfall lag das Kühlszenario dort etwa 0,03 K unter dem niedrigsten Monatswert.
- In einem gemeinsamen Lauf auf einem gemeinsamen Zeitschritt über 1 h kann eine Spitze am Monatsanfang um bis zu einige Zehntel Kelvin abweichen (eine Warnung sagt das, auch unter den Kennwerten der Anlage); Spitzen am Ende oder in der Mitte eines Monats um wenige Tausendstel. Ein 1-h-Schritt ergibt genaue Werte, ein 2-h-Schritt ebenfalls, außer eine Spitze am Monatsanfang dauert eine ungerade Anzahl Stunden.
- Der Puls verwendet für jedes Berechnungsmodell die Antwort eines gleichförmigen Wärmestroms; bei Gekoppelt 1D und 2D weicht das um bis zu etwa 0,002 K ab.
- Bodentemperaturgrenze, Karte der Untergrundtemperatur, die Nachbaranlagen eines gemeinsamen Laufs und die Klimatemperatur sind nicht betroffen.
- Frühere Versionen von OptiGeoS öffnen ein Projekt mit Spitzenlasten, übergehen die Spitzen aber ohne Meldung.

# Simulationsparameter

Die **Simulationsparameter** legen fest, wie eine simulierte Anlage gerechnet wird und welche Grenzwerte geprüft werden. Bei einer Anlage, die optimiert wird, gelten stattdessen die Optimierungsparameter (Kapitel 9).

![Simulationsparameter von EWS-Anlage 2. (1) Grenzwerte gelten für: Sondeneingang (Wärmepumpenausgang), die Einstellung neuer Projekte.](img/de/19_simulation_parameters.png){width=85%}{#fig-simparams}

## Numerische Einstellungen

- **Simulationsdauer [Jahre]**: dieselbe Zahl wie der Balken auf der Zeitachse (Kapitel 3.1).
- **Zeitschritt [h]**: Standard 1 h. Ein gröberes Lastprofil setzt einen gröberen Schritt; längere Schritte glätten kurze Spitzen.
- **Berechnungsmodell**: **Gekoppelt 1D (empfohlen)**, **Gekoppelt 2D** (genauer in dichten Feldern, langsamer) oder **Gleichförmiger Wärmestrom** (das frühere Modell, zum Vergleich).

Der Zeitschritt ist einer je EWS-Anlage (dasselbe Feld wie in den Optimierungsparametern). Die Karten des Fensters stehen je nach Fensterbreite in einer, zwei oder drei Spalten; die Erklärungen stehen hinter dem **i** neben den Beschriftungen, Hinweise zum aktuellen Zustand (ein gespeicherter Zeitschritt, den es nicht gibt, ein Schritt über 1 h) bleiben sichtbar.

## Fluidtemperaturgrenzen

**T_min** und **T_max** begrenzen die Temperatur des Wärmeträgerfluids. **Grenzwerte gelten für** legt fest, wo sie geprüft werden (je Anlage; dieselbe Einstellung in den Optimierungsparametern):

| Auswahl | Bedeutung |
|---|---|
| **Sondeneingang (Wärmepumpenausgang)** | das Fluid, das in die Sonden fließt; beim Heizen das kälteste (wie in der VDI 4640). Neue Projekte beginnen damit. |
| **Sondenausgang (Wärmepumpeneingang)** | das Fluid, das zur Wärmepumpe zurückfließt |
| **Mittlere Fluidtemperatur** | das Mittel aus Eingang und Ausgang (wie in EED und GHEtool) |

1. Wählen Sie die Stelle, die Ihre Genehmigung oder Richtlinie meint. Früher gespeicherte Projekte behalten ihre Stelle; das Feld zeigt sie.
2. Geben Sie **Min. Fluidtemperatur** und **Max. Fluidtemperatur** ein. Ein leeres Feld verwendet den Wert der Optimierungsparameter; ist auch dieser leer, ist das Feld rot mit dem Vorlagenwert als Hinweis („… ist leer. Bitte geben Sie einen Wert ein (Vorlagenwert: 0 °C).“), das Fenster lässt sich nicht speichern, und die Berechnung startet nicht.

> Achtung: Dieselben Grenzwerte ergeben am Sondeneingang längere Sonden als am Sondenausgang, weil das Fluid dort beim Heizen kälter ist. Vergleichen Sie Längen mit anderen Programmen nur bei gleicher Stelle.

In einem Testfall ist die Sondenlänge 103,5 m mit den Grenzen am Ausgang, 112,4 m beim Mittelwert und 122,3 m am Eingang; GHEtool 2.4.1 ergibt an derselben Stelle 1,0 bis 1,8 % weniger. Für das Maximum sind 15 bis 20 K über der ungestörten Untergrundtemperatur üblich. Die Beschriftungen nennen die gewählte Stelle, z. B. „Min. Fluidtemperatur am Sondeneingang (Wärmepumpenausgang)“. Eingang und Mittelwert werden aus dem Ausgang berechnet: Eingang = Ausgang − Erdlast / (Volumenstrom × Wärmekapazität) des ganzen Sondenfelds; bei Wärmeentzug ist der Eingang kälter, bei Einspeisung wärmer. Mit variablem Volumenstrom gilt der Volumenstrom jeder Stunde, und nur Stunden mit laufender Pumpe zählen; bei einer Spitzenlast wird der Eingang mit der Last der Spitze berechnet. Optimierung, Längensuche, Längenkorrektur, Endkontrolle und gemeinsame Läufe verwenden die gewählte Stelle (in einem gemeinsamen Lauf jede Anlage ihre eigene); Ergebnisse, Zusammenfassung und Bericht nennen sie.

## Bodentemperaturgrenze und Untergrundtemperaturfeld

- **Änderung der Bodentemperatur an der Grundstücksgrenze prüfen**: prüft die größte Änderung an den Messpunkten gegen **Max. Temperaturänderung an der Grundstücksgrenze [K]** (Standard 5 K).
- **Untergrundtemperaturfeld berechnen**: eine Karte der Untergrundtemperatur (Kapitel 12.4) mit **Gitterauflösung [m]** und **Darstellungspuffer [m]**. Die Gitterauflösung ist der Gitterabstand zwischen den Sonden; um jede Sonde ergänzt die Karte Punktringe von der Bohrlochwand nach außen, wo sich der Untergrund am stärksten ändert. Die Karte dient der Anzeige und dem Bericht.

Ein leeres Feld verwendet den Wert der Optimierungsparameter, sonst den Standardwert.

Die Bodentemperaturgrenze zählt Erwärmung und Abkühlung (±). Eine Simulation liest sie in halber Sondenlänge am Ende des Betriebs der Anlage, eine Optimierung in der Tiefe ihrer Tiefenregel (Kapitel 9.2); die Endkontrolle liest sie für die endgültige Anordnung erneut: bei fester Tiefe oder Mitte der Startlänge in dieser Tiefe, sonst in halber endgültiger Länge. Die Karte der Untergrundtemperatur dient der Anzeige; die Grenze wird an den Messpunkten gelesen.

## Prüfung der freien Kühlung

Bei einer Gebäudelast mit freier Kühlung oder beidem (Kapitel 7.4) und einer **Max. Temperatur für freie Kühlung** prüft jeder Lauf die freie Kühlung: den Anteil der Kühlenergie des Gebäudes in Stunden, in denen das Fluid aus den Sonden (Sondenausgang) höchstens diese Temperatur hat, die Stunden mit Gebäudekühlung über dieser Temperatur und das wärmste Fluid beim Kühlen. Kühlspitzen der Monatstabelle zählen mit der Fluidtemperatur bei der Spitze. Der Anteil ist eine Abschätzung aus einer Simulation: Die Prüfung ändert die Erdlast nicht, daher fehlt die zusätzliche Wärme einer Kältemaschine in den Stunden über der Temperatur, und der Anteil kann bis zu etwa 9 Prozentpunkte zu hoch sein. Die Ergebnisse zeigen den Anteil und eine Warnung, wenn passive Kühlung Stunden über der Temperatur hat oder der Anteil unter dem eingegebenen Anteil liegt. Nach einer Änderung der Temperatur erneut berechnen.

# Optimierung

Die **Optimierungsparameter** legen fest, was OptiGeoS bei angekreuzter **Optimierung** sucht und welche Bedingungen gelten. Das Ziel ist immer die kleinste gesamte Sondenlänge, die alle Grenzwerte einhält.

![Optimierungsparameter von EWS-Anlage 1: links das Optimierungsziel, in der Mitte die Randbedingungen (Tiefen, Fluidgrenzen, Grundlast, Bodentemperatur an der Grundstücksgrenze 2 K mit ungünstigster Tiefe), rechts die numerischen Einstellungen und die Untergrundtemperaturkarte.](img/de/20_optimization_settings.png){width=75%}{#fig-optparams}

## Optimierungsziel

- **Länge (nur Tiefe)**: Die Positionen bleiben, wie sie eingegeben sind; OptiGeoS bestimmt eine Länge für alle Sonden der Anlage. Schnell; geeignet, wenn die Positionen feststehen.
- **Systemdesign (Lage + Tiefe)**: Positionen und Länge gemeinsam, innerhalb des Grundstücks und mit Sonden- und Grenzabstand. Es beginnt mit der Startanordnung (Kapitel 4.5); Pilotbohrungen bleiben, wo sie sind.
- **max. Deckungsgrad** und **Kosten** sind noch nicht verfügbar; eine Anlage, die mit einem davon gespeichert wurde, startet nicht. Die Kostenfelder lassen sich zur Durchsicht anzeigen; sie werden nicht verwendet.

## Randbedingungen und Einstellungen

1. **Min. Tiefe** und **Max. Tiefe**: Die Länge bleibt dazwischen. **Optimierte Länge auf ganze Meter aufrunden** ist standardmäßig an.
2. **Grenzwerte gelten für**, **Min.** und **Max. Fluidtemperatur**: wie in Kapitel 8.2. T_min und T_max werden benötigt: Ein leeres Feld ist rot mit dem Vorlagenwert als Hinweis, und das Fenster lässt sich nicht speichern.
3. **Änderung der Bodentemperatur an der Grundstücksgrenze begrenzen** mit **Max. Temperaturänderung an der Grundstücksgrenze**: Die Optimierung hält diese Grenze an den Messpunkten ein.
4. **Tiefe der Bodenrandbedingung**: wo entlang der Sonden die Bodentemperatur geprüft wird. Empfohlen ist **Ungünstigste Tiefe** (an jedem Messpunkt die Tiefe mit der größten Änderung); **Mitte der aktuellen Länge**, **Mitte der Startlänge** und **Feste Tiefe** eignen sich für frühe Planungsphasen.
5. Mit mehreren EWS-Anlagen: **Auch auf der konvexen Hülle aller EWS-Anlagen begrenzen** begrenzt die Änderung der Bodentemperatur zusätzlich auf der konvexen Hülle um die Flächen aller Anlagen, mit **Max. Temperaturänderung auf der Hülle** in K (leer: der kleinste Grenzwert der Anlagen). Die Einstellung gilt für alle EWS-Anlagen des Projekts; die Live-Optimierung zeichnet die Hülle strichpunktiert.
6. **Numerische Einstellungen**: Simulationsdauer, Zeitschritt und Modell wie in Kapitel 8.1; **Max. Iterationen**; **Konvergenzschwelle: Längenänderung** und **Lageänderung** (Standard 0,5 m und 0,1 m): Die Optimierung hört früher auf, wenn sich Länge und Positionen weniger ändern.

Sondenabstand und Grenzabstand stellen Sie in der Anlagenkonfiguration ein (Kapitel 4.4).

Mit einer **Feste Tiefe** wirkt die Bodentemperaturgrenze nur, solange die Sonden tiefer reichen. Nicht jedes Modell unterstützt jede Regel: **Gleichförmiger Wärmestrom** nur die Mitte der aktuellen Länge (L/2), **Gekoppelt 2D** jede außer dieser. Ein gemeinsamer Lauf verwendet die Regel seiner ersten optimierten Anlage; eine gemeinsame Simulation liest beim Mittel der L/2 der Anlagen. Ein Projekt, das gespeichert wurde, bevor die ungünstigste Tiefe Standard wurde, behält seine Regel (ein Hinweis sagt das).

## Aufrunden, Längenkorrektur, Endkontrolle

Nach jeder Optimierung folgen drei Schritte; die Ergebnisse nennen, was dabei geschah:

1. **Aufrunden** auf ganze Meter (nie über die max. Tiefe).
2. **Längenkorrektur**: Die endgültige Anordnung wird mit den bis zu ihrer Länge gemittelten Bodenwerten geprüft. Bindet eine Grenze, ändert sich die Länge in ganzen Metern, bei gleichen Positionen (zum Beispiel „135 → 134 m“).
3. **Endkontrolle**: Die endgültige Anordnung wird simuliert und gegen alle Grenzwerte geprüft. Verletzt sie noch eine Grenze, zeigen die Ergebnisse eine Warnung.

Die Längenkorrektur prüft mit dem, was die Endkontrolle verwendet: den bis zur geprüften Länge gemittelten Bodenwerten, dem Temperaturprofil der Schichten und, wenn er gilt, dem variablen Volumenstrom. Sie ändert die Länge nach oben oder unten (ohne Aufrunden in 0,1 m) auf die kürzeste Länge, die alle Grenzen einhält; ohne Schichten, die sich mit der Tiefe ändern, und ohne variablen Volumenstrom gibt es nichts zu korrigieren. Die Endkontrolle mittelt die Bodenwerte erneut bei der endgültigen Länge und liest die Bodentemperaturgrenze an der Grundstücksgrenze; Ergebnisse und Bericht nennen beide Mittelungstiefen.

Die Berechnungsseite zeigt „Die Länge wird für die Endkontrolle korrigiert…“ und dann „Letzte Anordnung wird simuliert…“. Die Prüfungen erscheinen in jedem Diagramm in einem grauen Band nach einer gepunkteten Linie (**Endkontrolle**), als leere Punkte auf einer gestrichelten Linie, der letzte (das Ergebnis) gefüllt; sie zählen nicht als Iterationen. Die Diagramme zeigen nur die Werte, die die Optimierung prüft: Der Boden einer simulierten Anlage hat keine Linie. Die Hinweise des Laufs, die Ergebnisse (Kennwert **Längenkorrektur**; die Rundungszeile heißt dann **Aufgerundet (Länge der Optimierung)**) und der Bericht sagen, was korrigiert wurde. Hält keine Länge bis zur max. Tiefe alle Grenzen ein, ist der Kennwert rot, und ein Hinweis nennt die Grenzen. Verlängert die Korrektur eine Anordnung, die schon die Optimierung über einer Grenze ließ (zum Beispiel nach der Höchstzahl an Iterationen), sagt der Hinweis das und nennt die Grenze. In einem gemeinsamen Lauf wird jede optimierte Anlage für ihre eigenen Grenzen korrigiert; ist die Bodentemperaturgrenze auf der Hülle aller Flächen oder eine Fluidgrenze einer simulierten Anlage verletzt, werden alle optimierten Anlagen um denselben Prozentsatz verlängert.

**Vollständig neu optimieren** (Kapitel 12.6): Die Längenkorrektur behält die Positionen, die die Optimierung mit den Bodenwerten der Referenztiefe gefunden hat. Nach einer Rückfrage startet der neue Lauf auf der Berechnungsseite, ausgehend von dieser Anordnung (in den Zellen der Startanordnung). Das Fenster Untergrund wird nicht geändert, und das neue Ergebnis ersetzt die gezeigten Ergebnisse: Speichern Sie diese vorher als Szenario. Die Schaltfläche ist gesperrt (der Grund steht im Tooltip) für einen aus einem Szenario gezeigten Lauf, wenn sich die Eingaben seit dem Lauf geändert haben oder nicht bekannt sind, für einen abgebrochenen Lauf, während einer Berechnung und wenn die aktiven Anlagen nicht die des Laufs sind.

# Zusammenfassung

Die **Zusammenfassung** zeigt vor der Berechnung alle gespeicherten Eingaben jeder aktiven Anlage und markiert, was fehlt oder ungewöhnlich ist. Prüfen Sie sie vor jeder Berechnung.

## Eingaben prüfen

1. Klicken Sie in der Projektübersicht auf **Zusammenfassung**.
2. Lesen Sie die Abschnitte jeder aktiven Anlage (Untergrund, EWS, Anlagenkonfiguration, Wärme-/Kältebedarf, Simulationsparameter, Optimierung). Unter dem Namen der Anlage steht, ob sie simuliert oder optimiert wird.
3. Rote Zeilen blockieren die Berechnung; gelbe Zeilen sind Hinweise und blockieren nicht.
4. **Öffnen** im Kopf eines Abschnitts öffnet das zugehörige Fenster. Korrigieren Sie dort und speichern Sie.
5. **Export** speichert die Zusammenfassung als PDF oder HTML.

![Zusammenfassung (für das Bild: Wärmekapazität der Verfüllung geleert). (1) Die Eingabe, die die Berechnung blockiert, mit der roten Meldung und dem Vorlagenwert.](img/de/21_summary_blocking.png){width=70%}{#fig-summary}

Die Fußleiste der Projektübersicht zeigt den Zustand auf einen Blick: **Zusammenfassung** gelb mit **Hinweise prüfen** (die Berechnung kann starten) oder rot mit **Eingaben korrigieren**; dann ist **Berechnung** grau.

![Fußleiste mit einer zu korrigierenden Eingabe. (1) Zusammenfassung: Eingaben korrigieren; (2) Berechnung ist grau, bleibt aber anklickbar und nennt die Eingaben.](img/de/41_footer_blocked.png){#fig-footer}

Was einige Zeilen zeigen:

| Abschnitt | Zeilen |
|---|---|
| Untergrund | **Fließrichtung** als Azimut („225° (SW)“); die Geschwindigkeit, mit „aus k_f = …, i = …“, wenn sie daraus berechnet wurde; **Wirksame Geschwindigkeit v_eff** („… m/s (Grundwasserleiter 90 von 120 m)“), solange die markierten Schichten nur einen Teil des Untergrunds abdecken |
| EWS | **Rohrabstand** mit seinem Bezug, z. B. „70 mm (Mittelpunktabstand gegenüberliegender Rohre)“ |
| Anlagenkonfiguration | **Sondenabstand** und **Grenzabstand** (leer: halber Sondenabstand); ein gelber Hinweis mit den ersten 10 Paaren, die näher liegen als der Sondenabstand, z. B. „EWS-Paare näher als 8 m: BHE-1–BHE-2 (6.00 m), …“, nicht blockierend (die Berechnung fragt vor dem Start) |
| Wärme-/Kältebedarf | **Daten**, **Kühlen**, **COP** (ein Wert oder „Monatswerte 3.9–5.2“), **EER**, **Warmwasser**, **Heizspitzen**, **Erdlast (Jahr 1)**, wie die Rechnung sie nutzt |
| Simulationsparameter, Optimierung | **Fluidtemperaturgrenzen**, **Grenzwerte gelten für** (wenn nicht der Sondenausgang), **Startanordnung** |

**Öffnen** schließt die Zusammenfassung. Der Export heißt `<Projekt>_Zusammenfassung.pdf`; er ist ein Dokument auf der A4-Seite des Berichts, keine Projektdatei.

## Wenn die Berechnung blockiert ist

1. Klicken Sie auf die graue Karte **Berechnung**. Die Meldung listet die Eingaben, die zu korrigieren sind, je Zeile mit Anlage und Fenster (hier „EWS-Anlage 1 – EWS“).
2. Klicken Sie auf **Zusammenfassung öffnen** und dort beim Abschnitt auf **Öffnen**.
3. Korrigieren Sie die Eingabe, speichern Sie und starten Sie die Berechnung erneut.

![Die Berechnung kann noch nicht starten: die Liste der Eingaben mit Anlage, Fenster und Meldung.](img/de/22_blocked_start.png){width=55%}{#fig-blocked}

> Hinweis: Ein leeres Pflichtfeld ist ein Fehler und blockiert die Berechnung. Die Meldung nennt den Vorlagenwert als Hinweis; übernehmen Sie ihn nur, wenn er zu Ihrer Anlage passt. Felder, die grau „(Standard)“, „aus“ oder „optional“ zeigen, dürfen leer bleiben.

## Eingabeprüfung, Plausibilitätswarnungen und Gefrierpunkt

**Zahlen** dürfen ein Dezimalkomma oder einen Dezimalpunkt haben („2,0“ = 2.0) und einen Exponenten („1,5e-7“). Einheiten, Buchstaben, Leerzeichen in einer Zahl, „nan“ / „inf“ und Tausendertrennzeichen („1.234,5“, „1 000“) werden abgelehnt.

| Eingabe | Erlaubt |
|---|---|
| qGEO | 0 bis 0,5 W/m² (ein Hinweis für Werte in mW/m²) |
| T0 | 0 bis 40 °C (ein Kelvin-Hinweis über 200) |
| Grundwassergeschwindigkeit v | 0 bis 0,01 m/s (Hinweise ab 1·10⁻⁵ m/s) |
| Volumenstrom | über 0, höchstens 20 m³/h je Sonde |
| Temperaturspreizung | über 0, höchstens 30 K |
| Bohrlochdurchmesser | 50 bis 400 mm |
| Verfüllung, Fluid | die Grenzen der Bibliothek |
| Schichten | Tiefen nehmen von oben nach unten zu; keine zwei Schichten enden in derselben Tiefe |

Pflichtfelder sind die Sondengeometrie, die Verfüllung (λ, c, ρ), die Werte des Fluids (λ, c, ρ, η), T0, qGEO, mit Grundwasser die Geschwindigkeit und die Fließrichtung, der Volumenstrom (mit fester Spreizung die Spreizung beim Heizen) sowie T_min und T_max (Simulationsparameter, sonst Optimierungsparameter). Ein Lastprofil nur mit Nullen wird nicht berechnet. Überlappende EWS werden nie berechnet; zwei EWS näher als 2 m ergeben einen Hinweis des Laufs. Projekte früherer Versionen mit solchen Eingaben (leeres qGEO, leere Geometrie-, Verfüllungs- oder Fluidwerte oder leerer Volumenstrom, ein leeres T_min oder T_max, ein unlesbarer Wert, gleiche Schichttiefen, eine Last von null, überlappende EWS) sind blockiert, bis die Eingaben korrigiert sind; frühere Versionen rechneten sie mit Vorlagenwerten. Ein Untergrund- oder EWS-Fenster, das nie gespeichert wurde, steht in der Zusammenfassung als „nicht erfasst“ und verhindert die Berechnung, ebenso nie gespeicherte Optimierungsparameter einer optimierten Anlage („Optimierung ist gewählt, aber nicht gespeichert“).

**Plausibilitätswarnungen**: Werte außerhalb eines üblichen Bereichs sind gelb mit einem Hinweis und stehen als Hinweise in der Zusammenfassung: λ und cᵥ des Bodens, Verfüllung, Fluid, Durchfluss je Sonde, Sondentiefe, Sondenabstand, Grenzabstand, min. und max. Tiefe, Lasten je Meter und die Temperaturspreizung bei Spitzenlast. Die Bereiche sind ein Entwurf nach VDI 4640 und üblicher Praxis; eine Warnung blockiert nie das Speichern oder eine Berechnung. In einem dichten Feld wächst die Leistung nicht im Verhältnis zur Zahl der Sonden: In einem Testfeld nehmen 24 statt 12 EWS etwa das 1,65-Fache der Leistung auf (GHEtool bestätigt das).

**Gefrierpunkt**: Das mitgelieferte Wasser, MEG 25 % und MPG 25 % haben einen. Ergebnisse, Zusammenfassung und Bericht warnen, wenn die niedrigste Fluidtemperatur (Sondeneingang oder -ausgang) darunter fällt oder ihm näher als 1 K kommt; die Berechnung verwendet ihn nicht.

# Berechnen

Die Karte **Berechnung** startet die Simulation oder Optimierung aller aktiven Anlagen. Dieses Kapitel zeigt, was beim Start gefragt wird, wie Sie den Verlauf verfolgen und was bei einem Fehler zu tun ist.

## Berechnung starten

1. Speichern Sie alle offenen Eingabefenster.
2. Klicken Sie auf **Berechnung**. Mehrere aktive Anlagen werden immer gemeinsam in einem Untergrund berechnet, jede in ihren eigenen Jahren, mit eigener Last und eigenen Grenzwerten.
3. Liegen Sonden näher als d_min, fragt OptiGeoS standardmäßig nach (@fig-dmin). **Berechnen** startet trotzdem, **Abbrechen** nicht.

![Rückfrage bei Sonden näher als d_min (für das Bild: BHE-2 3 m von BHE-1).](img/de/42_bhe_distance_question.png){width=55%}{#fig-dmin}

Eine **Simulation** zeigt ein kleines Fenster **Berechnung läuft**; **Abbrechen** stoppt sie in etwa einer Sekunde, ohne Ergebnis. Am Ende öffnet sich die Seite **Simulationsergebnisse** (Kapitel 12.2).

Beim Abbrechen meldet die Statusleiste „Simulation wird abgebrochen …“, danach „Simulation abgebrochen: kein Ergebnis.“ Nur die erste Berechnung nach dem Programmstart kann einige Sekunden länger zum Anhalten brauchen.

## Optimierung verfolgen

Eine Optimierung läuft auf der Seite **Optimierung durchführen**. **Zurück** führt zur Projektübersicht, während die Optimierung weiterläuft; **Optimierung läuft – anzeigen** unten rechts in der Statusleiste öffnet die Seite wieder. **Schließen** schließt die Seite und stoppt einen noch laufenden Lauf.

![Optimierung läuft (Länge, EWS-Anlage 1, Iteration 2). Links „Optimierung läuft…“ und die Optimierungs-Konfiguration; Mitte die Sondenanordnung (live) und der Optimierungsverlauf: Sondenlänge, min. und max. Fluidtemperatur am Sondeneingang und Boden-ΔT an der Grundstücksgrenze mit ihren Grenzen; rechts die Sonden.](img/de/23_optimization_running.png){#fig-running}

- Oben stehen die **Iteration** und die aktuelle Länge. Iteration 0 ist die Startanordnung (leeres Quadrat in den Diagrammen).
- **Abbrechen** in der linken Spalte unter der Konfiguration beendet den Lauf nach der nächsten Iteration. **Hinweise (n)** nennt, mit welchen Eingaben gerechnet wird.
- Am Ende sagt die Karte oben links, wie der Lauf endete, und nennt die Länge jeder Anlage. Das graue Band **Endkontrolle** zeigt Längenkorrektur und Endkontrolle (Kapitel 9.3). **Details und Hinweise (n)** öffnet das vollständige Ergebnis; **Layout exportieren (GeoJSON)** schreibt die Anordnung.

![Optimierung abgeschlossen: „Optimierung konvergiert“, EWS-Anlage 1: 134 m, 25 Sonden (korrigiert von 135 m); rechts im Verlauf das graue Band Endkontrolle.](img/de/49_optimization_finished.png){width=85%}{#fig-finished}

> Hinweis: „Optimierung beendet, nicht konvergiert“ mit „Iterationsgrenze erreicht“: Die Höchstzahl an Iterationen ist erreicht. Prüfen Sie das Ergebnis; erhöhen Sie bei Bedarf **Max. Iterationen**. „Optimierung beendet, Grenzwerte überschritten“: Eine Grenze ist verletzt; die Details nennen sie.

**Max. Iterationen** zählt Iteration 0 als erste Iteration, bei 20 endet der Zähler also bei 19 (das **i** neben **Iteration** erklärt es). Eine Längensuche (feste Positionen) beginnt mit der min. und der max. Tiefe als Iterationen 0 und 1. **Hinweise (n)** nennt auch die Mittelungstiefe und den Zeitschritt. Die Ergebniskarte kennzeichnet eine simulierte Anlage als solche und zeigt eine Anlage, die eine Grenze verletzt, in Rot. **Details und Hinweise (n)** nennt Ausgang, Iterationen, Längen, warum eine Längensuche oder die Konvergenzschwellen den Lauf beendeten, die verletzten Grenzen mit Rat und die Hinweise zu den Eingaben und zum Ablauf.

## Fehlermeldungen

Jede Berechnung prüft zuerst ihre Eingaben und nennt alle Probleme auf einmal. Schlägt ein Lauf fehl, sagt eine Meldung in einfachen Worten, was passiert ist und was zu prüfen ist.

![Fehlermeldung (für das Bild wurde der Volumenstrom auf −1 kg/s gesetzt): die Ursache in einer Zeile und Details einblenden…](img/de/24_error_details.png){width=55%}{#fig-error}

1. Korrigieren Sie die genannte Eingabe im genannten Fenster und starten Sie erneut.
2. **Details einblenden…** zeigt den technischen Text für den Support.

> Tipp: Jede Berechnung schreibt ein Laufprotokoll in den Ordner `logs` des Programms (oder des Benutzerdatenordners, wenn der Programmordner schreibgeschützt ist). Wenn Sie ein Problem melden, schicken Sie Projektdatei und Laufprotokoll mit.

Die Liste der Probleme beginnt mit „Bitte korrigieren Sie diese Eingaben vor der Berechnung:“, je eine Zeile mit Anlage und Fenster; eine Fehlermeldung endet mit dem, was zu prüfen ist („Bitte prüfen Sie: …“). Ein Ergebnis, das keine gültige Zahl ist, gilt nie als „eingehalten“. Das Laufprotokoll hält einen Fehler mit einem Code fest:

| Code | Bedeutung |
|---|---|
| E-INP | Eine Eingabe ist ungültig. |
| E-NUM | Die Berechnung hat ungültige Zahlen ergeben oder kann den Fall nicht lösen. |
| E-LAY | Die Anordnung oder die Grenzwerte lassen sich nicht einhalten. |
| E-INT | Interner Fehler. |
| E-MEM | Nicht genügend Arbeitsspeicher. |
| E-IO | Eine Datei konnte nicht gelesen oder geschrieben werden. |

## Gemeinsame Läufe mehrerer Anlagen

Sind mehrere Anlagen aktiv, berechnet **Berechnung** sie gemeinsam in einem Untergrund:

- Ein Untergrund: Jede EWS-Anlage verwendet die bis zu ihrer eigenen Tiefe gemittelten Bodenwerte, zwischen zwei Anlagen die Schichten bis zur geringeren Tiefe (Kapitel 5.1); das Temperaturprofil der Schichten ist für alle gleich.
- Eine Zeitachse mit dem kleinsten Zeitschritt der Anlagen.
- Jede optimierte Anlage behält ihre eigenen Fluidgrenzen an ihrer eigenen Stelle und ihre Bodentemperaturgrenze an ihrer Grundstücksgrenze. Eine simulierte Anlage ist fest und wird im Lauf nicht ausgelegt: Ihre Grenzen sind keine Randbedingungen der Optimierung (die optimierten Anlagen werden für sie nicht verlängert). Ihre Temperaturen werden ausgewertet, eine überschrittene Grenze erscheint als Hinweis, und ihre Sonden zählen im gemeinsamen Untergrund und für die Grenze auf der Hülle (Kapitel 9.2). In einer Simulation aller Anlagen werden die Grenzen jeder Anlage geprüft und gemeldet.
- Jede aktive Anlage nimmt teil, sodass ihre Sonden die anderen beeinflussen; eine nicht aktive Anlage nicht.
- In einer Optimierung halten die Sonden d_min auch zu den Sonden der anderen Anlagen ein.
- Nach der Optimierung werden die Längen der optimierten Anlagen korrigiert (Kapitel 9.3).

Die Ergebnisse zeigen alle Anlagen zusammen oder eine einzelne (**Anzeigen**, Kapitel 12.2).

# Ergebnisse

Die Ergebnisse zeigen, ob die Anlage die Grenzwerte einhält, wie sich Fluid und Untergrund über die Jahre verhalten und, nach einer Optimierung, welche Länge und Anordnung gefunden wurden.

## Die beiden Ergebnisseiten

- **Simulationsergebnisse** öffnet sich direkt nach einer Simulation: Kennwerte, Genehmigungskriterien, Diagramme und Szenarien (12.2 bis 12.4).
- Die Karte **Ergebnisse** (auch im Menü **Berechnung**) öffnet für jeden Lauf **Ergebnisse und Sondenanordnung** (12.5). Nach einer Optimierung heißt diese Seite **Ergebnisse Optimierung** (12.6). Der Tooltip der Karte nennt die Seite.

> Hinweis: **Simulationsergebnisse** öffnet sich nur direkt nach einer Simulation. Um die Kennwerte später wiederzusehen, speichern Sie den Lauf als Szenario (12.7) oder rechnen Sie erneut.

Ist beim Ende einer Simulation eine andere Seite offen, sagt das die Statusleiste, und die Karte **Ergebnisse** öffnet den Lauf auf der Seite **Ergebnisse und Sondenanordnung**. Die Hinweise einer Berechnung erscheinen in der Sprache des Programms, auch bei früher gespeicherten Ergebnissen; Ergebnisse, die vor dieser Version gespeichert wurden, behalten die Sprache ihrer Berechnung.

## Kennwerte und Genehmigungskriterien

![Simulationsergebnisse von EWS-Anlage 1 (10 Jahre, stündlich). (1) Kennwerte, weitere beim Blättern; (2) Zeitraum des Diagramms; (3) Registerkarte Untergrundtemperatur. Rechts die gezeigten Temperaturen und Szenarien zum Vergleich.](img/de/25_simulation_results.png){width=90%}{#fig-simresults}

Die Spalte **Kennwerte** nennt jeden Wert mit Urteil („✓ eingehalten“ oder „✗ nicht eingehalten“) und Grenze:

- **Min.** und **Max. Fluidtemperatur** an der Stelle, für die die Grenzwerte gelten (hier am Sondeneingang), darunter klein der Wert am Sondenausgang;
- **Max. ΔT im Untergrundtemperaturfeld** (die größte Änderung in der Karte, die Bohrlochwand eingeschlossen; nur zur Anzeige);
- **Entzug / Einspeisung** (MWh/a), **Spitze Entzug / Einspeisung** (kW) und **Spezifisch** (W/m, kWh/(m a)) im ersten Jahr;
- die Mittelungstiefe der Bodenkennwerte und Hinweise wie laminare Strömung; wenn gesetzt, der Anteil freier Kühlung (eine Abschätzung);
- **Hinweise (n)** und die Schaltfläche **Genehmigungskriterien**.

![Die Spalte Kennwerte mit dem Hinweis auf laminare Strömung. (1) Genehmigungskriterien.](img/de/47_key_figures.png){width=20%}{#fig-keyfigures}

Die Schaltfläche **Genehmigungskriterien** fasst zusammen, ob alle geprüften Grenzen eingehalten sind (Fluidtemperatur, ΔT an der Grundstücksgrenze): grün **eingehalten**, rot **nicht eingehalten** (der Tooltip nennt die Grenze) oder grau **keine Grenzwerte**. Ein Wert, der keine gültige Zahl ist, heißt „✗ nicht gültig“ und gilt nie als eingehalten.

![Genehmigungskriterien: eingehalten.](img/de/29_permit_criteria.png){width=35%}{#fig-permit}

**Spezifisch** gilt für die größere Richtung. **Freie Kühlung** lautet „… der Kühlenergie gedeckt (Grenze … °C, Abschätzung)“, gelb, wenn passive Kühlung Stunden über der Grenze hat oder der Anteil unter dem eingegebenen liegt; der Tooltip nennt diese Stunden und das wärmste Fluid beim Kühlen. Mit Spitzenlasten der Monatstabelle enthalten min. und max. Fluidtemperatur die Spitzen (der Tooltip nennt die Spitze), gefolgt vom Bereich mit den Monatsmitteln. Mit variablem Volumenstrom gelten min. und max. für die Stunden mit laufender Pumpe, dazu kommen **Sondeneingang min. / max. (Pumpe in Betrieb)** (außer die Grenzwerte gelten schon am Sondeneingang) und **Volumenstrom: variabel bei fester Spreizung …** mit dem Bereich je Sonde und dem Anteil der Stunden mit Pumpe aus.

Bei einem gemeinsamen Lauf wählt **Anzeigen** über den Spalten **Alle EWS-Anlagen** (ein Block je Anlage, die Werte aller Anlagen zusammen mit dem Boden-ΔT auf der Hülle aller Flächen, die Genehmigungskriterien jeder Anlage, jede Anlage in ihrer Farbe) oder eine Anlage (die Karte der Untergrundtemperatur zeichnet dann die Sonden der anderen blass); laminare Strömung wird je Anlage genannt. **Hinweise (n)** listet die Hinweise des Laufs: verwendete Eingaben, Mittelungstiefe, Aufrunden, Zeitschritt und EWS-Paare näher als d_min.

## Fluidtemperatur

1. Wählen Sie über dem Diagramm den **Zeitraum**: **Gesamter Zeitraum**, **Letztes Simulationsjahr** oder einen Bereich mit **ab** und **bis**.
2. Wählen Sie rechts die Kurven: **Mittlere Fluidtemperatur**, **Sondeneingang**, **Sondenausgang**.
3. Wählen Sie unter **Szenarien** gespeicherte Läufe, um ihre Kurven zu vergleichen.

![Fluidtemperatur im letzten Simulationsjahr („Monat im Jahr 10“) mit den Grenzlinien T_max und T_min am Sondeneingang.](img/de/28_last_year_chart.png){width=55%}{#fig-lastyear}

Mit Spitzenlasten markiert das Diagramm die Spitzen. Jedes Diagramm hat dieselbe Werkzeugleiste: Ansicht zurücksetzen (oder Doppelklick), verschieben, zoomen, zuschneiden und speichern (PNG, SVG, PDF); das Mausrad zoomt.

Die Legenden stehen unter den Diagrammen; die Zeitachse heißt „Zeit [a]“, die Grenzlinien nennen die Stelle der Grenzwerte, und die geprüfte Kurve liegt obenauf. **Zuschneiden** zeichnet den zugeschnittenen Teil sofort neu; Ansicht zurücksetzen führt zurück. Auf den Karten passen sich die Sondenmarkierungen dem Zoom an; ein Klick hebt eine Sonde hervor.

## Untergrundtemperatur

Die Registerkarte **Untergrundtemperatur** zeigt einen waagerechten Schnitt durch den Untergrund über der Hintergrundkarte, in der Tiefe z (standardmäßig die halbe Sondenlänge). Das grüne Polygon ist das Grundstück (**Freifläche**), die Punkte sind die Sonden.

1. Wählen Sie **Temperatur [°C]** oder **Änderung ΔT [K]** (gegenüber dem ungestörten Untergrund).
2. **Hintergrundkarte** blendet die Karte darunter ein oder aus.
3. **Schnitttiefe z**, **Puffer**, **Gitter** und **Karte neu berechnen** zeigen eine andere Tiefe oder Ausdehnung (nur Anzeige); **Karte des Laufs** führt zurück.

![Karte der Untergrundtemperatur, Schnitt in z = 60 m. (1) Auswahl Temperatur oder Änderung ΔT; hier die Temperatur, etwa 12,4 bis 15,9 °C.](img/de/26_ground_temperature_map.png){width=75%}{#fig-mapT}

![Dieselbe Karte als Änderung ΔT, 0 bis etwa 3,4 K. (1) Auswahl Temperatur oder Änderung ΔT. Die Erwärmung liegt am Südrand des Grundstücks, wo die Sonden stehen.](img/de/48_ground_temperature_change.png){width=75%}{#fig-mapdT}

> Tipp: Das Speichersymbol über der Karte speichert sie wie gezeigt, zum Beispiel die ΔT-Karte für einen Antrag.

Bei einem gemeinsamen Lauf liegt der Schnitt beim Mittel der L/2. Die Karte liegt über der in der Anlagenkonfiguration gewählten Hintergrundkarte, mit dem Quellenvermerk der Ebene in der Ecke; die Wahl von Temperatur oder ΔT wird gespeichert, und beide Ergebnisseiten folgen ihr. Der Text am Mauszeiger nennt x, y und T (oder ΔT). Wird eine Anlage eines gemeinsamen Laufs gezeigt, sind die anderen Flächen gestrichelt. Eine neu berechnete Karte wird nicht gespeichert und nicht im Bericht verwendet; sie braucht die Eingaben des Laufs (ein Lauf dieser Sitzung oder eines gespeicherten Szenarios), und das gleichförmige Modell erlaubt nur L/2. Die Kartenkacheln liegen im Ordner `tile_cache` des Benutzerdatenordners, der jederzeit gelöscht werden kann; ohne Internetverbindung haben nur in den letzten Tagen gesehene Karten einen Hintergrund (eine OpenStreetMap-Kachel wird höchstens 7 Tage nach ihrem Ablauf gezeigt).

## Ergebnisse und Sondenanordnung

Die Karte **Ergebnisse** öffnet diese Seite für jeden Lauf.

![Ergebnisse und Sondenanordnung nach der Simulation: Ergebnisse von „Aktuelle Ergebnisse“, die Registerkarten Sondenanordnung, Fluidtemperatur und Thermisches Modell; rechts die Sondenfeldkonfiguration; unten Export.](img/de/44_results_borehole_layout.png){width=75%}{#fig-resultslayout}

- **Ergebnisse von**: die aktuellen Ergebnisse oder ein mit einem Szenario gespeicherter Lauf (seine Eingaben werden nicht geladen).
- **Sondenanordnung**: die Sonden auf der Karte; **Fluidtemperatur**: wie in 12.3; **Thermisches Modell**: die Karte der Untergrundtemperatur mit Farbskala.
- **Sondenfeldkonfiguration**: die wichtigsten Zahlen der Anlage. Bei einer gemeinsamen Berechnung wählt **Anzeigen** **Alle EWS-Anlagen** oder eine einzelne.
- **Export** schreibt die Sondenkoordinaten (Kapitel 13.4).

Die Karte **Sondenanordnung** verwendet die Hintergrundkarte und die eigenen Ebenen der Anlagenkonfiguration, mit einer Ebenenauswahl, wenn es mehrere gibt. Mit **Alle EWS-Anlagen** hat die Sondenfeldkonfiguration einen Block je Anlage und dann Sonden, Bohrmeter und Boden-ΔT aller Anlagen zusammen; beide Karten und das Fluiddiagramm folgen der Wahl. Die Sondenfeldkonfiguration scrollt für sich; Diagramme und Karten sind so hoch wie der sichtbare Teil des Fensters.

## Ergebnisse Optimierung

Nach einer Optimierung nennt die Seite **Ergebnisse Optimierung** zusätzlich das ΔT an der Grundstücksgrenze, das Aufrunden, die **Längenkorrektur** und die Tiefen, bis zu denen die Bodenwerte gemittelt wurden. **Vollständig neu optimieren** optimiert noch einmal mit der korrigierten Länge als Referenztiefe; das kann die Auslegung um etwa einen Meter verkürzen.

**In das Projekt übernehmen** schreibt die optimierte Länge (bei einem Systemdesign auch die Positionen) in die Eingaben der Anlage:

1. Klicken Sie auf **In das Projekt übernehmen**. Die Rückfrage nennt die Änderung, zum Beispiel „Sondenlänge 120 m → 134 m“.
2. Lassen Sie **Zuerst die aktuellen Eingaben und diese Ergebnisse als Szenario speichern** angehakt: Mit diesem Szenario machen Sie die Übernahme rückgängig.
3. Klicken Sie auf **Übernehmen**. Die Anlage wechselt auf **Simulation**. Speichern Sie das Projekt; vorher wird nichts in die Datei geschrieben.
4. Simulieren Sie die übernommene Auslegung einmal: Dann haben Sie Kennwerte, Diagramme und Genehmigungskriterien des endgültigen Entwurfs für den Bericht.

![Ergebnisse Optimierung: rechts ΔT an der Grundstücksgrenze, Aufgerundet (Länge der Optimierung) +0,34 m, Längenkorrektur 135 → 134 m, Vollständig neu optimieren und (1) In das Projekt übernehmen.](img/de/27_optimization_results.png){width=70%}{#fig-optresults}

![Rückfrage „Den optimierten Entwurf in das Projekt übernehmen?“ mit der Änderung, dem Hinweis auf die Projektdatei und dem Häkchen für das Szenario.](img/de/43_adopt_question.png){width=65%}{#fig-adopt}

Bei einem Systemdesign behalten Pilotbohrungen Namen und Position, und die Rückfrage nennt die Anzahl der Positionen. Das Szenario heißt „Vor der Übernahme <Datum>“. Danach sagen die Ergebnisse, dass sich die Eingaben seit dem Lauf geändert haben, und eine gespeicherte Startanordnung ist veraltet. **In das Projekt übernehmen** ist gesperrt (der Grund steht im Tooltip) für einen aus einem Szenario gezeigten Lauf (das Szenario zuerst laden), wenn sich die Eingaben seit dem Lauf geändert haben oder nicht bekannt sind, für eine nicht aktive Anlage, solange die Anlagenkonfiguration der Anlage offen ist, und während einer Berechnung. Ein gemeinsamer Lauf nennt je Anlage die Mittelungstiefen, z. B. „100 m (Optimierung), 106 m (Endkontrolle)“.

## Szenarien

Ein Szenario hält einen Stand fest: die Eingaben und, wenn auf einer Ergebnisseite gespeichert, den Lauf. So vergleichen Sie Varianten, etwa 20 statt 25 Sonden. **Speichern** auf einer Ergebnisseite speichert die Ergebnisse als neues Szenario oder überschreibt ein gespeichertes. **Szenarien** in der Kopfzeile (oder im Menü **Datei**) öffnet die Liste: **Aktuellen Stand als neues Szenario speichern**, **Szenario laden** (ersetzt nach Rückfrage die Eingaben), **Umbenennen**, **Kopieren** und **Löschen**. Zum Vergleich wählen Sie zwei oder drei Szenarien mit Strg+Klick und klicken auf **Szenarien vergleichen (A/B)**. Ein Szenario mit Ergebnissen kann im Bericht die Vorzugsvariante sein.

Die Karte **Ergebnisse** zeigt den letzten Lauf dieser Sitzung; ohne Szenario sind seine Ergebnisse nach der nächsten Berechnung weg. In einem schmalen Fenster stehen die Schaltflächen der Szenarien-Seite in zwei Reihen. Öffnen und Speichern eines Projekts einer früheren Version markiert seine gespeicherten Ergebnisse nicht als geändert; freie Kühlung, Monats-COP, Warmwasser aus der Datei oder ein anderer Bezug des Rohrabstands zählen als Änderung.

# Bericht und Export

Der Bericht fasst Eingaben, Ergebnisse und Bewertung in einem Dokument für Genehmigungsbehörde oder Bauherrn zusammen. Er rechnet nichts neu, sondern liest die Ergebnisse des Laufs und die Eingaben, mit denen gerechnet wurde.

## Das Berichtsfenster

1. Klicken Sie in der Projektübersicht auf **Bericht**. Die Seite **Berichtsvorschau** öffnet sich.
2. **Dokument**: **Bericht** (vollständiger technischer Nachweis) oder **Kurzbericht** (3 bis 5 Seiten).
3. **Berichtssprache**: **Deutsch** oder **English**; Texte, Tabellen, Diagramme und Zahlenformat folgen ihr.
4. **Vorzugsvariante**: die aktuellen Ergebnisse oder ein Szenario mit Ergebnissen. Die anderen Szenarien mit Ergebnissen erscheinen im Variantenvergleich.
5. **Kapitel**: Häkchen für Kapitel, Abbildungen und Anlagen; Pflichtteile sind gesperrt.
6. Prüfen Sie die Vorschau in der Mitte: Sie zeigt das PDF Seite für Seite, wie es gespeichert wird.
7. Wählen Sie das **Berichtsformat** (PDF, HTML oder DOCX) und klicken Sie auf **Bericht generieren**.

![Berichtsvorschau: links Dokument, Berichtssprache, Vorzugsvariante, Berichtsangaben… („Entwurf · Version 1.0 · 6 Texte fehlen“) und Kapitel; Mitte die A4-Vorschau (16 Seiten); rechts Berichtsformat, Vorschau aktualisieren und Bericht generieren.](img/de/30_report_window.png){width=75%}{#fig-report}

Bei mehreren gemeinsam berechneten Anlagen wählen Kästchen, welche Anlagen vollständig berichtet werden; die anderen erscheinen als Nachbaranlagen.

## Berichtsangaben und Fotos

Was das Programm nicht wissen kann, geben Sie einmal unter **Berichtsangaben…** ein, für Bericht und Kurzbericht: Firma, Version, Stand, Status (Entwurf, geprüft, freigegeben) und Bearbeiter; Aufgabenstellung, Annahmen und Unterlagen; Standort, Gebäudenutzung, Geologie und Herkunft der Lastdaten; Empfehlung, weitere Gültigkeitsbedingungen und offene Punkte. Solange der Status Entwurf oder geprüft ist, steht für einen fehlenden Text eine markierte Lücke „Angaben ergänzen: …“ im Bericht; freigegeben entfallen leere Texte.

Fotos und Pläne fügen Sie auf der Seite der Anlage unter **Bilddokumentation** hinzu (Kapitel 3.3).

Dort ändern Sie die Reihenfolge mit den Schaltflächen oder durch Ziehen und Ablegen. Ein Klick auf die Vorschau oder ein Doppelklick in der Liste zeigt ein Bild groß in einem eigenen Fenster. Die Bilder werden beim Import verkleinert; sie gehören nicht zu einem Szenario und sind keine Berechnungseingabe. Die Anlage „Fotodokumentation und Pläne“ zeigt die Fotos der berichteten EWS-Anlagen.

## Der fertige Bericht

![Die ersten beiden Seiten des Berichts (Entwurf ohne Berichtsangaben, daher mit Platzhaltern): Titel, Freigabe- und Projekttabelle und Ergebnisblock auf Seite 1; Systemparameter, Lageplan der Sonden und Kapitel 2 auf Seite 2; unten die Fußzeile „Seite n von 16“.](img/de/31_report_pages.png){width=85%}{#fig-reportpages}

Der Bericht stellt das Ergebnis voran: Anzahl und Tiefe der Sonden, Gesamtbohrmeter, Fluidtemperaturen an der Stelle der Grenzwerte und ob die Kriterien eingehalten sind. Es folgen Eingaben, Berechnung, Varianten, Bewertung und Gültigkeitsbedingungen, in den Anlagen unter anderem Lageplan und Sondenkoordinaten. Das DOCX lässt sich in Word weiter bearbeiten.

## Export

- **Zusammenfassung**: **Export** in der Zusammenfassung schreibt PDF oder HTML (Kapitel 10.1).
- **Sondenkoordinaten**: **Export** auf **Ergebnisse und Sondenanordnung** oder **Ergebnisse Optimierung**. Wählen Sie das Koordinatenbezugssystem (WGS 84, ETRS89 / UTM Zone 32N oder 33N, DHDN / Gauß-Krüger Zone 3 oder 4; vorgeschlagen ist die UTM-Zone des Standorts) und den Dateityp (GeoJSON, CSV oder Shapefile). Jede Sonde erhält Name, Anlage, Länge, lokales X/Y, Breiten- und Längengrad und die Koordinaten im gewählten System.
- **Lastprofil und Diagramme**: **Exportieren** im Fenster Wärme-/Kältebedarf (Kapitel 7.5) und das Speichersymbol jedes Diagramms.

Die EPSG-Codes der Sondenkoordinaten sind 4326 (WGS 84), 25832 und 25833 (UTM) sowie 31467 und 31468 (Gauß-Krüger). Das lokale X/Y sind Meter östlich und nördlich des Projektstandorts, wie in der Tabelle der Anlagenkonfiguration. Eine Meldung nennt das verwendete System.

## Was der Bericht enthält

Der Bericht rechnet nichts neu: Er liest die Ergebnisse des Laufs, die verwendeten Eingaben, die Lastumrechnung des Bedarfsfensters, den Rohrabstand mit seinem Bezug und den Projektstandort mit seinen projizierten Koordinaten. Jede Fluidtemperatur ist an der Stelle benannt, für die die Grenzwerte gelten, z. B. „Fluidtemperatur am Sondeneingang (Wärmepumpenausgang)“. Der Kurzbericht enthält Ergebnis, entscheidende Eingangsdaten, Methodik, Nachweis und Gültigkeitsbedingungen.

- **Sprache**: Dezimalkomma auf Deutsch, Dezimalpunkt auf Englisch; Datum 25.11.2026 / 2026-11-25; der Dateiname. Ein Projekt ohne Wahl beginnt in der Sprache des Programms; das Fenster selbst bleibt in der Sprache des Programms. Die Berichtsangaben erscheinen wie eingegeben (nicht übersetzt). Die Hinweise der Berechnung erscheinen in der Berichtssprache; vor dieser Version gespeicherte Ergebnisse behalten die Sprache ihrer Berechnung, und eine Zeile sagt das.
- **EWS-Anlagen im Bericht**: ein Kästchen je Anlage mit ihrer Farbe („EWS-Anlage 1 · optimiert“). Standardmäßig ist jede optimierte Anlage angehakt, in einer gemeinsamen Simulation jede; mindestens eine bleibt angehakt. Die Wahl wird mit dem Projekt gespeichert, und die Kästchen folgen den Ergebnissen der Vorzugsvariante. Die anderen Anlagen erscheinen als Nachbaranlagen mit ihren Kenndaten (Berechnung, Anzahl × Tiefe, Fluidtemperaturen, Bewertung) in der Zusammenfassung, in der Tabelle „EWS-Anlagen im Projekt“ (Kapitel 3, immer bei mehr als einer Anlage), unter den Varianten (Kapitel 8), in den Voraussetzungen des Kurzberichts und grau in den Lageplänen. Mit zwei oder drei angehakten Anlagen haben die Kenngrößentabellen eine Wertespalte je Anlage, die anderen Tabellen eine graue Zeile mit dem Namen jeder Anlage, die Kapitel 4 und 9 einen Abschnitt je Anlage und die Gültigkeitsbedingungen die gemeinsamen und die jeder Anlage; das Langzeitdiagramm des Kurzberichts zeigt die Fluidtemperatur jeder Anlage an ihrer Stelle (den Sondenausgang, wenn die Stellen verschieden sind). Eine Anlage heißt wie in der Projektübersicht, sonst nach ihrer Nummer.
- **Varianten**: Der Vergleich nennt Sondenanzahl und -tiefe, Sondenabstand, Volumenstrom, Strömungsregime, WP-Betrieb, Kühlung, T_min / T_max und Status; die Vorzugsvariante ist markiert. Kapitel 8 „Untersuchte Varianten“ hat je Variante eine Spalte (die Vorzugsvariante hinterlegt); mehr als vier Varianten werden in einer zweiten Tabelle „(Fortsetzung)“ fortgesetzt; mit mehreren Anlagen gibt es eine Tabelle je Anlage.
- **Berichtsangaben…** enthalten auch Ort, Untersuchungsumfang, das Unterlagenverzeichnis (Unterlage, Herausgeber, Stand, Verwendung), Energiekonzept, Hydrogeologie, die Herkunft der Heiz-, Warmwasser- und Kühldaten, die Begründung der Varianten und die offenen Punkte mit Verantwortlich und Frist; weitere Gültigkeitsbedingungen stehen je eine Zeile. Die Zeile unter der Schaltfläche zeigt Status, Version und wie viele Texte noch fehlen. Das Fenster öffnet mittig; auf kleinen Bildschirmen scrollt jede Registerkarte.
- **Kapitel**: Pflicht sind im Bericht die Kapitel 1, 5, 6, 7, 9, 10 und 11 mit Ergebnisblock und langfristigem Fluidtemperaturverlauf, im Kurzbericht alle fünf Blöcke und die Freigabe. Wählbare Abbildungen: Sondenfeldplan, Übersichtskarte aus OpenStreetMap (braucht Internet; standardmäßig aus), Sondenquerschnitt, geologisches Profil mit der Untergrundtemperatur, monatlicher Wärmeentzug und -eintrag, Berechnungskette, Anordnungen der Varianten, Fluidtemperaturen und Karte der Untergrundtemperatur, finaler Lageplan mit Tiefen. Anlagen: Lageplan, Sondenkoordinaten (Rechenrahmen, ETRS89 / UTM, Breite / Länge), Eingangsdaten, Simulationsparameter, Monatswerte und Spitzenlasten, Berechnungsprotokoll, Fotos und Pläne.
- **Texte**: Die Grundwassergeschwindigkeit ist die Wärmetransportgeschwindigkeit v; eine im Fenster Untergrund eingegebene Darcy-Geschwindigkeit q steht mit dem Faktor darin („berechnet aus q: v = 1,73 · q“), eingegebene k_f und i ebenfalls, die Fließrichtung als Azimut („in Richtung 225° (SW, Azimut)“). Freie Kühlung erscheint als Abschätzung des Laufs, sonst die Temperatur als Planungsannahme. Die Heizspitzen sagen, ob sie das Warmwasser enthalten. Die Tabelle „Fluidtemperatur bei Spitzenlast“ im Anhang nennt den Sondenausgang; ein Hinweis dort sagt, wenn Spitzen am Monatsanfang eines gemeinsamen Laufs auf einem Schritt über 1 h Näherungen sind.
- **Gültigkeitsbedingungen** entstehen aus dem Lauf (Mindestvolumenstrom, Erdreichlasten, Betrieb der Wärmepumpe, Untergrundparameter, Sondenkonfiguration, Betriebszeitraum, Nachbaranlagen); eigene ergänzen Sie in den Berichtsangaben. Monatswerte ohne Spitzenlasten lassen „Spitze“ und „Volllaststunden“ der Energietabelle leer (ein Hinweis nennt den Grund). Bei variablem Volumenstrom steht das Strömungsregime beim Mindest- und beim Auslegungsvolumenstrom, jeweils mit der Reynolds-Zahl. Mit Spitzenlasten der Monatstabelle nennt Kapitel 9 die Fluidtemperatur am Sondenausgang bei den Spitzen des ersten und des letzten Betriebsjahres.
- **Diagramme** zeichnet derselbe Code wie in den Ergebnissen, in ihrer Größe auf der A4-Seite, mit den Legenden außerhalb. Die Fluidtemperaturen stehen in zwei Abbildungen: der ganze Zeitraum (nach Jahren, mit Spitzenlast-Markierungen) und das letzte Jahr (nach Monaten); für eine Anlage, die weniger Jahre in Betrieb ist als der gemeinsame Lauf, nennt der Bericht beide Zeiträume („Jahr a–b der Zeitleiste“). Der Bericht nennt die Tiefe der Karte der Untergrundtemperatur.
- **Vorschau**: das PDF genau so, wie es gespeichert wird, mit der Fußzeile (links Projekt, Dokument, Version und Status, rechts „Seite n von N“). − / + zoomt in Schritten von 10 % (50 bis 200 %); **Seitenbreite** ist der Standard; rechts „A4-Vorschau · n Seiten“. Nach einer Änderung steht „Vorschau wird aktualisiert …“ für wenige Sekunden; das Fenster bleibt bedienbar. Kann die Vorschau nicht erstellt werden, steht dort der Grund.
- **Tabellen** passen auf die Seite: Eine zu breite Tabelle wird kleiner gesetzt (8,5 oder 7,5 pt) und mit schmaleren Zellen; lange Tabellen werden auf der nächsten Seite fortgesetzt und wiederholen ihre Kopfzeile. Seiten werden nie quer gestellt.
- **Bericht generieren** schreibt PDF (die Datei der Vorschau), HTML oder DOCX; eine noch wartende Änderung wird vorher übernommen. Das DOCX hat denselben Inhalt wie das PDF; Word setzt die Seitenumbrüche selbst. Dateinamen: `<Projekt>_Bericht_<Datum>` / `<Projekt>_Kurzbericht_<Datum>` auf Deutsch, `<Projekt>_Report_<Datum>` / `<Projekt>_Short_report_<Datum>` auf Englisch.

# Bibliothek und Einstellungen

Die **Bibliothek** hält Materialien, Sondentypen und Lastvorlagen für alle Projekte bereit. Die **Einstellungen** gelten für Sie auf diesem Rechner, nicht für ein Projekt.

## Bibliothek

1. Öffnen Sie die Bibliothek über **Datei > Bibliothek…** oder mit dem Listensymbol in der Werkzeugleiste.
2. Wählen Sie die Kategorie: **Untergrundmaterialien**, **Verfüllmaterialien**, **Fluide**, **Sondentypen** oder **Lastvorlagen**.
3. **Hinzufügen** legt einen eigenen Eintrag an; **Bearbeiten** und **Löschen** wirken nur auf eigene Einträge. Mitgelieferte Einträge („Mit dem Programm geliefert“) können Sie nur ansehen.

![Bibliothek, Kategorie Untergrundmaterialien. (1) Kategorie; (2) Hinzufügen legt einen eigenen Eintrag an.](img/de/32_library_materials.png){width=75%}{#fig-libmat}

![Bibliothek, Kategorie Lastvorlagen: Wohngebäude, Bürogebäude und Schule mit ihren zwölf Monatsanteilen für Heizen und Kühlen.](img/de/45_library_templates.png){width=75%}{#fig-libtemplates}

Die Spalten haben kurze Überschriften mit Symbol und Einheit, zum Beispiel λ [W/(m·K)]; die Zeile über der Tabelle und die Tooltips der Überschriften nennen die vollen Namen.

Eigene Einträge werden nur auf diesem Rechner gespeichert; ein Projekt speichert die Werte, die es verwendet. Solange ein Fenster Untergrund, EWS oder Wärme-/Kältebedarf offen ist, ist die Bibliothek gesperrt. Eigene Lastvorlagen lassen sich auch im Vorlagenfenster speichern (**Als Lastvorlage speichern…**), eigene Materialien im Fenster Untergrund ändern und löschen.

Bei den Sondentypen zeigt die Spalte **Bezug des Rohrabstands**, wie der Rohrabstand gemessen ist; das Formular hat dieselbe Auswahl unter dem Rohrabstand (ein Einfach-U-Name bietet die beiden Bezüge „gegenüberliegend“). Die mitgelieferten Doppel-U-Typen sind als **Mittelpunktabstand benachbarter Rohre** markiert, die Einfach-U-Typen als **Mittelpunktabstand gegenüberliegender Rohre**. Eigene Sondentypen, die vor dieser Wahl gespeichert wurden, behalten diese Bedeutung; ein Doppel-U-Wert aus EED muss auf **Mittelpunktabstand gegenüberliegender Rohre** umgestellt werden (**Bearbeiten**).

## Einstellungen

Öffnen Sie die Einstellungen mit dem Zahnrad in der Werkzeugleiste (Strg+,).

![Einstellungen. (1) Sprache; (2) Textgröße.](img/de/33_settings.png){width=45%}{#fig-settings}

- **Sprache**: Deutsch oder Englisch. Ein Bericht beginnt in dieser Sprache; im Berichtsfenster wählt jedes Projekt seine eigene.
- **Textgröße**: 100 % (Standard), 115 % oder 130 %; gilt nach **Speichern** sofort.

Eine neue Textgröße gilt für alle offenen Fenster; eine Karte behält ihre Schriftgröße, bis sie neu gezeichnet wird. Das Programm rechnet in SI-Einheiten. Die Schaltflächen Bibliothek und Einstellungen sind ausgeblendet, solange ein Eingabefenster, eine Ergebnisseite, der Bericht oder die Szenarien angezeigt werden: Mit **Zurück** zur Projektübersicht sind sie wieder da.

# Häufige Meldungen und Tipps

| Meldung (Auszug) | Bedeutung | Was tun |
|---|---|---|
| „Die Berechnung kann noch nicht starten …“ | Eine Eingabe einer aktiven Anlage fehlt oder ist ungültig. | **Zusammenfassung öffnen**, Abschnitt **Öffnen**, korrigieren (10.2). |
| „… ist leer. Bitte geben Sie einen Wert ein (Vorlagenwert: …).“ / „Wert fehlt“ | Ein Pflichtfeld ist leer. | Wert eintragen; der Vorlagenwert ist nur ein Anhaltspunkt. |
| „Lastprofil fehlt“ | Die Anlage hat keine Last. | Vorlage, Datei oder Monatsenergien eingeben (7). |
| Spitzenlast rot, Zeile **Spitzenlasten** | Spitze unter dem Monatsmittel oder Spitze × Dauer über der Monatsenergie. | Spitze, Dauer oder Energie anpassen (7.3). |
| „Die Grundwassergeschwindigkeit ist hoch …“ | v über 1·10⁻⁵ m/s (ab 1·10⁻⁴ m/s mit dem Hinweis auf die Einheit); über 0,01 m/s wird nicht gerechnet. | Einheit prüfen: v in m/s, nicht k_f, nicht m/Tag (5.4). |
| „Grundwasser: v = … wirkt nur in den als Grundwasserleiter markierten Schichten, … die Berechnung verwendet v_eff = …“ | Die markierten Schichten decken nur einen Teil des Untergrunds bis zur Mittelungstiefe ab. | Zur Information: Markierungen in der Spalte Grundwasserleiter prüfen (5.4). |
| „Keine Schicht ist als Grundwasserleiter markiert. …“ | Grundwasser ist mit einer Geschwindigkeit angekreuzt, keine Schicht markiert. | Wasserführende Schichten markieren oder Grundwasser abwählen; bis dahin startet die Berechnung nicht (5.4). |
| „Laminare Strömung in den Sondenrohren …“ | Der Volumenstrom ist für turbulente Strömung zu klein. | Volumenstrom erhöhen oder bewusst so lassen (6.3). |
| „2 EWS überlappen sich …“ | Zwei Sonden liegen näher als der Bohrlochdurchmesser. | Eine Sonde verschieben oder löschen (4.4). |
| „Trotzdem berechnen?“ | Sonden liegen näher als d_min. | Sonden verschieben oder bewusst berechnen (14.2). |
| „Die Sondengeometrie ist nicht möglich …“ | Die Rohre überlappen sich oder ragen aus dem Bohrloch. | Rohrabstand oder Durchmesser korrigieren (6.2). |
| „… unter dem Gefrierpunkt des Fluids“ | Das Fluid könnte gefrieren. | T_min erhöhen oder ein anderes Fluid wählen. |
| „Optimierung beendet, nicht konvergiert“ | Die Höchstzahl an Iterationen ist erreicht. | Ergebnis prüfen, **Max. Iterationen** erhöhen (9.2). |
| **Genehmigungskriterien: nicht eingehalten** | Mindestens eine Grenze ist verletzt. | In den Kennwerten nachsehen; Länge, Anordnung oder Last anpassen. |

**Tipps:**

- Beginnen Sie mit einer Simulation der eingegebenen Anlage: Sie ist schnell und zeigt, ob die Eingaben plausibel sind.
- Rechnen Sie Varianten als Szenarien und vergleichen Sie sie mit **Szenarien vergleichen (A/B)**.
- Prüfen Sie vor einem Vergleich mit anderen Programmen, wo die Grenzwerte gelten.
- Speichern Sie nach jedem größeren Schritt; die Wiederherstellungskopie ersetzt das Speichern nicht.

# Anhang {-}

## A Begriffe {-}

| Begriff | Bedeutung |
|---|---|
| EWS | Erdwärmesonde: ein Bohrloch mit Rohren (Einfach-U oder Doppel-U), in denen das Wärmeträgerfluid zirkuliert. |
| EWS-Anlage | Sonden mit gemeinsamer Last, gleichem Typ und gleicher Länge; bis zu drei je Projekt. |
| Sondeneingang (Wärmepumpenausgang) | Das Fluid, das von der Wärmepumpe in die Sonden fließt; beim Heizen das kälteste. |
| Sondenausgang (Wärmepumpeneingang) | Das Fluid, das aus den Sonden zur Wärmepumpe zurückfließt. |
| Mittlere Fluidtemperatur | Mittel aus Sondeneingang und Sondenausgang. |
| Spitzenlast, Grundlast [kW] | Höchste Leistung eines Monats mit Dauer und Lage; Leistung in den übrigen Stunden des Monats. |
| Gebäudelast / Erdlast | Bedarf des Gebäudes / Wärme, die dem Erdreich entzogen (Entzug) oder eingespeist (Einspeisung) wird. |
| COP (JAZ), EER | Jahresarbeitszahl der Wärmepumpe; Leistungszahl der Kältemaschine. |
| Sondenabstand (d_min), Grenzabstand | Kleinster Abstand zweier Sonden; kleinster Abstand zur Grundstücksgrenze (leer: halber Sondenabstand). |
| Messpunkte | Punkte auf der Grundstücksgrenze, an denen die Bodentemperaturgrenze geprüft wird. |
| Pilotbohrung | Sonde, die bei einem Systemdesign an ihrem Ort bleibt. |
| Startanordnung, Bereiche | Erste Verteilung der Sonden für ein Systemdesign; jede Sonde bewegt sich in ihrem Bereich. |
| T0, qGEO, Gradient | Ungestörte Temperatur an der Oberfläche; geothermische Wärmestromdichte; Temperaturanstieg je 100 m. |
| Mittelungstiefe, Referenztiefe | Tiefe, bis zu der λ und cᵥ gemittelt werden; bei einer Optimierung die Referenztiefe (leer: Startlänge). |
| v, Darcy q, k_f, i | Wärmetransportgeschwindigkeit (mit ihr wird gerechnet); Filtergeschwindigkeit q = k_f · i; Durchlässigkeitsbeiwert; hydraulischer Gradient. |
| Azimut | Fließrichtung in Grad im Uhrzeigersinn von Norden, in die das Wasser fließt. |
| Längenkorrektur, Endkontrolle | Prüfung und Anpassung der optimierten Länge; abschließende Simulation der endgültigen Anordnung. |
| Genehmigungskriterien | Zusammenfassendes Urteil über alle geprüften Grenzwerte. |
| Szenario, Vorzugsvariante | Gespeicherter Stand mit Eingaben und Lauf; das Szenario, das der Bericht empfiehlt. |

## B Tastenkürzel {-}

| Taste | Wirkung |
|---|---|
| F1 | Benutzerhandbuch im Programm |
| Strg+N / Strg+O | Neues Projekt (Startseite) / Projekt öffnen |
| Strg+S | Projekt speichern; in einem Eingabefenster: Eingaben übernehmen und Datei schreiben |
| Strg+Umschalt+S | Speichern unter |
| Strg+, | Einstellungen |
| Enter / Esc | In Formularen: nächstes Feld / Zurück (mit Rückfrage bei Änderungen) |
| Strg+C / Strg+V, Entf | In Tabellen: Zeilen kopieren / Zellen einfügen, Zeilen löschen |
| Strg+Klick | Mehrere Szenarien für den Vergleich wählen |
| Doppelklick | Auf den Anlagennamen: umbenennen; auf eine Schicht: teilen; in ein Diagramm: Ansicht zurücksetzen |
| Enter auf einer Schaltfläche | Klickt die Schaltfläche, die den Fokus hat; in einer Tabelle wirkt Enter wie in der Tabelle; in kleinen Rückfragefenstern die Standardschaltfläche |

Ein langer Text eines Kontrollkästchens bricht um; ein Klick auf den Text setzt das Häkchen. Pop-up-Fenster (Tabellen, Bibliothek, Handbuch, Berichtsangaben, Hinweise) öffnen mittig über dem Programmfenster.

## C Grenzen des Modells {-}

- **Untergrund**: ein gleichmäßiges Medium mit λ und cᵥ, gemittelt bis zur Mittelungstiefe; die Temperatur mit der Tiefe folgt dem Wärmestrom je Schicht. Ein T-Log wird nur angezeigt.
- **Grundwasser**: eine Geschwindigkeit und eine Richtung für den ganzen Untergrund, skaliert auf die markierten Grundwasserleiter (v_eff = v · h_aq / L) und gleichmäßig über die Sondenlänge wirksam (bei starker Strömung in einem dünnen Grundwasserleiter bleibt der Nutzen überschätzt), ohne thermische Dispersion und mit einer Temperatur an der Bohrlochwand. Eine gemeinsame Berechnung verwendet das kleinste v_eff ihrer EWS-Anlagen. Ab 1·10⁻⁵ m/s werden Ergebnisse unsicherer; über 0,01 m/s wird nicht gerechnet.
- **Sonden**: Alle Sonden einer Anlage haben denselben Typ und dieselbe Länge. Überlappende Sonden werden nie berechnet.
- **Spitzenlasten**: Bei Monatswerten wie in EED als kurze Pulse auf den Monatsschritten; die gesenkte Grundlast kurz vor einer Spitze wird nicht eigens geprüft. Zeitschritte über 1 h glätten Spitzen in Stunden- und Tageswerten.
- **Freie Kühlung**: Der Anteil ist eine Abschätzung aus der Simulation und kann bis zu etwa 9 Prozentpunkte zu hoch sein.
- **Bodentemperaturgrenze**: geprüft an den Messpunkten auf der Grundstücksgrenze, bei einer Simulation in der Mitte der Sondenlänge (L/2), bei einer Optimierung in der Tiefe der gewählten Tiefenregel; das Modell **Gleichförmiger Wärmestrom** kennt nur die Mitte der Länge (L/2).
- **Noch nicht verfügbar**: Wärmepumpe, Sensitivitätsanalyse, die Optimierungsziele max. Deckungsgrad und Kosten.
