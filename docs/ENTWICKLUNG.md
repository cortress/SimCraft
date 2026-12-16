# SimCraft – Entwicklerhandbuch

Alles, was man braucht, um auf einem anderen Rechner weiterzuarbeiten: Einrichtung, Aufbau des Codes, Tests,
Build, Release, Konventionen und die bisher getroffenen Entscheidungen.

## 1. Auf einem neuen Rechner einrichten

```powershell
git clone https://github.com/cortress/SimCraft.git
cd SimCraft
powershell -ExecutionPolicy Bypass -File build\setup.ps1      # portables Python 3.12.8 + Pakete nach _tools\python
_tools\python\python.exe src\tests\validate.py                # muss "ALLE TESTS BESTANDEN" melden
_tools\python\python.exe src\simcraft_app.py                  # Programm aus dem Quellcode starten
```

- `_tools\` (Python, PortableGit, Downloads), `dist\`, `release\` und `cache\` stehen **nicht** im Git (zu groß,
  jederzeit neu erzeugbar). `setup.ps1` legt `_tools\python` an; Git kann ein normal installiertes sein.
- Paketversionen sind in `requirements.txt` fest gepinnt – so bleibt das Ergebnis reproduzierbar.
- Beim ersten Start kompiliert Numba die Rechenkerne (≈ 40 s), danach aus dem Cache.

## 2. Aufbau

```
src/simcraft_app.py          Einstieg: Startbild, Selbsttest (--selftest), Hauptfenster
src/simcraft/
  __init__.py                Version (__version__), Einheitensystem
  model.py                   Studie, Randbedingungen (BC), Werkstoffzuordnung – Datenklassen, JSON
  materials.py               Werkstoffbibliothek (Metalle, Kunststoffe, 3D-Druck transversal isotrop), PrintSettings
  printing.py                3D-Druck: Hülle (Wände, Deck-/Bodenlagen) und Füllung je Element/Integrationspunkt,
                             G-Code-Feld (Bahnen als Quader) und Ausrichtung im Drucker
  gcode.py                   G-Code einlesen (Prusa/Orca/Bambu/Cura): Bahnen, Typ, Volumen, Kopfdaten, Füllmuster
  cad_import.py              STEP/IGES/BREP, SolidCraft .sc über solidcraft-cli
  geometry.py                gmsh/OpenCASCADE: Import (auch STL), Flächen-IDs, Tet10-Netz, Oberflächen-Dreiecke je Fläche
  mesh_repair.py             Gussteile: schlechte Flächen schließen, Durchdringungen beseitigen, flache Elemente aufrichten
  gmsh_worker.py             Vorschau und Rechennetz der Oberfläche in einem Hilfsprozess (gmsh-Absturz reißt SimCraft
                             nicht mit), Vorschau notfalls Fläche für Fläche; Zuordnung der Flächen nach dem BREP-Umweg
  elements.py                Numba-Kernel: Tet10-Steifigkeit/Masse/Wärmeleitung, Tri6-Flächenlasten
  assembly.py                paralleles Assemblieren (Block-CSR), PARDISO-Anbindung
  connectors.py              Schrauben (Balken + RBE3) und Schweißnähte, Nachweise
  solver.py                  Statik, Modal (shift-invert), Thermik, Wärmespannung; Ergebnisfelder, Reaktionen
  interpret.py               Bewertung in Klartext (Versagen/knapp/sicher/überdimensioniert), Fazit
  report.py                  PDF-Bericht (Offscreen-pyvista → Bilder, QTextDocument → QPdfWriter)
  project.py                 .simcraft-Datei (ZIP: project.json + cad/), Dateizuordnung HKCU
  settings.py                settings.json neben der EXE, sonst %APPDATA%\SimCraft
  fluids.py                  Fluid-Bibliothek (Luft, Wasser, Glykol, Hydrauliköl; SI-Einheiten)
  cfd/su2.py                 Strömung: SU2 starten, Konfiguration, CSV/Netz-Marker lesen, Volumenstrom, Regelung
  cfd/domain.py              Strömungsgebiet: Windkanal (AERO), Hohlraum mit Deckeln / Bauteil als Fluid (FLUID)
  cfd/mesh.py                Strömungsnetz: Tetraeder + eigene Prismenschichten (y⁺-Rechner), Stufen, .su2
  cfd/run.py                 Strömung rechnen: SU2-Konfiguration aus der Studie, Lauf mit Fortschritt/Stopp, Kennwerte
  cfd/openfoam.py            Zweiter Löser OpenFOAM (Zusatzpaket): Netz → OpenFOAM, simpleFoam zweistufig, Ergebnis in SU2-Form
  addons.py                  Zusatzpakete: Download aus GitHub-Release, Prüfsumme, Installieren/Entfernen (addons\<id>)
  cfd/fields.py              Strömungsfelder für die Anzeige: Wandschubspannung/y⁺, Schnitt, Stromlinien
  gui/convergence.py         Live-Verlauf (Residuum, c_W) im Reiter „Verlauf“
  selftest.py                Kragbalken statisch/modal/thermisch gegen Handrechnung
  gui/main_window.py         Hauptfenster: Titelzeile, Menüband, Panels, Zeitleiste, Worker-Threads
  gui/viewer.py              3D-Ansicht (pyvistaqt): Flächenauswahl, Ergebnisse, Animation, Ansichtswürfel, Projektion
  gui/style.py               Glow-Design als Qt-Stylesheet (alle Farben/Radien als Tokens, Themen dark/light)
  gui/icons.py               Outline-Icons als SVG-Strings
src/tests/validate.py        Validierung gegen Handrechnungen (Pflicht vor jedem Build)
src/tests/gui_smoke.py       Oberflächentest (lädt CAD, rechnet, prüft Anzeige, PDF, Projektdatei)
src/tests/cfd_validate.py    Strömung gegen exakte Lösungen/Benchmarks (Rohr, Zylinder, Kugel), < 2 %
src/tests/cfd_bench.py       Rechenzeit-Messung SU2 (Threads, Vorkonditionierer, Mehrgitter, Konvergenz)
src/tests/cfd_domain_test.py Strömungsgebiet (Volumen, Stirnflächen, Randgruppen)
src/tests/cfd_mesh_test.py   Strömungsnetz (y⁺-Rechner, Volumen, Zellen positiv, Schichten, Marker, SU2 liest)
src/tests/cfd_run_test.py    Strömung rechnen über run.py (Kugel, Rohr < 2 %; Rohrbogen, Körper turbulent plausibel)
src/tests/cfd_fields_test.py Ergebnisfelder (τ_w Rohr < 2 %, c_p Kugel, Schnitt, Stromlinien; braucht cfd_run_test)
src/tests/stl_test.py        STL-Import: STL gegen STEP/Handrechnung < 2 %, feine STL, Splitter-Zylinder, Fehlerfälle
build/vtk_modules.txt        VTK-Module der portablen Version; build/vtk_check.py sperrt alle anderen beim Testlauf
src/tests/gui_flow_smoke.py  Oberflächentest Strömung (Studien, Randbedingungen, Gebiet, Netz, Speichern)
build/make_flow_samples.py   samples/rohrbogen.step, samples/koerper.step
build/setup.ps1              Entwicklungsumgebung einrichten
build/build.ps1              validate → PyInstaller → dist\SimCraft → EXE-Selbsttest
build/release.ps1            ZIP packen, Tag pushen, GitHub-Release mit ZIP anlegen
build/simcraft.spec          PyInstaller-Konfiguration
build/make_icon.py, make_samples.py   Icon und Beispielteile erzeugen
samples/                     platte_bohrungen.step, winkel_verschraubt.step
docs/                        dieses Handbuch, Roadmap Strömung (+ docs/cfd/ Phasenberichte), Release-Notizen
_tools/su2/                  SU2_CFD.exe 8.6.0 (OpenMP), von setup.ps1 geladen, nicht im Git
```

**Einheiten intern:** mm, N, s, t (Tonne), MPa, mJ, mW, K. Eingabe/Anzeige in üblichen Einheiten (kg/m³, W/(m·K) …),
Umrechnung in `materials.py`.

**Datenfluss:** CAD → `geometry` (Netz + Flächen-IDs) → Studie (`model`) → `solver` (assembliert mit `elements` +
`assembly`, löst mit PARDISO) → Ergebnis (`fields`, `summary`, `reactions`, `connectors`) → `interpret.assess` →
Anzeige (`viewer`) / PDF (`report`) / Export (VTU, CSV).

**Rechnen in Threads:** Vernetzen und Lösen laufen in `QThread`-Workern (`main_window`), die Oberfläche bleibt bedienbar.
Ein Hintergrund-Thread wärmt beim Start die Numba-Kernel auf (`w._warm`).

## 3. Tests

```powershell
cd src
..\_tools\python\python.exe tests\validate.py                                    # Handrechnungen, Toleranz ≤ 2 %
..\_tools\python\python.exe tests\gui_smoke.py ..\samples\platte_bohrungen.step  # Oberfläche komplett
..\_tools\python\python.exe tests\gcode_test.py                                   # 3D-Druck-G-Code
..\_tools\python\python.exe tests\gmsh_worker_test.py                             # gmsh-Hilfsprozess, erzwungene Abstürze
```

- **Genauigkeitsziel: ≤ 2 % Abweichung für alle Validierungen** (Vorgabe des Nutzers, gilt auch für künftige
  Analysearten wie Strömung). Aktuell größte Abweichung 1,02 % (Kragbalken-Durchbiegung, Einspannung verhindert Querdehnung).
- Strömung: `..\_tools\python\python.exe tests\cfd_validate.py` (alle Fälle, ca. 10 min) oder einzeln mit Netzparametern,
  z. B. `rohr=0.35` oder `zylinder=0.0005,0.005`. Ergebnisse und Erkenntnisse: [cfd/PHASE0.md](cfd/PHASE0.md).
- Strömungsgebiet, Netz und Oberfläche: `tests\cfd_domain_test.py`, `tests\cfd_mesh_test.py [grob|mittel|fein] [--su2]`,
  `tests\gui_flow_smoke.py [Bildordner]`. Ganze Kette STEP → Netz → SU2: `cfd_validate.py rohr_netz=coarse kugel_netz=medium`
  (Stufen coarse/medium/fine; Ergebnisse in [cfd/PHASE3.md](cfd/PHASE3.md)).
- `gui_smoke.py` **mit `platte_bohrungen.step`** ausführen: `winkel_verschraubt.step` besteht aus getrennten Körpern
  (Spalt), ohne Schrauben ist er statisch unbestimmt und die Rechnung bricht ab – das ist richtig so.
- Für Oberflächenänderungen zusätzlich Bildschirmfotos prüfen (Fenster per Skript laden, `w.grab().save(...)`).

## 4. Build und Release

```powershell
powershell -ExecutionPolicy Bypass -File build\build.ps1          # → dist\SimCraft\SimCraft.exe, Selbsttest
Copy-Item samples dist\SimCraft\ -Recurse -Force
# Version in src\simcraft\__init__.py erhöht, CHANGELOG.md ergänzt, docs\release-notes\vX.Y.Z.md geschrieben, committet, gepusht:
powershell -ExecutionPolicy Bypass -File build\release.ps1 -Notes docs\release-notes\vX.Y.Z.md
```

- Die ZIP ist ≈ 420 MB (VTK, Qt, MKL). GitHub erlaubt bis 2 GB je Release-Datei.
- Zusatzpakete (OpenFOAM) gehören **nicht** in die ZIP: `build\make_addon_openfoam.py <OpenFOAM-v2606-windows-mingw.exe>`
  baut `dist\addons\SimCraft-Addon-OpenFOAM-<ver>-win64.zip` (braucht einmalig `pip install py7zr`),
  `build\release_addon.ps1 -Id openfoam` lädt es als eigenes Vorab-Release hoch. Neue Paketversion: `version`/`tag`/
  `asset` in `addons.CATALOG` erhöhen – Nutzer sehen dann „Aktualisieren“.
- `release.ps1` holt das Token aus dem Git Credential Manager (`git credential fill`). Einmal `git push`
  mit Anmeldung im Browser genügt. Mit PortableGit `GCM_INTERACTIVE=auto` setzen.

## 5. Konventionen und Stolpersteine

- **Python-Dateien nie mit PowerShell `Get-Content`/`Set-Content` bearbeiten** – Windows PowerShell 5.1 zerstört dabei
  UTF-8 (Umlaute, σ, τ). Editor oder Python mit `encoding="utf-8"` verwenden.
- Nach dem Umbenennen von Modulen den **Numba-Cache löschen** (`*.nbi`, `*.nbc` unter `src`), sonst
  `ModuleNotFoundError` aus dem alten Cache.
- Kommentare/Texte deutsch, Code-Bezeichner englisch. Oberflächentexte mit echten Umlauten.
- Qt-Beschriftungen mit `&` brauchen `&&` („Lasten && Lager“).
- VTK-Fenster können keine runden Ecken haben → Viewport-Rahmen eckig lassen.
- Design: „Glow“ (dunkle Flächen, ein grüner Akzent `#59B233`, weiße Primärknöpfe, konzentrische Radien,
  Outline-Icons Stroke 1.8). Alle Werte als Tokens in `gui/style.py`. Aufbau der Oberfläche wie SolidCraft.
- Helles Thema: `style.THEMES["light"]`, `style.set_theme()` setzt die Modulwerte um. Andere Module lesen Farben
  deshalb immer als `style.X` zur Laufzeit (nie `from .style import X`), Vordergrund mit Deckkraft über
  `style.fg(alpha)`. Icons mit `icons.set_icon()` setzen, damit `refresh_icons()` sie beim Umschalten neu zeichnet.
  Einstellung `theme` in settings.json.
- Commit-Nachrichten deutsch: erste Zeile „SimCraft x.y.z: Stichworte“, darunter Aufzählung.

## 6. Entscheidungen (Verlauf)

| Datum | Entscheidung | Grund |
|---|---|---|
| 2026-12-09 | Portabler Python-Stack, keine Installation | Programm muss vom Ordner/USB-Stick laufen |
| 2026-12-09 | Analysen: linear-statisch, modal, stationär thermisch (+ Wärmespannung) | Umfang v0.x |
| 2026-12-09 | Tet10 (quadratisch), gmsh HXT, Numba, PARDISO | Genauigkeit bei gekrümmten Flächen, alle Kerne |
| 2026-12-09 | SolidWorks nur über STEP-Export | `.SLDPRT` ist ein geschlossenes Format |
| 2026-12-09 | SolidCraft `.sc` automatisch über `solidcraft-cli` | eigenes CAD des Nutzers |
| 2026-12-09 | 3D-Druck transversal isotrop mit Layerhaftungs-Kriterium | FDM-Teile versagen zwischen den Layern |
| 2026-12-09 | Kein Kontakt: sich berührende Körper werden verklebt | linearer Löser, Kontakt wäre nichtlinear |
| 2026-12-09 | Umbenennung in **SimCraft**, Oberfläche wie SolidCraft, Glow-Farben bleiben | Wunsch des Nutzers (v0.3.0) |
| 2026-12-09 | Projektdatei `.simcraft` mit eingebettetem CAD | eine Datei zum Weitergeben |
| 2026-12-09 | Animation nur 0 → volle Last | realistischer als ± |
| 2026-12-09 | Alle Validierungen ≤ 2 % | Vorgabe des Nutzers |
| 2026-12-09 | Strömung: SU2 einbinden statt eigenem Löser | siehe [ROADMAP-CFD.md](ROADMAP-CFD.md) |
| 2026-12-09 | Phase 0 → GO: SU2 8.6.0 **OpenMP**-Build (kein MPI), gmsh schreibt `.su2` direkt | portabel, alle Kerne, < 2 % in allen Fällen ([PHASE0](cfd/PHASE0.md)) |
| 2026-12-09 | Strömungs-Auswertung (Durchfluss, Δp) selbst aus Restart-CSV statt SU2-`Avg_Massflow` | SU2-Wert im Rohr unplausibel |
| 2026-12-09 | Volumenstrom-Einlass wird von SimCraft geregelt (Einlassgeschwindigkeit skalieren) | SU2 inkompressibel hat keinen Massenstrom-Einlass; Randknoten haften |
| 2026-12-09 | Hohlraum-Öffnungen: Nutzer klickt die ebene Stirnfläche, Deckel = größte innere Kontur | im CAD gibt es an einer Öffnung keine Fläche zum Anklicken |
| 2026-12-09 | Strömungsgebiet in eigenem gmsh-Modell, Flächen nach BREP-Wiedereinlesen geometrisch zugeordnet | Bauteilmodell bleibt unberührt; Tags nach Booleschen Operationen nicht stabil |
| 2026-12-09 | Strömungsrichtung zunächst nur entlang ±X/±Y/±Z | einfacher Kanal; Anstellwinkel später |
| 2026-12-09 | Prismenschichten selbst erzeugen (Normalen, Strahltest, Glättung), gmsh HXT füllt den Kern | `extrudeBoundaryLayer` scheitert an Nähten; kein snappyHexMesh nötig ([PHASE3](cfd/PHASE3.md)) |
| 2026-12-09 | Schichten laufen in Spalten/Berührstellen aus (Pyramiden/Tetraeder) statt Abbruch | echte Teile haben ständig Spalte; Rest behält die Schichten |
| 2026-12-09 | Netz-Nachweis < 2 % ab Stufe „mittel“; „grob“ ist zum Ausprobieren | Kugel grob 2,37 %, mittel 1,44 % |
| 2026-12-09 | Aero-Abbruch nach Cauchy-Kriterium auf c_W (10⁻⁴), Durchströmung relativer Residuenabfall | −24 % Zeit bei +0,02 % c_W ([PHASE4](cfd/PHASE4.md)) |
| 2026-12-09 | SST: Venkatakrishnan-Limiter (Koeffizient 20), adaptive CFL; laminar unverändert ohne Limiter | MUSCL ohne Limiter divergiert an y⁺≈1-Zellen; 0,05 macht 1. Ordnung |
| 2026-12-10 | STL: Oberfläche beim Vernetzen von gmsh neu aufbauen (classifySurfaces mit Reparametrisierung + createGeometry), Flächenstücke per Schwerpunkt den Knickwinkel-Flächen zuordnen | eigene Kantenverfeinerung hängt bei Splitter-Fächern, VTK-Ausdünnen erzeugt Splitter → HXT-Absturz/Delaunay hängt; Reparametrisierung schaffte alle Testfälle in < 1 s (fein: 20 s). Wichtig: STL-Netz vor createGeometry nicht löschen |
| 2026-12-10 | SST zweistufig: 400 It. Barth-Jespersen, dann Venkatakrishnan 20 (Restart) | Venkatakrishnan allein läuft beim Rohrbogen in ein falsches Feld (Auslass 5× Einlass bei gutem Residuum), Barth-Jespersen allein zu zäh (Körper c_W 0,55 statt 0,29). Rohrbogen jetzt 600 It., Massenbilanz 0,5 % ([cfd/PHASE4B.md](cfd/PHASE4B.md)) |
| 2026-12-10 | Austritt ins Freie: Umgebungsquader, Stopfen 3 × Einlassradius stromauf, Rand als SU2-Fernfeld mit 1 % der Einlassgeschwindigkeit | gewölbte Austritte (Sprinkler-Schlitz) lassen sich nicht deckeln; Druckauslass am Umgebungsrand divergierte (Rückströmung). Fernfeld divergiert nicht, konvergiert beim Sprinkler aber auch nicht (Massenbilanz offen) – Stand: Versuch ([cfd/DUESEN.md](cfd/DUESEN.md)) |
| 2026-12-14 | 3D-Fenster: MSAA (8 Samples) statt SSAA; Legende selbst positionieren | SSAA macht VTK-Schrift unscharf; pyvista `map_loc_to_pos` nutzt bei „right“ die Höhe als Breite (Legende abgeschnitten) |
| 2026-12-14 | Helles Design als zweites Thema mit Umschalter, Farben nur über Tokens | Wunsch des Nutzers; Tokens waren schon zentral, Rest (3D-Fenster, Icons, Diagramm) nachgezogen |
| 2026-12-10 | Netz je Fläche nach Spalt (Klassen h/2^k), ruhige Flächen per Darcy-Abschätzung (k = d²) ausnehmen | einheitlich fein: 16,5 Mio. Zellen; Gewinde/Rändel sind eng, aber kaum durchströmt; reine Potentialströmung lief durch Passungsspalte |
| 2026-12-14 | Sprachen: Quelltexte deutsch, Übersetzung an der Qt-Grenze (Setter/Konstruktoren gepatcht) aus JSON, Vorlagen für f-Strings, Zerlegen zusammengesetzter Texte | ~1100 Texte, viele in Tabellen/Datenstrukturen statt an Aufrufstellen – explizites `tr()` überall wäre ein riskanter Großumbau; Deutsch bleibt unverändert (keine Hooks). Auswahllisten liefern dem Code weiter den deutschen Text |
| 2026-12-14 | Lizenz GPL-3.0-or-later | die EXE enthält gmsh (GPL-2.0+), PySide6 (LGPL-3), SU2 (LGPL-2.1) – GPL-3 ist mit allen verträglich |
| 2026-12-14 | Updater: GitHub-API ohne Token, Download + Entpacken im Programmordner, Austausch per PowerShell-Skript nach dem Beenden | Repo ist öffentlich; Entpacken vorab, damit der Austausch nur Umbenennen ist (gleiches Laufwerk, Sekunden); laufende EXE kann sich nicht selbst ersetzen; Skript löst sich aus dem Job (CREATE_BREAKAWAY_FROM_JOB), sonst endet es mit SimCraft |
| 2026-12-14 | Große Verformung: Total Lagrange + St. Venant–Kirchhoff, Newton mit Laststufen, PARDISO indefinit | große Drehungen bei kleinen Dehnungen (Kunststoff/Metall versagen bei wenigen %); D-Matrizen inkl. 3D-Druck bleiben gültig; indefinit, weil die Tangente nahe Stabilitätsgrenzen nicht positiv definit ist |
| 2026-12-14 | Versagenszustand bei großer Verformung per Sekante auf g = 1/SF | Spannung wächst nicht proportional zur Last; lineare Umrechnung lag bei 0,93 statt 1 |
| 2026-12-14 | 1:1-Ansicht bei SF < 1 auf die Versagenslast begrenzt (Verformung und Werte × SF_min) | lineare Kinematik verzerrt große Verschiebungen; über die Versagenslast hinaus ist jede Form fiktiv |
| 2026-12-14 | 3D-Druck: Wärmedehnungslast und Wärmeleitung der Mischelemente je Integrationspunkt | gleiche Werkstoffverteilung wie die Steifigkeit, sonst Scheinspannungen; Hülle/Füllung quer zu den Layern in Reihe |
| 2026-12-14 | Füllung leitet Wärme: (1−r)·k_Luft + r·(2+r)/3·k | Lemlich-Faktor 2/3 für Wandstrukturen; Luft 0,026 W/(m K) ist bei Kunststoff nicht vernachlässigbar. Näherung, nicht gemessen |
| 2026-12-14 | G-Code: Druckrichtung automatisch (24 Lagen), exakter Punkt-Dreieck-Abstand, ein KD-Baum über Dreiecksschwerpunkte | Nutzerteil war mit X nach oben gedruckt; Stichproben-Abstand bei großen Teilen zu grob |
| 2026-12-14 | G-Code: alle Elemente mit massiven Bahnen an 64 Punkten prüfen | echte Bahnen lassen Lücken (~10 %); 11-Punkte-Vorsieben hielt sie für voll |
| 2026-12-14 | G-Code: Hülle = Punkt liegt in einer massiven Bahn (Quader), kein Dichteraster | 0,2-mm-Raster verschmierte die Bahnen über die Bauteiloberfläche, 7 % Hülle fehlten; exakt jetzt 1,3 % |
| 2026-12-15 | OpenFOAM als Zusatzpaket für Austritt ins Freie, SU2 bleibt Hauptlöser und eingebaut | SU2 ist auf SimCraft-Netzen genauer (Rohr 0,99 % vs. 1,85 %, Kugel 1,44 % vs. 2,77 %) und nutzt alle Kerne; OpenFOAM konvergiert am Sprinkler (Druckrand mit Rückströmung), ist aber 209 MB und einkernig – nicht jeder braucht es |
| 2026-12-15 | Zusatzpakete als eigene Vorab-Releases im selben Repo, Download nach `addons\<id>` | kein zweiter Server; Vorabversion stört `/releases/latest` des Updaters nicht; Ordner überlebt Updates |
| 2026-12-15 | OpenFOAM auf polyDualMesh, Ergebnis als SU2-`restart.csv` je Knoten | Tetraeder zellzentriert +18 % Wandreibung; Polyeder je Knoten passen zur Knotenauswertung; Zuordnung Zelle→Knoten über Mittelpunkte (Ränder umsortiert) |
| 2026-12-15 | OpenFOAM zweistufig: Upwind ohne Konvergenzkriterium, dann linearUpwind; laminar ohne Begrenzer + SIMPLEC | Sprinkler divergiert mit 2. Ordnung von Anfang an; Upwind „konvergiert“ zu früh (Rohr 9,8 %); Begrenzer 5 % |
| 2026-12-15 | gmsh-Vorschau und Rechennetz der Oberfläche im Hilfsprozess (Issue 1), Austausch über Dateien | Zugriffsverletzung in gmsh riss SimCraft mit; abgefangen im selben Prozess bleibt gmsh beschädigt. Import und Verschmelzen bleiben im Hauptprozess (dort kein Absturz beobachtet, sonst doppelte Ladezeit) |
| 2026-12-15 | Flächen/Körper nach BREP-Umweg über Inhalt + Schwerpunkt zuordnen | gmsh nummeriert nach `gmsh.write`/`importShapes` nicht stabil (2746 Flächen: 1204 anders) |
| 2026-12-15 | Flächennetz mit einem Thread (`Mesh.MaxNumThreads2D = 1`), Vorschau mit Mindestgröße | parallel 2D scheitert/abstürzt an großen Baugruppen, mit 1 Thread fehlerfrei in 16 s; BSpline-Flächen ohne Mindestgröße über 1 Mio. Dreiecke |
| 2026-12-14 | G-Code-Lage per Suche (8 Lagen × Box-Mitte), Wahl nach Mittelwert, Anzeige Median | Median sieht kleine Merkmale (Schrift) nicht; Mittelwert auf 3 mm begrenzt gegen Ausreißer |
| 2026-12-14 | 3D-Druck: Hülle/Füllung geometrisch je Element, an der Grenze Werkstoff je Integrationspunkt (64) | Voigt-Mischung je Element war 2–4 % zu weich (Hüllstränge durch weiche Mischelemente unterbrochen); Glätten half Zug, schadete Biegung |
| 2026-12-14 | Füllung homogenisiert mit Richtwerten je Muster, f = c·ρⁿ·(1−ρ⁴)+ρ⁴ | kein Bahnmodell nötig, 100 % = massiv; Unsicherheit der Füllwerte ±20 %, Hülle meist maßgebend |
| 2026-12-10 | gmsh `AbortOnError=1` um `generate(3)` | nach einer HXT-Ausnahme vernetzt gmsh im Prozess sonst nichts mehr |
| 2026-12-10 | Durchströmung: 5 % Turbulenzgrad am Einlass, Aero 1 % | mit 1 % klingt die Turbulenz im geraden Rohr ab ~20 D ab (Δp/L 80 % von Blasius) |
| 2026-12-10 | Strömungsergebnisse im Projekt (Gebiet, Netz, Ergebnis unter `flow/<Studie>/`) | SU2 rechnet Minuten; Projekt wird größer (grobes Netz einige MB) |
| 2026-12-10 | Portable Version: kein `import vtk`, VTK-Modulliste in `build/vtk_modules.txt`; MKL nur AVX2 + def | 1,25 GB → 815 MB; Voraussetzung AVX2-CPU. Ohne mkl_def stürzt PARDISO ab, VML wird nicht gebraucht |
| 2026-12-09 | Wandschubspannung/y⁺ selbst aus den Prismenschichten (2. Ordnung) statt SU2-Oberflächenausgabe | kein zweiter Ausgabedateityp; exakt im Parabelprofil, τ_w Rohr 1,32 % |
| 2026-12-09 | Aero-Ergebnis im Ausschnitt um das Bauteil (1 L / 2,5 L / 0,75 L), Start senkrecht auf den Schnitt | ganzer Kanal macht das Bauteil zum Punkt; Iso-Blick verdeckt es |
| 2026-12-09 | Auslässe um 5 D_h verlängern, Druck an der Bauteil-Öffnung messen | Rückströmung am Druckauslass hinter Bögen machte SU2 instabil |
| 2026-12-09 | Fluid-Ergebnis mit > 5 % Massenbilanzfehler als „unbrauchbar“ kennzeichnen | nicht auskonvergierte Felder lieferten z. B. −23 bar |
| 2026-12-09 | Fester Boden mit Prismenschichten statt Wandfunktion | ohne Schichten verstopft die SST-Bodengrenzschicht den Kanal; Wandfunktionen stürzen ab |
| 2026-12-16 | Durchdringungen im Flächennetz selbst reparieren, Volumennetz aus eigenem diskretem Hüllenmodell | andere Netzgrößen, Algorithmen, OCC-Reparatur halfen bei Gussteilen nicht; gmsh vernetzt im CAD-Modell leere Flächen beim 3D-Schritt neu und reißt die Hülle auf |

## 7. Offene Punkte

Öffentliche, englische Fehlerliste mit IDs: [KNOWN_ISSUES.md](KNOWN_ISSUES.md); Aufgaben: [TODO.md](../TODO.md).


- Ansichtswürfel nur per Skript und Bildschirmfoto getestet, nicht mit echter Maus.
- Dateizuordnung `.simcraft` funktioniert nur aus der EXE (nicht aus dem Quellcode-Start).
- Bewertungsschwellen sind Faustwerte für statische Last; Ermüdung und Knicken werden nicht geprüft.
- Große Verformung: kein Fließen/Bruch (Werkstoff bleibt elastisch), keine Folgelasten (Druck dreht nicht mit),
  kein Bogenlängenverfahren (über ein Durchschlagen hinaus bricht die Rechnung ab), kein Kontakt. Rechenzeit etwa
  5–20 × linear (Bracket 30 k Elemente: 55 s statt 5 s).
- GitHub-Repo heißt noch `FEMSim` (auf github.com umbenennen; Git leitet alte URLs weiter).
- Strömung: Phase 0–5 und 4b abgeschlossen. Nächster Schritt **Phase 6 (Bewertung, Netzstudie)** –
  [ROADMAP-CFD.md](ROADMAP-CFD.md).
- Turbulent geprüft: gerades Rohr gegen Blasius (Messkorrelation, Toleranz 8 %) und Rohrbogen auf Massenbilanz.
  Referenzfälle mit genauer Lösung (ebene Platte, NACA 0012) fehlen. Hinter stumpfen Körpern pendelt die stationäre
  Rechnung; die Kräfte werden gemittelt.
- Netz: Körper liegen genau auf dem Boden (Spitzwinkel, Schichten laufen dort aus) – evtl. kleiner Abstand in Phase 2.
- `Avg_Massflow` von SU2 im Rohr unplausibel – Ursache nicht geklärt (SimCraft integriert den Durchfluss selbst).
- 3D-Druck und Temperatur: Werkstoffwerte gelten bei Raumtemperatur, temperaturabhängiger E-Modul fehlt (nur Warnung
  über der Gebrauchstemperatur). Wärmeleitung und Wärmedehnung isotrop (quer zu den Layern in Wirklichkeit etwas
  anders); Spannungsrückrechnung in Mischelementen mit dem Elementmittel.
- Große Baugruppen (Issue 1): Import und Verschmelzen (`occ.fragment`) laufen noch im Hauptprozess, einkernig und
  ohne Abbruch (37 Körper 140 s, 342 Körper ~120 s, 73 Körper über 15 min). Strömungsgebiet (`cfd/domain.py`)
  vernetzt ebenfalls noch im Hauptprozess. Bericht [issues/ISSUE-1.md](issues/ISSUE-1.md).
- STL des Nutzers (Bambu-Teil) lässt sich mit 2,5 mm nicht vernetzen, mit 2,0 mm schon (gmsh „unable to find“).
- Mehrgitter (`MGLEVEL`) nicht gemessen; Cauchy, CFL und Threads gemessen ([cfd/PHASE4.md](cfd/PHASE4.md)).
- **Sprinkler mit SU2 nicht verlässlich** (Residuum steht, Massenbilanz offen); mit dem Zusatzpaket OpenFOAM
  konvergiert er (Massenbilanz 0,00 %) – [cfd/OPENFOAM.md](cfd/OPENFOAM.md). Offen: OpenFOAM nur einkernig (MS-MPI
  bräuchte Adminrechte), auf grobem SimCraft-Netz 3,8 % (mittel 1,85 %), Polyedernetz scheitert an zusammengedrückten
  Wandschichten (dann ursprüngliches Netz), Quellcode-Archiv von OpenFOAM nur verlinkt, nicht selbst gehostet.
- Düsen: Schichten in den engsten Spalten (Klasse ≥ 2) fallen bei Schnitt an kleinen Rundungen weg (Tetraeder dort). Ursache: Schichtoberflächen schneiden sich, gmsh meldet den Punkt nur auf stdout.
- Durchfluss aus Knotenwerten auf groben Randnetzen ~1 % ungenau (Massenbilanz-Prüfung mit 2 %).
- 3D-Druck: Füllwerte je Muster sind Literatur-Richtwerte, nicht gemessen. Spannungen und Layer-SF in
  Grenzelementen aus anteilig gemischten Werten (Steifigkeit je Integrationspunkt). Schichthöhe wirkt nur über die
  Dicke der Deck-/Bodenlagen, nicht auf die Festigkeit.
- G-Code: Bahnrichtung (Anisotropie der Wände/Lagen) wird nicht genutzt, nur wo Material liegt. Überextrusion über
  100 % zählt nicht. Mehrere Teile auf einer Platte: Lage über die Box aller Bahnen – dann passt sie nicht (Warnung
  ab 0,6 mm). Skalierung im Slicer wird nicht erkannt. Nur mit Cura-Dateien des Nutzers und synthetischem G-Code
  geprüft (Cura- und Bambu-Dateien des Nutzers, Prusa/Orca nur synthetisch). Rotationssymmetrische Teile: alle
  Drehungen gleich gut, dann zählt nur die Druckrichtung. Rechenzeit steigt, weil fast alle Hüllelemente
  Integration je Punkt brauchen (Bambu-Teil 105 k Elemente: 76 s statt ~45 s).

## 8. Übergabe / Weitermachen (Stand 2026-12-10, Phase 4b und Rest von Phase 5 fertig)

Letzter Stand: Phase 0–5 und 4b der Strömung fertig, alle Tests grün (`validate.py`, `gui_smoke.py`,
`cfd_domain_test.py`, `cfd_mesh_test.py grob --su2`, `cfd_run_test.py`, `cfd_fields_test.py`, `gui_flow_smoke.py`,
`stl_test.py`).
Auf dem anderen Rechner:

```powershell
git pull
powershell -ExecutionPolicy Bypass -File build\setup.ps1     # holt bei Bedarf Python und SU2 nach _tools
cd src
..\_tools\python\python.exe tests\gui_flow_smoke.py          # Strömungsoberfläche prüfen
..\_tools\python\python.exe simcraft_app.py                  # z. B. samples\rohrbogen.step öffnen, Studie „Strömung“
```

Nächste Arbeit, in dieser Reihenfolge:
1. **Phase 6 – Bewertung:** Netzstudie (3 Stufen, Richardson), Gültigkeit (Re, y⁺, Konvergenz), Ablösung, Kräfte
   je Bauteilfläche. Ergebnisfelder in `cfd/fields.py` (y⁺ in `FlowResult.y_plus`, ζ in `FlowResult.zeta`).
2. Turbulente Referenzfälle mit genauer Lösung (ebene Platte, NACA 0012 aus NASA TMR).

Wichtige Einstiegspunkte:
- `simcraft/cfd/domain.py` (`build`, `FlowDomain.groups`)
- `simcraft/cfd/mesh.py` (`build`, `FlowMesh`, `layer_spec`, `mesh_sizes`)
- `simcraft/cfd/advice.py` (`recommend`, `apply`: Empfehlungen; Bericht [cfd/DUESEN.md](cfd/DUESEN.md))
- `simcraft/cfd/run.py` (`make_config`, `solve`, `evaluate`, `FlowResult`, `assess`)
- `simcraft/cfd/su2.py` (`inc_base`, `run` mit `on_history`/`stop`, `regulate_inflow`, `flow_rate`)
- `gui/main_window.py` (`build_domain`, `build_flow_mesh`, `run_flow`, `stop_flow`, `_show_flow_result`)
