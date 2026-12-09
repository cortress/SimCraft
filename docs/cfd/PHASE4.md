# Strömung – Phase 4 (Rechnen aus der Oberfläche)

Stand: 2026-12-09 · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md) · vorher: [PHASE3.md](PHASE3.md)

## Ergebnis

*Rechnen* löst Strömungsstudien jetzt vollständig. Bei Bedarf entstehen vorher Gebiet und Netz, dann läuft SU2
im Hintergrund.

- **Abbrechen:** Mit *Stopp* im Menüband bricht man ab; der Zwischenstand wird ausgewertet.
- **Verlauf:** Der neue Reiter *Verlauf* zeigt das Druckresiduum (log) und bei Aero c_W live je Iteration.
- **Werte:**
  - Aero: Widerstand, Auftrieb, Seitenkraft [N], c_W, c_A, Stirnfläche, Staudruck.
  - Durchströmung: statischer und Totaldruckverlust, Volumenstrom, Geschwindigkeit und Druck je Öffnung.
  - Beide: größte Geschwindigkeit, Iterationen, Konvergenz.
- **Bewertung:** eine Kurzfassung in Klartext. Die eigentliche Bewertung mit Netzstudie folgt in Phase 6.

Code:
- `src/simcraft/cfd/run.py`: `make_config` (Studie → SU2), `solve`, `evaluate`, `FlowResult`
  (`result.json` im Fallordner `…\solve`), `assess`.
- `gui/convergence.py`: Verlaufsdiagramm.
- `main_window.py`: `run_flow`, `stop_flow`, `_show_flow_result`.

Tests: `src/tests/cfd_run_test.py [kugel rohr rohrbogen koerper]`, `gui_flow_smoke.py` (Rechnen, Verlauf, Stopp).

## Konfiguration aus der Studie (`make_config`)

| Rand | SU2 |
|---|---|
| `inlet` (Aero) | Geschwindigkeitseinlass in Strömungsrichtung |
| `inlet_<i>` (Fluid) | Geschwindigkeit senkrecht zum Deckel (Normale aus dem Netz); Volumen- und Massenstrom werden geregelt (`su2.regulate_inflow`) |
| `outlet`, `outlet_<i>` | Druckauslass (Überdruck aus der Randbedingung, Aero 0) |
| `far`, `symmetry_<i>` | `MARKER_SYM` |
| `slip_wall_<i>` | `MARKER_EULER` |
| `ground` | fest: haftende Wand **mit Prismenschichten**; mitlaufend: reibungsfrei (Näherung) |
| `wall` | haftende Wand |

**Laminar:** unverändert die validierte Einstellung aus Phase 0–3 (FDS, MUSCL ohne Limiter, CFL 1000, LU_SGS).

**Turbulent:** `INC_RANS` mit SST. Freie Turbulenz 1 %, Viskositätsverhältnis 10. Die CFL-Zahl wird adaptiv von
20 auf höchstens 500 hochgefahren. Venkatakrishnan-Limiter mit Koeffizient 20.

**Abbruch:**
- Aero: Cauchy-Kriterium auf c_W (10 Iterationen, 10⁻⁴).
- Durchströmung: relativer Abfall des Druckresiduums, laminar 10⁻⁶, turbulent 10⁻⁴.
- Höchstens *Iterationen* (Vorgabe 2000).

Messung (`cfd_bench.py --base kugel_100_medium`, 340 000 Knoten):

| Variante | Zeit | Iterationen | c_W |
|---|---|---|---|
| rms[P] < 10⁻¹⁰ (bisher) | 95 s | 64 | 1,07137 |
| rms[P] < 10⁻⁹ | 75 s | 43 | 1,07158 |
| **Cauchy 10⁻⁴ (neu, Aero)** | **72 s** | 45 | 1,07155 (+0,02 %) |
| Cauchy 10⁻⁵ | 90 s | 61 | 1,07137 |
| 16 Threads | 111 s | 88 | 1,07132 |
| CFL 10⁴ | 92 s | 64 | 1,07136 |

Seit Phase 1 sind die Einstellungen schon schnell. Ein Teil der Zeit ist fest, unabhängig vom Abbruchkriterium
(Netz einlesen, Vorverarbeitung).

## Gefundene Probleme und Lösungen

1. **`\` im Netzpfad:** SU2 liest `\` als Zeilenfortsetzung. Pfade in der Konfiguration mit `/`.
2. **SST braucht `SOLVER= INC_RANS`.** Mit `INC_NAVIER_STOKES` bricht SU2 ab.
3. **SST startet nicht aus ruhendem Fluid** (k, ω aus |v| = 0 → NaN). Start mit der Einlassgeschwindigkeit.
4. **MUSCL ohne Limiter divergiert bei SST** in Iteration 2–3. Die Wandzellen bei y⁺ ≈ 1 sind extrem flach (Körper
   30 m/s: 10,7 µm). Venkatakrishnan stabilisiert. Mit dem Standardkoeffizienten 0,05 begrenzt er aber auch in glatten
   Bereichen, rechnet dort praktisch in erster Ordnung, und das Residuum bleibt bei 10⁻⁴,³ stehen. Mit Koeffizient 20
   begrenzt er nur an starken Sprüngen.
5. **Fester Boden ohne Wandschichten verstopft den Windkanal.**
   - Die erste Bodenzelle lag ~50 mm hoch.
   - Der SST-Wandwert ω = 60 ν/(β₁ d²) wird dadurch winzig (≈ 4/s). Die Wirbelviskosität wird riesig, und die
     Bodengrenzschicht ist nach 1 m über 150 mm dick.
   - Folge: Der Kern beschleunigt von 30 auf 40 m/s, der Druck fällt um 600 Pa, und der Körper sah +300 Pa auf allen
     Flächen (c_A = −1,0).
   - Lösung: Bei festem Boden bekommt auch der Boden Prismenschichten (`mesh.py`, Gruppen `wall` + `ground`).
     Die Verfeinerung bleibt am Bauteil.
   - SU2-Wandfunktionen (`MARKER_WALL_FUNCTIONS`) stürzen im inkompressiblen OpenMP-Build ab.
6. **Durchfluss am Rand:** Auf groben Netzen ist er etwa 1 % ungenau (Knotenwerte, wie in Phase 3). Die
   Massenbilanz-Prüfung nutzt deshalb die 2-%-Toleranz.

## Validierung und Tests

`cfd_run_test.py` geht über dieselbe Kette wie die Oberfläche (Studie → Gebiet → Netz → `run.solve`):

| Fall | Ergebnis | Ziel | |
|---|---|---|---|
| Kugel Re 100, laminar, Netz mittel | c_W = 1,0732 (Referenz 1,087), 41 It., 3 min | < 2 % | ✓ 1,27 % |
| Rohr Re 50, laminar, 0,0236 l/min geregelt | Δp im Kern 1,13 % zu Hagen-Poiseuille, Durchfluss 1,27 %, Massenbilanz 1,20 % | < 2 % | ✓ |
| Körper auf festem Boden, 30 m/s, SST, Netz grob | c_W = 0,316, c_A = 0,39; über 200 Iterationen gemittelt, Ende nach 1050 Iterationen (15 min) | plausibel 0,2–1,5 | ✓ |
| Rohrbogen 10 l/min, SST, Netz grob | **nicht auskonvergiert**, Massenbilanz verletzt → Bewertung „Ergebnis unbrauchbar“ | Kennzeichnung | ✓ (bekannte Grenze) |

Die Prüfungen `validate.py`, `gui_smoke.py`, `cfd_domain_test.py`, `cfd_mesh_test.py grob --su2` und `gui_flow_smoke.py` sind bestanden.
Der Oberflächentest prüft die Fluid-Rechnung (Kennwerte, Verlauf), Speichern und Laden sowie den Stopp beim Aero-Körper:
Er endet nach 15 Iterationen, und der Zwischenstand wird ausgewertet.

### Auslass-Verlängerung

Beim Rohrbogen liegt der Auslass nur etwa 4 D hinter dem Bogen. Am Druckauslass strömte Fluid zurück, mit Spitzen von
25–40 m/s, laminar wie turbulent. Jeder Auslass wird deshalb im Strömungsgebiet um 5 hydraulische Durchmesser
gerade verlängert (`domain._extend_outlets`, haftende Wand mit Schichten). Der Auslassdruck wird an der
Bauteil-Öffnung gemessen (`run._plane_pressure`), nicht am Ende der Verlängerung. So zählt die Reibung der
Verlängerung nicht zum Druckverlust. Rohr mit Verlängerung: Δp im Kern 1,13 % (vorher 1,26 %).

### Turbulente Durchströmung mit Umlenkung (offen)

Der Rohrbogen mit SST konvergiert auf dem groben Netz trotzdem nicht. Getestet je 300 Iterationen:

| Variante | Ergebnis |
|---|---|
| adaptive CFL (gewählt) | CFL bleibt bei 10–16, Feld nach 2000 It. nicht stationär (Druckwellen zwischen Ein- und Auslass) |
| lineare Toleranz lockerer (CFL steigt auf 500–1000) | divergiert, bis 376 m/s |
| feste CFL 10 | Spitzen 41 m/s |
| Neustart aus Restart | unauffällig, nicht die Ursache |

Der Grund ist noch nicht gefunden. Kandidaten sind die 21 Schichten, die 68 % des Radius füllen, das
Gradientenverfahren an Zellen mit Seitenverhältnis bis 209 und der Start aus dem homogenen Feld.

Schutz bis dahin:
- Die Massenbilanz wird geprüft. Ab 5 % Abweichung zeigt die Bewertung rot „Ergebnis unbrauchbar“.
- Die Volumenstrom-Regelung rechnet nach einem nicht konvergierten Lauf keine weitere Runde und korrigiert keine
  unplausiblen Messwerte (Faktor außerhalb 0,7–1,4).
- Folgerunden der Regelung messen das Residuum absolut (Ziel = in Runde 1 erreichtes Residuum). Vorher zählte das
  relative Kriterium ab jedem Neustart, und jede Runde lief bis zum Iterationslimit.

### Turbulente Konvergenz am stumpfen Körper

Körper 120 mm auf festem Boden, 30 m/s, Netz grob mit 115 000 Knoten, je 500 Iterationen:

| CFL | c_W nach 500 It. | Residuum |
|---|---|---|
| adaptiv ab 20 (gewählt) | 0,336, ruhig | 10⁻²·²⁹ |
| fest 100 | 2,8, springt | 10⁻²·⁰ |
| fest 500 | −7,0, unsinnig | 10⁻²·⁰ |
| adaptiv ab 50, schneller | 0,96, wandert | 10⁻²·⁰ |

- Die adaptive CFL bleibt die ganze Zeit am Minimum (10): Größere Schritte macht SST an diesem Körper nicht mit.
- Nach 2000 Iterationen (817 s) liegt c_W bei 0,282, driftet aber noch um 1–4 % je 200 Iterationen.
- Die Ablösung an der stumpfen Hinterkante ist in Wahrheit instationär; eine stationäre Rechnung pendelt dort.

Deshalb gibt es ein zusätzliches Ende für Aero: Ändert sich der Mittelwert von c_W über zwei aufeinanderfolgende
Fenster à 200 Iterationen um weniger als 0,5 %, endet die Rechnung. Die Kräfte werden dann über das letzte Fenster
gemittelt, und die Bewertung nennt die Schwankung.

Ohne Konvergenz steht ein Hinweis in der Bewertung. Turbulente Fälle sind in `cfd_run_test.py` deshalb
Plausibilitätsprüfungen (Konvergenz wird berichtet, nicht verlangt).

## Offen

- **Turbulente Durchströmung mit Umlenkung (Rohrbogen) konvergiert nicht** – vor Phase 5 untersuchen: SST im
  geraden Rohr Re 10⁴ gegen Blasius, weniger und dickere Schichten, Green-Gauss-Gradienten, Start aus laminarer Lösung.
- Turbulente Konvergenz stumpfer Körper: Ein feineres Netz im Nachlauf, ein Start aus der laminaren Lösung oder eine
  instationäre Rechnung (Phase 10) könnten helfen.
- Ergebnisfelder im 3D-Fenster (Geschwindigkeit, Druck, Schnitte, Stromlinien) → Phase 5.
- Netzstudie und Bewertung → Phase 6; PDF → Phase 8.
- Turbulente Validierungsfälle mit Referenz (ebene Platte, NACA 0012 aus NASA TMR) stehen noch aus. Die
  turbulenten Fälle sind bisher nur auf Plausibilität geprüft.
- Mitlaufender Boden als echte bewegte Wand (`MARKER_MOVING`) statt reibungsfrei.
