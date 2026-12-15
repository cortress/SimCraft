# OpenFOAM als zweiter Strömungslöser – Machbarkeit, Genauigkeit, Einbindung (Dezember 2026)

Frage des Nutzers: Ist der OpenFOAM-Kern für die Strömungsrechnung besser als SU2? Und lässt er sich erst bei
Bedarf laden („Zusatzpaket“), weil nicht jeder Strömung rechnet?

**Ergebnis:** SU2 bleibt der Hauptlöser (alle Kerne, auf SimCraft-Netzen genauer, 30 MB). OpenFOAM kommt als
**Zusatzpaket** dazu und rechnet die Fälle, an denen SU2 scheitert: **Düsen und Sprinkler mit Austritt ins Freie**.
Paket 50 MB Download / 209 MB installiert, von GitHub, mit SHA-256-Prüfung.

## Paket

- Quelle: offizielles Windows-Paket `OpenFOAM-v2606-windows-mingw.exe` (openfoam.com, ESI-OpenCFD, GPL v3,
  MinGW-Cross-Build, 203 MB). NSIS-Installer mit `msys64.7z` (651 MB, 414 Dateien in
  `platforms/win64MingwDPInt32Opt/bin`), Start-Skripten und MS-MPI-Setup.
- Läuft **portabel** ohne Installation: `WM_PROJECT_DIR`, `PATH` (bin) und `HOME` setzen, Programme mit vollem
  Pfad starten (CreateProcess sucht nicht im übergebenen PATH).
- `libPstream.dll` ist die MS-MPI-Fassung und startet ohne installiertes MS-MPI nicht (0xC0000135). Die
  mitgelieferte `libPstream.dll-dummy` (ohne MPI) ersetzt sie → **ein Prozess**. MS-MPI bräuchte
  Administratorrechte; die portable Variante ließ sich nicht entpacken. Mehrkern-OpenFOAM bleibt offen.
- `build/make_addon_openfoam.py` liest den Installer ohne ihn auszuführen und übernimmt nur die gebrauchten
  Programme (simpleFoam, gmshToFoam, polyDualMesh, checkMesh, foamToVTK, postProcess, foamDictionary), deren
  DLL-Abhängigkeiten (PE-Importtabellen) und die zur Laufzeit geladenen Bibliotheken: **65 Dateien, 209 MB statt
  650 MB**, ZIP 50 MB. Dazu `etc`, `COPYING` (GPL v3), `SOURCE.txt` (Quellcode-Link, Laufzeitbibliotheken).
- Veröffentlicht als eigenes GitHub-Release (Vorabversion, Tag `addon-openfoam-2606.1`, `build/release_addon.ps1`),
  damit der Updater (`/releases/latest`) es nicht für ein SimCraft-Update hält.

## Genauigkeit

Rohr laminar Re 50 (Hagen-Poiseuille, Δp im ausgebildeten Bereich), Kugel Re 100 (c_W, Referenz 1,087):

| Netz | OpenFOAM | SU2 |
|---|---|---|
| reine Tetraeder h = 0,5 mm | Δp **+18,1 %** (auch 0,35 mm: +17 %) | – |
| extrudierte Prismen 0,5 / 0,35 mm | 0,26 % / 0,17 % | – |
| Tetraeder 0,5 mm → polyDualMesh | **+1,13 %** | 3,82 % |
| SimCraft-Netz grob, Polyeder (Test `rohr_of`) | +3,8 % | < 2 % |
| SimCraft-Netz mittel, Polyeder (Test `rohr_of`) | **1,85 %** | 0,99 % |
| Kugel, Viertelmodell Tetraeder → Polyeder | c_W +1,35 % (216 s, 1 Kern) | 1,10 % (69 s, 8 Kerne) |
| Kugel, SimCraft-Netz mittel, Polyeder | +2,77 % (477 s) | 1,44 % |

- Zellzentrierte Finite Volumen auf **Tetraedern** sind an der Wand grundsätzlich ungenau (Wandreibung +18 %,
  unabhängig von Schemata: uncorrected, leastSquares, mehr Nichtorthogonalitäts-Korrekturen, engere Toleranzen –
  alle +20 … +32 % bei h = 1 mm). Abhilfe: Prismen/Hexaeder oder **polyDualMesh** (Polyeder um jeden Knoten, wie
  SU2s Kontrollvolumen). SimCraft nutzt polyDualMesh; meldet checkMesh danach Fehler (zusammengedrückte
  Wandschichten), rechnet es auf dem ursprünglichen Netz.
- Laminar braucht die genaue Stufe **ohne Begrenzer** (Gradienten Gauss linear, snGrad corrected, SIMPLEC):
  mit cellLimited/limited 0,5 lag das Rohr bei 5 %, mit Upwind (nur Stufe 1) bei 9,8 %.
- Volumenstrom ist bei OpenFOAM **exakt** (`flowRateInletVelocity`, Bilanz aus den Flächenflüssen), keine Regelung.

## Austritt ins Freie (Sprinkler)

Sprinkler 1,8 mm / 60°, Wasser 2 l/min, SimCraft-Netz grob (917 000 Zellen, 14 Wandschichten), k-ω SST:

- SU2: Fernfeld konvergiert nicht, Massenbilanz 66 % daneben (docs/cfd/DUESEN.md).
- OpenFOAM, Rand `totalPressure` p0 = 0 + `pressureInletOutletVelocity`, k/ω `inletOutlet`:
  - 2. Ordnung von Anfang an (linearUpwind, Relax. U 0,7 / p 0,3): divergiert bei Iteration 36.
  - Polyedernetz: 7 negative Zellen (zusammengedrückte Schichten), divergiert bei Iteration 84.
  - **Robust** (Upwind, cellLimited, limited corrected 0,33, Relax. U/k/ω 0,5, p 0,2, 2 Korrekturen):
    **konvergiert**, Massenbilanz 0,00 %, Einlassdruck 0,0328 bar ab Iteration 300 stabil, K ≈ 11 l/min/√bar,
    Strahl ≈ 2,5 m/s. 600 Iterationen in 2176 s (3,7 s je Iteration, ein Kern).
  - **2. Stufe** (linearUpwind ab der robusten Lösung, Iteration 600 → 1000, 1503 s): stabil, Bilanz ±0,002 %,
    Einlassdruck **0,0263 bar** (1. Ordnung 0,0328 bar – also 25 % zu hoch), ab Iteration ~750 auf 0,2 % fest.

Düse Ø20 → Ø8 mm (Kegel 30 mm, Bohrung 20 mm), Wasser 10 l/min, ins Freie, SST, Test `duese_frei_of`:

| | SU2 (0.9.0 und 0.10.0 gleich) | OpenFOAM |
|---|---|---|
| Massenbilanz Umgebung | **82–91 % daneben**, nicht konvergiert | **0,00 %**; grob 551 It. (413 s), mittel 476 It. (1059 s) |
| Ausflusszahl A_eff / A_Mund | 0,37 (unbrauchbar) | grob **0,82**, mittel **0,87** |
| Druckverlust | 0,42 bar (unbrauchbar) | grob 0,080 bar, mittel 0,071 bar |
| K-Faktor | – | grob 35,3, mittel 37,4 l/min/√bar |

Erwartet wäre eine Ausflusszahl um 0,9 (Strahlprofil α ≈ 1,05, Reibung in der Bohrung L/D = 2,5, kaum Verlust im
Kegel). OpenFOAM nähert sich dem mit feinerem Netz (0,82 → 0,87); auf dem groben Netz ist der Druckverlust etwa 20 % zu
hoch. Für Düsen mit OpenFOAM mindestens das mittlere Netz nehmen. Ursache der Netzabhängigkeit: Das Polyedernetz hat
an den Wandschichten 19 (mittel 31) Zellen mit negativem Volumen, OpenFOAM rechnet deshalb auf dem
Tetraeder-/Prismennetz (wie beim Rohr auf Tetraedern zu viel Reibung). Für K-Faktoren ist das eine Schätzung,
kein validierter Wert (KI-26). SU2 kennzeichnet sein Ergebnis zu Recht als unbrauchbar.

**Konvergenz:** OpenFOAMs normierte Residuen bleiben bei Strahlen ins Freie bei 10⁻⁵ (U, k) stehen, obwohl sich
nichts mehr ändert. SimCraft beendet Stufe 2 deshalb auch, wenn der flächengemittelte Einlassdruck über 100
Iterationen auf 0,2 % fest ist (Druckresiduum < 10⁻³), und meldet die Rechnung als konvergiert.

Daraus der Ablauf in `cfd/openfoam.py`: **Stufe 1** robust (Upwind, ohne Konvergenzkriterium, damit die ungenaue
Lösung nicht als fertig gilt), **Stufe 2** genau ab der Startlösung; divergiert Stufe 2, gilt Stufe 1 mit Warnung.

## Einbindung

- `simcraft/addons.py`: Katalog, Download über die GitHub-API (`/releases/tags/<tag>`), Größe und SHA-256 (Digest
  des Assets) geprüft, nur Pfade unterhalb des Paketordners, Austausch über `.new`/`.old`, Entfernen.
  Ordner `<Programm>\addons\<id>`; Updates lassen ihn stehen (nicht in `updater.PROGRAM_ITEMS`).
- `simcraft/cfd/openfoam.py`: SimCraft-Netz (mesh.su2) → gmsh MSH 2.2 (Prismen umsortiert: VTK-Keil → gmsh) →
  gmshToFoam → polyDualMesh/checkMesh → Randbedingungen aus `run.make_config` → simpleFoam zweistufig →
  Ergebnis in SU2-Form (`restart.csv` mit Knotenwerten in Netzknoten-Reihenfolge, `history.csv`), damit
  `run.evaluate`, Ergebnisfelder und Anzeige unverändert bleiben. Polyederzellen gehören meist zum Knoten mit
  gleicher Nummer, an Rändern aber nicht immer – Zuordnung über Zellmittelpunkte (KD-Baum).
- Studie: `FlowSettings.solver` = auto / su2 / openfoam. **Automatisch** = OpenFOAM bei Austritt ins Freie, wenn
  installiert. Umströmung (Aero) rechnet immer SU2.
- Oberfläche: Karte Strömung „Löser“; Einstellungen › Zusatzpakete (Installieren/Entfernen mit Fortschritt);
  Rechnen mit OpenFOAM ohne Paket bietet die Installation an, Austritt ins Freie empfiehlt sie einmalig.
- Tests: `tests/addons_test.py` (ohne Netz), `tests/cfd_run_test.py rohr_of duese_frei_of`.
