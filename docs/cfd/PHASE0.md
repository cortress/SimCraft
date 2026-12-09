# Strömung – Phase 0: Machbarkeit SU2

Stand: 2026-12-09 · Ergebnis: **GO für SU2** · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md)

## Kurzfassung

| Frage aus der Roadmap | Ergebnis |
|---|---|
| Läuft SU2 portabel ohne Installation? | **Ja.** `SU2_v8.6.0_win64-omp.zip` (offizielles Release, 28 MB). Es genügen `SU2_CFD.exe` (25 MB) und `SU2_SOL.exe` in `_tools\su2`. |
| Mehrkern ohne MPI-Installation? | **Ja.** Der OpenMP-Build rechnet mit `SU2_CFD.exe -t <Threads>`, MS-MPI wird nicht gebraucht. Risiko 2 der Roadmap ist erledigt. |
| gmsh-Netz → SU2? | **Ja.** `gmsh.write("mesh.su2")` schreibt Netz und Randmarker direkt aus den Physical Groups (Namen = `MARKER_TAG`). 2D und 3D getestet. `Mesh.ScalingFactor = 1e-3` rechnet mm → m um. |
| < 2 % gegen exakte Lösungen und Benchmarks? | **Ja**, siehe unten. Alle drei Fälle bestanden. |

## Validierung (`src/tests/cfd_validate.py`)

Aufruf: `..\_tools\python\python.exe tests\cfd_validate.py [rohr|zylinder|kugel][=Parameter]`, Arbeitsordner
`cache\cfd_validate\<fall>` (nicht im Git). Rechner: i9-11900K, 8 Kerne / 16 Threads.

### Rohrströmung Hagen-Poiseuille (3D, Tetraeder)

D = 10 mm, L = 100 mm, Wasser, Re = 50. Ausgewertet im ausgebildeten Bereich x = 40 … 90 mm. Die Prüfung erfolgt gegen
den tatsächlich durchströmenden Volumenstrom Q, integriert über den Querschnitt.

| Netz (Kern / Wand) | Knoten | Δp | u_max | Zeit |
|---|---|---|---|---|
| 0,5 / 0,5 mm | 48 539 | 3,82 % ✗ | 1,29 % | 70 s* |
| 0,5 / 0,25 mm | 65 561 | 2,64 % ✗ | 1,13 % | 90 s* |
| **0,35 / 0,35 mm** | 131 801 | **1,66 %** ✓ | **0,60 %** ✓ | 219 s* |

\* noch mit den alten Löser-Einstellungen gemessen (CFL 100, innerer Löser 30 Iterationen bei 10⁻⁸), heute etwa 3,5-mal schneller.

Konvergenz etwa 2. Ordnung (3,82 % → 1,66 % bei h/1,43). Für < 2 % beim Druckverlust braucht es **≥ 14 Knoten über
dem Radius**. Das Geschwindigkeitsprofil ist schon auf dem groben Netz parabolisch (0,2 bis 0,4 % RMS).

### Zylinder im Kanal, Schäfer & Turek 2D-1 (2D, Dreiecke)

Re = 20, parabolischer Einlass (Profil über `SPECIFIED_INLET_PROFILE`). Referenz: c_W = 5,57954, Δp = 0,117520 (John & Matthies 2001).

| h Zylinder / außen | Knoten | c_W | Δp | c_A (Ref. 0,010619) | Zeit |
|---|---|---|---|---|---|
| 0,002 / 0,02 m | 6 435 | 0,10 % ✓ | 1,07 % ✓ | 0,00863 | 6 s |
| 0,001 / 0,01 m | 24 943 | 0,26 % ✓ | 0,37 % ✓ | 0,00994 | 22 s |
| 0,0005 / 0,005 m | 98 111 | 0,19 % ✓ | 0,09 % ✓ | 0,01030 | 96 s |

Der Auftrieb ist sehr klein (c_A ≈ 0,01) und konvergiert erkennbar zur Referenz. Für eine 2-%-Prüfung ist er
ungeeignet, deshalb wird er nur berichtet.

### Kugel Re = 100 (3D, Tetraeder, Viertelmodell)

D = 1 m, U = 1 m/s, ν = 0,01 m²/s. Gebiet x = −10 … 20 D, y, z = 0 … 10 D, Symmetrieebenen y = 0 und z = 0 (Strömung
bis Re ≈ 210 achsensymmetrisch), reibungsfreie Seiten, Nachlauf-Verfeinerung bis 4 D. Referenz: c_W = 1,087
(Johnson & Patel 1999; andere Quellen 1,08 bis 1,10).

| h Kugel / Nachlauf / außen | Knoten | c_W | Abw. | Zeit |
|---|---|---|---|---|
| 0,025 / 0,08 / 1,5 m | 10 646 | 1,0730 | 1,29 % ✓ | 11 s |
| 0,0125 / 0,04 / 0,75 m | 72 970 | 1,0751 | 1,10 % ✓ | 120 s |
| 0,008 / 0,025 / 0,5 m | 267 245 | 1,0809 | 0,56 % ✓ | 612 s |

Der Wert konvergiert monoton gegen die Referenz. Der Rest ist teils Netz-, teils Gebietseinfluss: Eine Sperrung durch
die Seitenwände bei 10 D würde den Widerstand eher erhöhen, der Fehler kommt also vom Netz.

## Erkenntnisse für die nächsten Phasen

1. **Einlass als Volumenstrom (Phase 1):** SU2 speichert Werte an den Knoten (vertex-based). Die Knoten auf der Kante
   Einlass/Wand haften (u = 0), deshalb verliert eine Geschwindigkeitsvorgabe einen Randring der Breite ≈ h/2: im
   Rohr 5 bis 8 % des Durchflusses. Der inkompressible Löser kennt **keinen Massenstrom-Einlass** (nur `VELOCITY_INLET`
   oder `PRESSURE_INLET`). SimCraft muss daher den Volumenstrom selbst regeln: rechnen, Q über den Auslass messen,
   Einlassgeschwindigkeit mit Q_soll/Q_ist skalieren, mit Restart weiterrechnen. Alternative: Einlassprofil, das am
   Rand null ist (ausgebildete Rohrströmung).
2. **Ausgaben selbst auswerten:** `Avg_Massflow` aus `MARKER_ANALYZE` lieferte im Rohr einen unplausiblen Wert
   (≈ 1/120 des Erwarteten, Ursache offen). Kräfte (`CD`, `CL`) sind dagegen korrekt. Durchfluss und Druckdifferenzen
   wertet SimCraft aus der Restart-CSV selbst aus (Interpolation, Integration).
3. **Bezugswerte der Beiwerte:** SU2 bildet c_W und c_A mit `INC_DENSITY_INIT`, dem Betrag von `INC_VELOCITY_INIT`
   und `REF_AREA` (2D: Bezugslänge). Bestätigt durch den Zylinder (0,1 %). In SimCraft also `INC_VELOCITY_INIT` =
   Anströmgeschwindigkeit setzen.
4. **Löser-Einstellungen:** CFL 1000 mit einem inneren FGMRES/ILU-Löser von 10 Iterationen bei 10⁻⁴ ist bei gleichem
   Ergebnis 3,5-mal schneller als CFL 100 mit 30 Iterationen bei 10⁻⁸ (Rohr, 48 k Knoten: 80 s → 23 s). Jetzt
   Standard in `su2.inc_base`.
5. **Konvergenzkriterium:** Das absolute `rms[P]` hängt von den Einheiten ab. Im Rohr mit Δp ≈ 0,08 Pa startet es
   schon bei −9,6. Für die Produktversion stattdessen das Cauchy-Kriterium auf der Zielgröße (c_W, Δp) plus
   Residuenabfall verwenden (Phase 4).
6. **Rechenzeit:** etwa 7 µs je Knoten und Iteration mit 8 Threads, dazu 3,5 s Vorbereitung. Hochgerechnet auf 3 Mio.
   Knoten: ≈ 20 s je Iteration, bei 100 bis 300 Iterationen also 35 bis 100 min. Das ist zu langsam für das Ziel von
   10 bis 60 min. Zu prüfen sind der MPI-Build (skaliert bei SU2 meist besser als OpenMP, braucht aber msmpi.dll) und
   Mehrgitter (`MGLEVEL`).
7. **2D-Netze:** `MARKER_INLET` und `INC_VELOCITY_INIT` verlangen auch in 2D drei Komponenten.
8. **Netz-Feinheit:** Für < 2 % braucht es an Wänden ≥ 14 Knoten über dem Radius (Rohr) bzw. h ≈ D/100 am
   umströmten Körper (Zylinder). Das bestätigt die Roadmap: wandnahe Verfeinerung ist Pflicht (Phase 3).

## Entscheidung

**GO:** SU2 8.6.0 (OpenMP) wird der Strömungslöser von SimCraft. Nächster Schritt ist **Phase 1** (Datenmodell:
Studienarten AERO/FLUID, Fluid-Bibliothek, Randbedingungen, Volumenstrom-Regelung nach Erkenntnis 1). Parallel dazu
sollte der Rechenzeit-Punkt 6 geklärt werden, bevor Phase 3 große Netze erzeugt.

## Lizenz

SU2 steht unter LGPL 2.1. SimCraft ruft `SU2_CFD.exe` als eigenständiges Programm auf und linkt nicht dagegen. Bei der
Weitergabe der EXE müssen der Lizenztext und der Hinweis auf die Quelle (github.com/su2code/SU2) beiliegen. Das wird
beim Einbau in `build.ps1` ergänzt (Phase 4).
