# Strömung – Phase 3 (Vernetzung)

Stand: 2026-12-09 · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md) · vorher: [PHASE1_2.md](PHASE1_2.md)

## Ergebnis

Das Strömungsgebiet aus Phase 2 wird automatisch vernetzt. Im Kern liegen Tetraeder, an allen haftenden Wänden
Prismenschichten mit einer ersten Zellhöhe für y⁺ ≈ 1. Es gibt drei Netzstufen. Das Netz geht ohne Nacharbeit
als `.su2` an SU2.

- Modul `src/simcraft/cfd/mesh.py`, Aufruf `mesh.build(dom, study, out_dir, level, layers=True)` → `FlowMesh`
  (gespeichert als `mesh.json`, Netz `mesh.su2`, Anzeige `mesh_view.npz`).
- Oberfläche: In Strömungsstudien erzeugt *Vernetzen* das Strömungsnetz (das Gebiet vorher, falls nötig).
  *Rechnen* erzeugt Gebiet und Netz; das Rechnen selbst folgt in Phase 4. Die Karte *Strömung* hat jetzt:
  - die Auswahl *Netz* (grob/mittel/fein);
  - *Wandschichten (Prismen)*;
  - *Netz anzeigen (Schnitt)*;
  - eine Netzzusammenfassung (Knoten, Zellen, Schichten, erste Zellhöhe, y⁺). Nach geänderten Einstellungen
    erscheint dort „neu vernetzen“.
- Die 3D-Ansicht zeigt einen Schnitt durch die Bauteilmitte:
  - Prismen grün, Auslauf der Schichten (Pyramiden) orange, Tetraeder grau;
  - die Wand halbtransparent.
- Tests:
  - `src/tests/cfd_mesh_test.py [grob|mittel|fein] [--su2]`: y⁺-Rechner, Rohrbogen, Körper mit Boden;
  - `cfd_validate.py rohr_netz=… kugel_netz=…`: Validierung über die ganze Produktkette;
  - `gui_flow_smoke.py`: Vernetzen in der Oberfläche.

## Verfahren

**Größen** (`mesh_sizes`). L ist die Bezugslänge des Gebiets, f der Faktor der Netzstufe
(grob 1,6 · mittel 1,0 · fein 0,65).

| | Wand | außen | Nachlauf |
|---|---|---|---|
| Aero | L/50 · f | L/3 · f | L/15 · f (Kasten: Körper ±0,25 L, 2 L stromab) |
| Fluid | min(D_h/12, L/30) · f | 3 × Wand | – |

- Die Größen gehen über gmsh-Felder (Distance/Threshold, Box, Min) und die Krümmungsverfeinerung (20 Elemente je 2π).
- **Fluid:** Bis 0,5 D_h Wandabstand bleibt die Wandgröße erhalten, so wird auch die Rohrmitte fein. Vorher wurde
  das Netz zur Mitte hin gröber, und „fein“ war dort nicht feiner als „grob“; Δp wurde dadurch bei feinerem Netz
  schlechter (−2,6 %).

**Wandschichten** (eigene Erzeugung; gmsh `extrudeBoundaryLayer` scheitert an Zylindernähten).

- **Gesamtdicke und Schichtzahl** (`layer_spec`):
  - Die oberste Schicht ist ≈ 0,4 × Wandgröße, damit der Übergang zu den Tetraedern stimmt.
  - Turbulent: erste Zellhöhe aus y⁺ = 1 mit c_f = 0,026 Re^−1/7 (Platte, Aero) bzw. 0,079 Re^−1/4
    (Blasius, Rohr); Wachstum 1,2; höchstens 30 Schichten.
  - Laminar: 6 Schichten, Wachstum 1,25.
- **Richtung:** winkelgewichtete Knotennormalen. An Kanten zu Öffnungen und zum Boden wird die Normale in deren
  Ebene projiziert. Die Nachbarflächen werden dabei in ihrer Ebene mitgezogen (Band-Morph), damit Einlass, Auslass
  und Boden eben bleiben.
- **Platz:** Ein exakter Strahltest gegen alle Randdreiecke ergibt den freien Abstand je Knoten.
  - Die Dicke ist höchstens 0,2 × Abstand; die Dicke wird geglättet (Steigung ≤ 0,5).
  - Wo kein Platz ist (Spalte, Berührstellen wie Körper auf Boden), **laufen die Schichten aus** (Dicke 0). Dort
    entstehen Pyramiden und Tetraeder statt Prismen.
  - Es gibt keinen Abbruch, solange mindestens die Hälfte der Wand Schichten hat; sonst fällt das Netz mit Warnung
    auf reine Tetraeder zurück.
- **Kern:** Die Oberseite der Schichten ist eine diskrete Fläche. Zusammen mit den übrigen Rändern ergibt sie das
  Kernvolumen, das HXT mit Tetraedern füllt.
- **Prüfung:** alle Teil-Tetraeder positiv, Netzvolumen = Gebietsvolumen (Warnung ab 2 %).
- **SU2-Randmarker:** Die Normalen zeigen ins Fluid; SU2 meldet keine Umorientierung.

## Validierung über die Produktkette

STEP → Gebiet (Phase 2) → Netz (Phase 3) → SU2. Konvergenz: relativer Residuenabfall 10⁻⁶.

**Rohr laminar** (Ø 10 mm, L = 100 mm, Re 50, Volumenstrom geregelt):

| Netz | Knoten | Δp | u_max | Δp aus u_max |
|---|---|---|---|---|
| grob | 15 000 | 1,26 % | 0,82 % | 0,43 % |
| mittel | 41 000 | 0,99 % | 0,31 % | 0,68 % |
| fein | 105 700 | 0,51 % | 0,07 % | 0,44 % |

Alle Werte liegen unter 2 % und werden mit feinerem Netz kleiner. Zum Vergleich: In Phase 0 brauchte das reine
Tetraedernetz 131 800 Knoten für < 2 %.

**Kugel Re 100** (D = 100 mm, Vollmodell, Fernfeld als Symmetrie, Referenz c_W = 1,087):

| Netz | Knoten | Zellen | c_W | Abw. | SU2 |
|---|---|---|---|---|---|
| grob | 96 700 | 451 000 | 1,0612 | 2,37 % ✗ | 24 s |
| mittel | 340 400 | 1 744 000 | 1,0714 | 1,44 % ✓ | 102 s |
| fein | 1 121 900 | 6 122 000 | 1,0825 | 0,41 % ✓ | 361 s |

- Die Stirnfläche aus dem Gebiet stimmt auf 0,05 %.
- „Grob“ ist die Stufe zum Ausprobieren und darf über 2 % liegen. Der Nachweis < 2 % gilt ab „mittel“; in
  Phase 6 kommt dazu die Netzstudie (Richardson) in jeder Rechnung.

**Netztests** (`cfd_mesh_test.py grob --su2`):

| Fall | Knoten | Schichten | Volumen |
|---|---|---|---|
| Rohrbogen 10 l/min Wasser | 43 300 | 21 ab 30 µm (Re 10 570, turbulent erkannt) | 0,88 % |
| Körper 120 mm auf festem Boden, 30 m/s | 81 400 | 29 ab 10,7 µm | 0,00 % |

- Beim Körper laufen die Schichten an der Bodenberührung aus (keilförmiger Spalt, ≈ 15 % der Wandknoten).
- SU2 liest beide Netze und rechnet.

Rechenzeit der Vernetzung: 1–10 s bis 340 000 Knoten.

## Entscheidungen

- **Eigene Prismenschichten statt gmsh-Extrusion oder snappyHexMesh.** Sie sind robust an Nähten, Öffnungen und
  Berührstellen, und es kommt kein Fremdprogramm dazu.
- **Auslaufende Schichten statt Abbruch.** Spalte und Berührstellen kommen in echten Teilen ständig vor. Mit dem
  Auslauf ist das Netz dort etwas gröber, und alles andere behält die Schichten.
- **Der Boden bekommt keine Schichten** (nur „wall“ = Bauteil). Beim festen Boden ist die Grenzschicht am Boden für
  c_W meist zweitrangig. Für den mitlaufenden Boden ist sie unnötig.
  *Korrigiert in Phase 4:* Mit SST ist das falsch. Ohne Schichten verstopft die Bodengrenzschicht den Kanal.
  Ein fester Boden bekommt deshalb jetzt Schichten ([PHASE4.md](PHASE4.md)).

## Offen

- ~~Bodenschichten für „fester Boden“~~ (Phase 4). Schichten an reibungsfreien Wänden sind nicht nötig.
- Phase 2 legt den Boden genau an die Körperunterseite. Dadurch entsteht ein Spitzwinkel; mit einem kleinen Abstand
  (z. B. 1 % L) könnten die Schichten dort durchlaufen.
- Netzgröße bei großen Aero-Modellen: Zellzahl und Rechenzeit vor dem Start anzeigen (Phase 4).
- Weiterhin nicht gemessen: Cauchy-Abbruch auf c_W und Mehrgitter (siehe [PHASE1_2.md](PHASE1_2.md#1-rechenzeit-su2)).
  Das ist wichtig für Phase 4, weil das mittlere Kugelnetz 102 s braucht.
