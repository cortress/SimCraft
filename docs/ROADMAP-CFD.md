# Roadmap: Strömungssimulation (Aero und Fluid)

Stand: 2026-12-10 · Status: **Phase 0–5 und 4b abgeschlossen** ([Phase 0](cfd/PHASE0.md), [Rechenzeit, Phase 1 und 2](cfd/PHASE1_2.md), [Phase 3](cfd/PHASE3.md), [Phase 4](cfd/PHASE4.md), [Phase 4b](cfd/PHASE4B.md), [Phase 5](cfd/PHASE5.md), [Düsen](cfd/DUESEN.md), [OpenFOAM](cfd/OPENFOAM.md)) · Nächster Schritt: Phase 6 (Bewertung, Netzstudie)

| Phase | Status |
|---|---|
| 0 Machbarkeit | ✓ abgeschlossen 2026-12-09: SU2 8.6.0 OpenMP portabel, gmsh → .su2, Rohr / Zylinder / Kugel < 2 % |
| Rechenzeit | ✓ untersucht 2026-12-09 ([Bericht](cfd/PHASE1_2.md#1-rechenzeit-su2)) |
| 1 Datenmodell | ✓ 2026-12-09: Studien AERO/FLUID, Fluid-Bibliothek, Strömungs-Randbedingungen, Einstellungen, Re/Ma, Volumenstrom-Regelung ([Bericht](cfd/PHASE1_2.md)) |
| 2 Strömungsgebiet | ✓ 2026-12-09: Windkanal, Hohlraum mit automatischen Deckeln, Bauteil als Fluid, Vorschau ([Bericht](cfd/PHASE1_2.md)) |
| 3 Vernetzung | ✓ 2026-12-09: Tetraeder + eigene Prismenschichten (y⁺ ≈ 1, Auslauf in Spalten), Stufen grob/mittel/fein, Schnittanzeige; Rohr < 1,3 %, Kugel mittel 1,44 % / fein 0,41 % über die ganze Kette ([Bericht](cfd/PHASE3.md)) |
| 4 Rechnen | ✓ 2026-12-09: SU2 aus der Oberfläche (Konfiguration aus der Studie, laminar/SST), Stopp, Live-Verlauf, Kräfte/Δp/Durchfluss; Kugel 1,27 %, Rohr 1,14 % über `run.py` ([Bericht](cfd/PHASE4.md)) |
| 4b Turbulenz robust | ✓ 2026-12-10: zweistufiger SST-Start (Barth-Jespersen, dann Venkatakrishnan), 5 % Turbulenzgrad innen, mitlaufender Boden als bewegte Wand; Rohrbogen konvergiert in 600 It., Massenbilanz 0,5 % ([Bericht](cfd/PHASE4B.md)) |
| 5 Ergebnisse | ✓ 2026-12-09: Druck/c_p, Geschwindigkeit, Totaldruck, Wandschubspannung, y⁺, k; Schnitt mit Regler, Stromlinien; τ_w im Rohr 1,32 %; Teilchen in der Zeitleiste, Antasten, ζ, Ergebnis im Projekt ([Bericht](cfd/PHASE5.md)) |
| Düsen, Empfehlungen | ✓ 2026-12-10: Austritt ins Freie (Umgebungsraum, Fernfeld), Spaltanalyse mit Darcy-Abschätzung, Netz je Fläche nach Spalt, K-Faktor/ζ an der engsten Öffnung, Empfehlungen mit Übernehmen ([Bericht](cfd/DUESEN.md)) |
| OpenFOAM (Zusatzpaket) | ✓ 2026-12-15: zweiter Löser für Austritt ins Freie, Download bei Bedarf von GitHub, polyDualMesh, zweistufig, Ergebnis in SU2-Form ([Bericht](cfd/OPENFOAM.md)) |
| 6 Bewertung | **nächster Schritt** |
| 7–10 | offen |

## Ziel

Zwei neue Studienarten, die wie die bestehenden funktionieren (CAD öffnen, Randbedingungen anklicken, rechnen,
Bewertung lesen, PDF):

- **Aero (Umströmung):** Körper im Luftstrom (Gehäuse, Drohne, Spoiler, Fahrzeugform) → Widerstand, Auftrieb,
  Druckverteilung, Nachlauf.
- **Fluid (Durchströmung):** Rohre, Kanäle, Ventile, Kühlkörper, Verteiler → Druckverlust, Durchfluss,
  Geschwindigkeiten, Totwassergebiete.

**Genauigkeitsziel: < 2 % für alle Validierungsfälle** (Vorgabe des Nutzers, gleich wie bei der FEM).

## Grundsatzentscheidung: Löser

Ein eigener Strömungslöser wäre ungleich größer als der Strukturlöser (Turbulenz, Druck-Geschwindigkeits-Kopplung,
Stabilität). Deshalb einen bewährten Open-Source-Löser einbinden; SimCraft übernimmt Vorbereitung, Vernetzung,
Steuerung, Auswertung und Bewertung – so wie heute gmsh und PARDISO.

| Weg | Vorteile | Nachteile |
|---|---|---|
| **SU2** (gewählt) | Fertige Windows-Programme, portabel. Liest gmsh-Netze (`.su2`). Inkompressibel und kompressibel, SA/SST, Wärmeübergang. LGPL, als eigenes Programm aufgerufen. Mehrkern über OpenMP-Build ohne MPI (Phase 0). | Wandnahe Prismenschichten in 3D mit gmsh aufwendig. Rechenzeit ~7 µs/Knoten/Iteration (8 Threads). |
| OpenFOAM (blueCFD-Core) | Sehr mächtig, snappyHexMesh erzeugt Wandschichten automatisch. | Mehrere GB, unter Windows sperrig, Steuerung über viele Textdateien. |
| Eigener Gitter-Boltzmann-Löser (Numba, Voxel) | Kein Fremdprogramm, Live-Vorschau in Sekunden. | Grob (c_W ±15 %), als alleiniger Löser nicht belastbar. |

**Empfehlung:** SU2 als Hauptlöser; optional später Gitter-Boltzmann als „Windkanal-Vorschau“ (Phase 9).

**Erste Ausbaustufe:** stationär, inkompressibel (< Mach 0,3: Luft < ~100 m/s, alle Flüssigkeiten), laminar oder
turbulent (SST). Instationär, kompressibel und Wärmeübergang später.

## Phasen

| # | Phase | Inhalt | Aufwand |
|---|---|---|---|
| 0 | **Machbarkeit** | SU2 portabel nach `_tools\su2`, Mehrkern unter Windows ohne Installation prüfen, gmsh-Netz als `.su2`. Rohrströmung, Kugel und **Zylinder-Benchmark (Schäfer/Turek) mit gmsh-Netzen < 2 %** – Go/No-Go-Kriterium. | klein |
| 1 | **Datenmodell** | Studienarten `AERO`, `FLUID`. Fluid-Bibliothek (Luft 20 °C, Wasser, Hydrauliköl, Wasser-Glykol: ρ, μ, c_p, k). Randbedingungen Einlass (Geschwindigkeit/Volumenstrom), Auslass (Druck), Wand (haftend/gleitend), Symmetrie, Fernfeld. In `.simcraft` speichern. | klein |
| 2 | **Strömungsgebiet** | *Aero:* Windkanal-Assistent (Quader ~3 L vorn, 3 L seitlich, 8 L hinten), Richtung, Geschwindigkeit, optional Boden (fest/mitlaufend); Bauteil mit OpenCASCADE ausschneiden. *Fluid:* Hohlraum als Fluidkörper, Öffnungen per Klick als Ein-/Auslass schließen. Vorschau im 3D-Fenster. | mittel |
| 3 | **Vernetzung** | Tetraeder mit Verfeinerung am Körper und im Nachlauf. **Prismenschichten an Wänden Pflicht (y⁺ ≈ 1)** für < 2 %; sonst snappyHexMesh nachziehen. y⁺-Rechner für erste Zellhöhe. Netzstufen Grob/Mittel/Fein. ~3–10 Mio. Zellen. | groß (Hauptrisiko) |
| 4 | **Rechnen** | SU2-Konfiguration erzeugen, im Hintergrund starten, abbrechbar. Live-Diagramm Residuen und Kräfte (Verlaufsdatei). Automatisches Ende, wenn c_W stabil. | mittel |
| 5 | **Ergebnisse** | Geschwindigkeit, Druck, c_p, Wandschubspannung, y⁺. Schnittebenen mit Regler. Stromlinien. Kräfte/Momente mit c_W, c_A, Stirnfläche automatisch. Fluid: Δp Ein-/Auslass, Volumenstrom, Zeta. Zeitleiste: wandernde Partikel. | mittel |
| 6 | **Bewertung** | Gültigkeit (Re, Ma, Konvergenz, y⁺ zum Modell, Netz). **Netzstudie in jeder Rechnung:** drei Netzfeinheiten, Richardson-Extrapolation, Netzfehler in Bewertung und PDF („Netzfehler c_W ≈ 0,8 %“). Physik: Ablösung, Druckverlust, c_W-Vergleich, Hinweise („Hinterkante abrunden“). | mittel |
| 7 | **Kopplung** | Oberflächendruck als Last in eine Statik-Studie (einseitige FSI: hält der Spoiler bei 200 km/h?). Wärmeübergangszahlen an die Thermik übergeben. | mittel |
| 8 | **PDF-Bericht** | Ausgangslage (Fluid, Geschwindigkeit, Gebiet, Netz), Druck-/Geschwindigkeitsbilder, Stromlinien, Schnitte, Kräftetabelle, Konvergenz, Netzfehler, Fazit. | klein |
| 9 | *Optional: Windkanal-Vorschau* | Gitter-Boltzmann auf Voxeln (Numba), animierte Umströmung in Sekunden zum Formvergleich. | mittel |
| 10 | *Später* | Instationär (Wirbelablösung), kompressibel, konjugierter Wärmeübergang, drehende Bauteile (Lüfter, Propeller). | groß |

## Validierung (Pflicht vor jedem Release, Ziel < 2 %)

Gegen Windkanalmessungen sind 2 % nicht erreichbar: Turbulenzmodelle (RANS) weichen bei Ablösung 5–20 % vom Experiment
ab, die Messungen streuen selbst um mehrere Prozent. Daher Prüfung gegen **exakte Lösungen und präzise
Referenzrechnungen** – das weist den Fehler nach, den SimCraft selbst verursacht.

| Fall | Referenz | Ziel |
|---|---|---|
| Laminare Rohrströmung (Hagen-Poiseuille) | exakt: Δp = 128 μ L Q / (π d⁴), Profil | < 2 % |
| Laminare Spaltströmung (Couette / ebener Kanal) | exakt | < 2 % |
| Laminare ebene Platte (Blasius) | c_f = 0,664 / √Re_x | < 2 % |
| Deckelgetriebener Hohlraum, Re 100 / 1000 | Ghia et al. 1982, Erturk 2005 | < 2 % |
| Zylinder im Kanal, Re 20 (Schäfer/Turek 2D-1, 3D-1Z) | c_W = 5,5795, Δp = 0,1175 (2D) | < 2 % |
| Kugel laminar, Re 100 | hochgenaue Referenzrechnung, c_W ≈ 1,09 | < 2 % |
| Turbulente ebene Platte SA/SST (NASA Turbulence Modeling Resource) | auskonvergierte Referenzrechnungen | < 2 % |
| NACA 0012, α = 0°/10°/15°, SA/SST (NASA TMR) | auskonvergierte Referenzrechnungen c_A, c_W | < 2 % |
| *Später:* laminarer Wärmeübergang im Rohr | Nu = 3,66 / 4,36 (exakt) | < 2 % |

**Plausibilitätsfälle** (Abweichung wird berichtet, entscheidet nicht über Bestanden): Kugel Re 10⁴–10⁵ (c_W ≈ 0,40–0,47),
Ahmed-Körper 25° (c_W ≈ 0,29).

## Risiken

1. ~~Wandnahe Netzschichten in 3D mit gmsh~~ – gelöst in Phase 3 mit eigener Prismenerzeugung (siehe
   [PHASE3.md](cfd/PHASE3.md)); snappyHexMesh nicht nötig.
2. ~~SU2-Mehrkern unter Windows ohne Installation~~ – erledigt: OpenMP-Build (`-t <Threads>`), kein MPI nötig.
3. Rechenzeit/Speicher: gemessen ~7 µs je Knoten und Iteration (8 Threads) → 3 Mio. Knoten ≈ 35–100 min. Vor Phase 3
   MPI-Build und Mehrgitter (`MGLEVEL`) prüfen. Fortschritt und Abbruch nötig.
4. Erwartung: < 2 % gilt für die Rechnung (Netz, Löser), nicht für den Vergleich RANS ↔ Realität bei Ablösung –
   muss in Bewertung und PDF klar stehen.
5. Paketgröße: SU2 + ~50–150 MB.

## Reihenfolge

Phase 0 als Prototyp → Go/No-Go. Bei Go: 1 → 2 → 3 → 4 → 5 zuerst für **Durchströmung** (Gebiet und Netz einfacher),
dann Aero, dann 6 → 8 → 7, Phase 9 bei Bedarf.
