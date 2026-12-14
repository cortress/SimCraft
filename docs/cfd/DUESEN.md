# Düsen, Sprinkler und Empfehlungen (2026-12-10)

Ziel: Düsen und Sprinkler rechnen, deren Strahl ins Freie tritt, und aus Geometrie, Studie und Ergebnis konkrete
Einstellungen vorschlagen. Beispiel: Stallsprinkler (3 Körper: Düseneinsatz, Winkelkörper mit 60°-Fächerschlitz,
Überwurfmutter mit Gewinde), Wasser 2 l/min.

## Austritt ins Freie

Der Fächerschlitz des Sprinklers endet auf gewölbten Flächen. Dort lässt sich kein ebener Deckel als Auslass setzen.

- Schalter „Austritt ins Freie (Düse, Sprinkler)“ in der Karte Strömung (nur Fluidraum „Hohlraum im Bauteil“).
- Nur der Einlass bekommt einen Deckel. Um das Bauteil legt SimCraft einen Umgebungsraum (Quader, Rand
  0,25 × Diagonale). Fluidgebiet = Quader − Bauteile − Stopfen.
- Der Stopfen ist ein Zylinder mit dem 3-fachen Einlassradius, der stromauf vom Deckel liegt. Er schneidet den
  Zulauf (Schlauch, Gewinde) weg, damit die Umgebung nicht von hinten ins Bauteil strömt.
- Eingeschlossene Taschen zwischen den Teilen werden verworfen, mit Warnung (Sprinkler: 2 Taschen, 766 mm³, der
  Ringraum der Mutter).
- Die Außenflächen des Quaders bilden den Rand `outlet_free`.
- **Rand in SU2: Fernfeld (`MARKER_FAR`) mit fast ruhender Umgebung** (1 % der Einlassgeschwindigkeit,
  `run.FREE_AMBIENT`, 0 Pa). Divergiert nicht, konvergiert beim Sprinkler aber nicht (siehe unten).
  - Ein Druckauslass divergierte: Der Strahl saugt über den ganzen Rand an, und die Rückströmung schaukelte sich in
    ~150 Iterationen auf (10⁸ m/s an den Quaderecken).
  - Eine kleinere CFL (max. 50) half nicht.
- Kennwerte bei Strahl ins Freie (Wertetabelle, Bewertung):
  - K-Faktor = Q [l/min] / √(p_Einlass [bar])
  - Strahlgeschwindigkeit v = √(2 Δp_tot / ρ)
  - wirksamer Querschnitt A_eff = Q / v

## Engstellen und Netz

Ein einheitlich feines Netz kostete 16,5 Mio. Zellen. Deshalb wird jetzt je Fläche nach dem Spalt verfeinert.

- **Spaltanalyse** (`mesh.face_gaps`):
  - Strahlen von den Dreiecken eines groben Oberflächennetzes ins Fluid.
  - Getroffene Gegenfläche über VTK `vtkStaticCellLocator` (16 s statt 483 s mit numpy).
  - Je Fläche das 20-%-Quantil des Abstands.
  - Treffer auf Öffnungen zählen nicht (sonst „Spalt“ von 0,13 mm an der Einlassrundung).
- **Durchströmte oder ruhige Fläche:** Gewinde und Rändel der Mutter sind enge Spalte, aber kaum durchströmt.
  - Eine grobe Darcy-Rechnung (Hele-Shaw, ∇·(d² ∇φ) = 0, d = Wandabstand, φ = 1 am Einlass, 0 am Auslass) gibt
    je Fläche eine Geschwindigkeit relativ zum Einlass.
  - Flächen unter 0,1 sind „ruhig“: keine Spaltverfeinerung, keine Wandschichten.
  - Beim Sprinkler sind 506 von 580 Flächen ruhig; die Schlitzflächen liegen bei 230–420 × Einlass.
  - Einfache Potentialströmung (ohne d²) reichte nicht: Sie schickte die Strömung durch die Passungsspalte.
- **Passungsspalt:** Ein Spalt zwischen zwei CAD-Körpern (Sprinkler: 0,09 mm zwischen Einsatz und Winkelkörper) wird
  gemeldet und bekommt keine Schichten. Durchfluss vernachlässigbar.
- **Größenklassen:** h_k = h_Wand / 2^k (k = 0…4) aus Spalt / 8 Zellen, je Klasse ein Distance-/Threshold-Feld.
  - Die Krümmungsverfeinerung ist bei Durchströmung mit Spalten aus.
  - Sprinkler grob: 786 k Zellen ohne Schichten.

## Wandschichten

- Bezugsgeschwindigkeit für die erste Zellhöhe = höchste Öffnungsgeschwindigkeit (Q/A), nicht mehr nur die des
  Einlasses. Mit `FlowSettings.v_wall` lässt sie sich vorgeben (Empfehlung nach y⁺).
- Je Knoten skaliert der Schichtstapel mit der Größenklasse.
- An Wänden ohne Schichten laufen die Schichten auf null aus.
- Ungültige Zellen in einer Zwischenschicht werden örtlich ausgedünnt (bis 12 Versuche) statt abzubrechen.
- In den engsten Spalten schneiden sich die Schichtoberflächen an kleinen Rundungen (Sprinkler: Schlitzenden,
  r = 0,2 mm). Rückfallstufen:
  1. Schichten überall.
  2. Keine Schichten auf den Flächen der Klassen ≥ 2, mit Warnung.
  3. Ganz ohne Schichten.
- Sprinkler grob: Stufe 2, 917 k Zellen, 14 Schichten.
- **gmsh-Falle:** Die Python-API läuft mit `General.AbortOnError=2`. Scheitert HXT als Ausnahme, vernetzt gmsh im
  selben Prozess danach nichts mehr (auch kein Würfel). Um `generate(3)` herum gilt deshalb `AbortOnError=1`.

## Empfehlungen (`cfd/advice.py`)

Regeln aus Studie, Gebiet, Netz und Ergebnis. Anzeige in der Karte Strömung, sortiert Warnung → Tipp → Info → ok.
„Empfehlungen übernehmen (n)“ setzt alle Vorschläge mit Wert auf einmal. Dazu kommen „Allgemeine Hinweise“ zum
Aufklappen.

| Regel | Vorschlag |
|---|---|
| kein Einlass | Warnung |
| kein Auslass | Austritt ins Freie |
| Austritt ins Freie bei Fluidraum = Fluidkörper | Hohlraum im Bauteil |
| laminar bei Re > 2300 (Einlass oder engste Öffnung) | automatisch bzw. SST |
| Verengung zum Auslass (A_ein/A_aus) | Hinweis ζ an der engsten Öffnung, ab 10:1 Strahl ins Freie |
| turbulent ohne Wandschichten | Schichten ein |
| Iterationen | laminar 800, SST 2000, Strahl ins Freie 3000 |
| engster durchströmter Spalt | Zellen über dem Spalt, unter 5 → nächste Netzstufe |
| Baugruppe, Passungsspalt | Info |
| Mach > 0,3 bei Gas | Warnung |
| nach dem Rechnen: nicht konvergiert | Iterationen × 1,5 |
| y⁺ > 5 | Schichten für v_max (`v_wall`) |
| Massenbilanz > 2 % | feineres Netz |
| sonst | „plausibel“ |

## Verlustbeiwert an der engsten Öffnung

- ζ bezog sich bisher nur auf die Einlassgeschwindigkeit.
- Bei Düsen kommt zusätzlich ζ_eng = Δp_tot / (½ ρ v_eng²), wenn die schnellste Öffnung schneller als 1,05 × Einlass
  ist. Der Umgebungsrand zählt nicht.

## Tests

- `cfd_advice_test.py` (neu, ohne Rechnen): alle Regeln, Übernehmen, ζ_eng, K-Faktor, Strahl.
- `cfd_run_test.py duese` (Gebiet und Netz Ø20 → Ø8) und `duese_frei` (Strahl ins Freie, SST): Massenbilanz,
  A_eff / A_Mund, K-Faktor.

## Beispiel Sprinkler (Stand: rechnet nicht verlässlich)

Netz grob, 917 k Zellen, 14 Schichten (ohne Schichten in den 51 engsten Schlitzflächen). Wasser 2 l/min, SST.

| Variante | Iterationen | v_max | Durchfluss im Einsatz (Soll 2 l/min) | Residuum |
|---|---|---|---|---|
| Druckauslass am Umgebungsrand | ~150 | 10⁸ m/s | – | divergiert |
| Druckauslass, CFL max. 50 | ~300 | – | – | divergiert |
| Fernfeld, zweistufig (Venkatakrishnan) | 3000 (31 min) | 14,7 m/s | 3,2–3,5 l/min | steht ab ~900 bei 10⁻⁵·³⁵ |
| Fernfeld, nur Barth-Jespersen | 1500 | 2,0 m/s | 2,44–2,54 l/min | steht ab ~250 |
| Fernfeld, 1. Ordnung | 1500 | 0,9 m/s | 1,52–1,84 l/min | steht ab ~250 |
| Fernfeld, Barth-Jespersen + ILU, 40 lineare It. | 800 | 2,0 m/s | 2,44–2,54 l/min | steht ab ~200 |

Durchfluss gemessen auf Schnitten 1 und 6 mm hinter dem Einlass (VTK-Schnitt, Integration der Normalgeschwindigkeit).
Am Einlass selbst sagen die Knotenwerte wenig: SU2 setzt die Geschwindigkeit dort nur schwach über den Fluss.

Folgerung: Am Schema und am linearen Löser liegt es nicht. Der große Umgebungsraum (114 mm um einen 0,5-mm-Schlitz,
Zellgrößen 0,09 → 6,8 mm, Ansaugen über den ganzen Rand) ist das Problem. SimCraft markiert das Ergebnis selbst als
„unbrauchbar“ (Massenbilanz 66 %), die Empfehlungen schlagen mehr Iterationen, ein feineres Netz und Wandschichten für
14,7 m/s vor.

Nächste Ansätze:
1. Bernoulli-Abschätzung Δp = ½ρ (Q / (C_d · A_Schlitz))² als schneller K-Faktor und Prüfwert.
2. Kleiner Umgebungsraum nur wenige Millimeter um den Austritt.
