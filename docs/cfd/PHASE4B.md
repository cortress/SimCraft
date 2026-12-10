# Phase 4b: Turbulente Strömung robust (2026-12-10)

Ziel: Der Rohrbogen mit SST (Wasser 10 l/min, Re ≈ 10 600) konvergierte nicht ([PHASE4.md](PHASE4.md#turbulente-durchströmung-mit-umlenkung-offen)).

## Ursache

Das Residuum war gar nicht das Problem. Das Feld war unphysikalisch:

- Durch den Auslass floss das 5-Fache des Einlasses.
- In der Auslass-Verlängerung lagen 6 m/s statt 0,7 m/s.
- Das Residuum fiel trotzdem auf 10⁻⁴·⁹.

Auslöser ist die Rekonstruktion 2. Ordnung mit dem Venkatakrishnan-Begrenzer (Koeffizient 20) an den sehr flachen
Wandzellen. Sie läuft aus dem homogenen Anfangsfeld in eine falsche Lösung.

Varianten am groben Netz (Werkzeug: Skript im Scratchpad, je 300 Iterationen, wenn nicht anders angegeben):

| Variante | Massenbilanz | v_max [m/s] | Bemerkung |
|---|---|---|---|
| bisher (Venkatakrishnan 20, adaptive CFL) | +421 % | 6,2 | Residuum gut, Feld falsch |
| feste CFL 5 | +338 % | 44 | |
| Green-Gauss-Gradienten | +1519 % | 306 | |
| Least-Squares (ungewichtet) für die Rekonstruktion | +215 % | 3,1 | |
| Venkatakrishnan 0,05 (stark begrenzend) | +59 % | 1,2 | |
| Barth-Jespersen | +36 % | 1,0 | nach 1000 It.: −2,7 %, 0,69 m/s |
| 1. Ordnung | +22 % | 0,89 | nach 800 It.: −5 %, 0,65 m/s |
| Venkatakrishnan 20 ab der Barth-Lösung (1000 It.) | −1,6 % | 0,70 | Residuum fällt weiter |

Barth-Jespersen startet robust, rechnet aber zu „zäh“. Beim Körper (120 mm, 30 m/s, fester Boden, je 600 Iterationen):

| Variante | c_W | c_A | Residuum |
|---|---|---|---|
| 1. Ordnung | 1,87 | 0,89 | 10⁻⁸·² |
| Barth-Jespersen | 0,55 | 0,89 | 10⁻⁵·¹ |
| Venkatakrishnan 20 | 0,30 | 0,49 | 10⁻²·³ (Ablösung pendelt) |
| Venkatakrishnan 20 ab der Barth-Lösung | 0,27 | 0,46 | 10⁻²·³ |

Die numerische Zähigkeit des strengen Begrenzers verdoppelt den Widerstand. Venkatakrishnan bleibt die genaue Wahl,
braucht aber einen vernünftigen Start.

## Lösung

**Zweistufiger Start für SST** (`run.START_ITERS`, `run._start_stage`):

1. **Stufe 1:** 400 Iterationen mit Barth-Jespersen, ohne Abbruchkriterium.
2. **Stufe 2:** Venkatakrishnan 20 ab der Stufe-1-Lösung (Restart).
   - Das relative Residuenkriterium der Durchströmung wird absolut auf den Anfang von Stufe 1 bezogen. Ein
     relatives Kriterium zählt sonst ab dem Neustart.
   - Der Verlauf beider Stufen wird zusammengefügt (`history_start.csv` + `history.csv`).
   - Kurze Rechnungen (bis 500 Iterationen) laufen ganz mit Barth-Jespersen: robust, aber zäher.
   - „Stopp“ in Stufe 1 wertet den Zwischenstand von Stufe 1 aus.

**Turbulenzgrad am Einlass bei Durchströmung: 5 %** statt 1 %.

- Mit 1 % klang die Turbulenz im geraden Rohr ab etwa 20 D ab, Δp/L sank auf 80 % von Blasius.
- 5 % ist der übliche Wert für Rohrströmungen. Aero bleibt bei 1 % (ruhige Anströmung).

**Mitlaufender Boden als echte bewegte Wand:**

- Bisher war der Boden reibungsfrei angenähert. Jetzt ist er eine haftende Wand, die mit der Anströmung mitläuft
  (SU2 `SURFACE_MOVEMENT= MOVING_WALL`, `MARKER_MOVING`, `SURFACE_TRANSLATION_RATE`).
- Der Boden bekommt Wandschichten wie beim festen Boden.

## Ergebnisse (`src/tests/cfd_run_test.py`)

| Fall | vorher | jetzt |
|---|---|---|
| Rohrbogen 10 l/min, SST, grob | 2000 It. nicht konvergiert, Massenbilanz > 5 % → „unbrauchbar“ | **konvergiert nach 664 It. (123 s)**, Massenbilanz 0,76 %, Volumenstrom 0,89 %, v_max 0,69 m/s, ζ = 0,60 |
| Körper fester Boden, SST, grob | c_W 0,282–0,336 | c_W 0,293 (gemittelt, ±3,4 %, Ablösung pendelt) |
| Gerades Rohr Re 10 600, SST, grob | – | Δp/L (7,5–15 D) gegen Blasius **2,69 %**, Massenbilanz 0,09 % |
| Mitlaufender Boden | reibungsfrei | Bodengeschwindigkeit = 30 m/s (0,00 %) |

**Gerades Rohr gegen Blasius** (λ = 0,3164 Re^−0,25), Ø 20 mm, mit 1 % Turbulenzgrad, Druckgefälle je 50 mm:

| Abschnitt | Δp/L gegen Blasius |
|---|---|
| 50–100 mm | 0,934 (Einlauf) |
| 100–150 mm | 1,036 |
| 150–200 mm | 1,000 |
| 200–250 mm | 0,996 |
| 250–300 mm | 1,002 |
| 300–350 mm | 0,985 |
| ab 350 mm | 0,94 → 0,80 (Turbulenz klingt ab) |

Zwischen 7,5 D und 17,5 D trifft SST Blasius auf unter 1,5 %; danach klingt die Turbulenz bei 1 % Turbulenzgrad ab.
Mit 5 % (jetzt Vorgabe für Durchströmung) liegt Δp/L zwischen 150 und 300 mm 2,69 % unter Blasius. Das Residuum
erreicht in 1500 Iterationen das Ziel nicht ganz (Rohr 400 mm, 116 000 Knoten, 496 s); Δp und Durchfluss stehen.

## Testfall

`cfd_run_test.py rohr_turb`: Rohr Ø 20 × 400 mm, 10 l/min Wasser, Netz grob, 1500 Iterationen. Gemessen wird Δp
zwischen 150 und 300 mm, die Toleranz ist 8 %. Blasius ist eine Messkorrelation mit ±3 % Streuung; SST trifft glatte
Rohre typisch auf 5 %.

## Offen

- Turbulente Validierung mit genauer Referenz (ebene Platte, NACA 0012 aus NASA TMR) → mit Phase 6.
- Stumpfe Körper: Die stationäre Rechnung pendelt hinter der Ablösung. Die Kräfte werden gemittelt; genauer wird es
  erst instationär (Phase 10).
