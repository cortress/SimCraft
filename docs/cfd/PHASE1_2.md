# Strömung – Rechenzeit, Phase 1 (Datenmodell) und Phase 2 (Strömungsgebiet)

Stand: 2026-12-09 · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md) · vorher: [PHASE0.md](PHASE0.md)

## 1. Rechenzeit SU2

Messfall: Kugel Re 100, Viertelmodell, ca. 73 000 Knoten (`cache/cfd_validate/kugel_hs0.0125_hw0.04`),
16 logische Prozessoren. Skript: `src/tests/cfd_bench.py` (Varianten im Dict `VARIANTS`).

| Variante | Threads | Zeit | Iterationen | ms/Iteration | c_W |
|---|---|---|---|---|---|
| FGMRES + ILU (bisherige Vorgabe) | 8 | 68,8 s | 131 | 525 | 1,07505 |
| FGMRES + ILU | 16 | 113,0 s | 329 | 343 | 1,07505 |
| FGMRES + ILU | 4 | 78,6 s | 85 | 925 | 1,07505 |
| **FGMRES + LU_SGS (neue Vorgabe)** | 8 | **48,5 s** | 144 | 337 | 1,07505 |
| FGMRES + Jacobi | 8 | 313,4 s | 1766 | 177 | 1,07505 |
| ILU, 5 lineare Iterationen | 8 | 351,6 s | 842 | 418 | 1,07505 |

**Ergebnis:** c_W ist in allen Varianten identisch (gleiches Konvergenzkriterium). Übernommen in `su2.py`:
- Vorkonditionierer **LU_SGS** statt ILU (−30 % Zeit).
- Thread-Vorgabe **logische Kerne / 2** (= physische Kerne). Mit 16 Threads braucht ILU mehr Iterationen
  (OpenMP-Aufteilung schwächt den Vorkonditionierer) und ist insgesamt langsamer.
- Gesamt seit Phase 0: alte Einstellung (CFL 10, ILU 20 It. bei 10⁻⁶) → jetzt ca. **5× schneller**.

Nachprüfung mit neuer Vorgabe: Rohr (mit Regelung) Δp 1,50 %, u_max 0,63 %; Kugel c_W 1,10 % – unverändert.

**Nicht mehr gemessen (Messreihe für den PC-Wechsel abgebrochen):** Mehrgitter `mg2`/`mg3`, CFL 10⁴, Abbruch
nach Cauchy-Kriterium auf c_W (`cauchy`, `cauchy_mg2`, `cauchy_lusgs…`) und relativer Residuenabfall (`rel4_…`).
Vor allem das Cauchy-Kriterium verspricht viel: Bei Kugel und Zylinder steht c_W nach einem Bruchteil der
Iterationen auf 4 Stellen fest, gerechnet wird aber bis rms[P] < 10⁻¹¹. Fortsetzen mit
`..\_tools\python\python.exe tests\cfd_bench.py mg2 mg3 cfl1e4 cauchy_lusgs rel4_lusgs` (bereits gemessene
Ordner in `cache/cfd_bench` werden neu gerechnet).

## 2. Phase 1 – Datenmodell

**Studienarten** (`simcraft/model.py`): `AERO` „Aerodynamik (Umströmung)“ und `FLUID` „Strömung (Durchströmung)“,
`FLOW_KINDS`, `Study.is_flow`. Neue Studien im Menüband *Studie › Neue Studie › Aero / Strömung* und im „+“-Menü.

**Fluid-Bibliothek** (`simcraft/fluids.py`, SI-Einheiten wie SU2):

| Fluid | ρ [kg/m³] | μ [Pa·s] | c_p [J/(kg·K)] | k [W/(m·K)] | c [m/s] |
|---|---|---|---|---|---|
| Luft 20 °C | 1,204 | 1,813·10⁻⁵ | 1005 | 0,0257 | 343,2 |
| Luft 40 °C | 1,127 | 1,907·10⁻⁵ | 1007 | 0,0271 | 355,3 |
| Wasser 20 °C | 998,2 | 1,002·10⁻³ | 4184 | 0,598 | 1482 |
| Wasser 60 °C | 983,2 | 0,467·10⁻³ | 4185 | 0,651 | 1551 |
| Wasser-Glykol 50 % 20 °C | 1071 | 3,9·10⁻³ | 3300 | 0,38 | 1600 |
| Hydrauliköl HLP 46 (40 °C) | 862 | 0,0397 | 1900 | 0,13 | 1400 |
| Hydrauliköl HLP 46 (20 °C) | 875 | 0,112 | 1850 | 0,13 | 1450 |

Neue Aero-Studien starten mit Luft 20 °C, Fluid-Studien mit Wasser 20 °C.

**Randbedingungen** (Flächen anklicken, Menüband *Lasten & Lager › Strömung*):

| Typ | Studien | Werte |
|---|---|---|
| Einlass | Fluid | Vorgabe Geschwindigkeit [m/s], Volumenstrom [l/min] oder Massenstrom [kg/s] (`BC.flow_spec`, `BC.value`) |
| Auslass (Druck) | Fluid | statischer Überdruck [Pa], meist 0 |
| Wand reibungsfrei | Aero, Fluid | – |
| Symmetrieebene | Aero, Fluid | – (Halbmodell) |

Alle übrigen Bauteilflächen sind haftende Wände. Bei Aero ergeben sich Einlass, Auslass und Kanalwände aus dem Windkanal.

**Strömungseinstellungen** (`model.FlowSettings`, Karte *Strömung* im linken Panel): Fluid, Anströmgeschwindigkeit,
Richtung (±X/±Y/±Z), Boden (kein / fest / mitlaufend), Vorlauf/Nachlauf/seitlicher Abstand in Bauteillängen L
(Vorgabe 3 / 8 / 3), Fluidraum (Hohlraum oder Bauteil = Fluid), Strömungsart (automatisch / laminar / turbulent SST),
Iterationen. Gespeichert in der `.simcraft`-Datei (`Study.to_json` → `"flow"`), ältere Projekte ohne `"flow"` laden
unverändert.

**Kennzahlen** live in der Karte: Reynoldszahl (Aero: Bauteillänge, Fluid: Kreis-Ø der Einlassfläche aus dem
Gebiet) und Machzahl für Gase mit Warnung über 0,3. „Automatisch“ wählt laminar unter Re 1000 (Aero) bzw. 2300 (Fluid),
sonst SST – das ist ein Faustwert und wird in Phase 6 (Bewertung) verfeinert.

**Volumenstrom-Regelung** (`cfd/su2.py: regulate_inflow`): rechnen, Q je Einlass über die Randdreiecke integrieren
(`flow_rate`, Knotenwerte linear), Einlassgeschwindigkeit mit Q_soll/Q_ist skalieren, mit Restart weiterrechnen bis
±0,5 %. **Geprüft** (`cfd_validate.py rohr`): Nach der Regelung fließen 99,18 % des Sollwerts durch den Rohrquerschnitt
(Einlassgeschwindigkeit 1,052 × u_m, 83 s), Δp zum Soll-Volumenstrom 0,66 % Abweichung. Die verbleibenden 0,8 %
entstehen, weil die Regelung den Durchfluss *am Einlassrand* misst, der Test aber *im Rohr* – am Rand liegen die
haftenden Randknoten. Liegt unter 2 %, kann in Phase 4 verfeinert werden (Messung auf einem Schnitt kurz hinter
dem Einlass).

## 3. Phase 2 – Strömungsgebiet (`simcraft/cfd/domain.py`)

Menüband *Studie › Berechnen › Gebiet* (oder *Rechnen*, das vorerst nur das Gebiet erzeugt). Läuft im Hintergrund in
einem eigenen gmsh-Modell; das Bauteil-Modell bleibt unverändert. Ergebnis: `domain.brep` (mm) + `domain.json` in
`%LOCALAPPDATA%\SimCraft\cfd\<pid>_<studie>`, Ränder als benannte Gruppen (= spätere SU2-Marker).

**Aero – virtueller Windkanal:** Quader um das Bauteil, Bauteil ausgeschnitten. Gruppen `inlet`, `outlet`, `far`
(Seiten und oben, später reibungsfrei), `ground` (bei Boden: Unterseite des Kanals = Bauteil-Unterseite), `wall`
(Bauteil), `slip_wall_<i>` / `symmetry_<i>` für entsprechend markierte Bauteilflächen. Zusätzlich die Stirnfläche
quer zur Strömung (Rasterung der Silhouette, 400 × 400) als Bezugsfläche für c_W.

**Fluid – Hohlraum mit Deckeln:** Für jede als Einlass/Auslass angeklickte ebene Stirnfläche wird aus ihrer größten
inneren Kontur ein Deckel erzeugt (Ringfläche am Rohrende → Kreisscheibe). Dann: Hüllquader − Bauteil, mit den Deckeln
fragmentiert; Fluidraum = alle Teilvolumen, die den Hüllquader nicht berühren. Fehlt ein Deckel, gibt es keinen
geschlossenen Innenraum → klare Fehlermeldung.

**Fluid – Bauteil ist der Fluidkörper:** Das Volumenmodell selbst ist das Fluid (wenn im CAD der Innenraum modelliert
wurde). Einlass/Auslass sind dann direkt die angeklickten Flächen.

Gebietsflächen werden nach dem Wiedereinlesen der BREP geometrisch eingeteilt (Kanalebenen, Deckel-Schwerpunkt,
Abgleich Schwerpunkt + Fläche mit den CAD-Flächen → `face_origin`).

**Anzeige:** Fluid – Bauteil halbtransparent, Fluidraum blau, Einlass/Auslass farbig. Aero – Kanal als zarte Hülle
mit Kanten, Einlass blau, Auslass rot, Boden, Pfeil der Anströmung mit Geschwindigkeit. Ändern sich Einstellungen, die
das Gebiet betreffen, steht „⚠ Einstellungen geändert – Gebiet neu erzeugen“.

**Tests:** `src/tests/cfd_domain_test.py` (Geometrie) und `src/tests/gui_flow_smoke.py` (Oberfläche).

| Prüfung | Ergebnis |
|---|---|
| Rohrbogen Hohlraum: Fluidvolumen = π R_i² · Rohrlänge (57 438 mm³) | 0,00 % |
| Rohrbogen Bauteil als Fluid: Volumen = Bauteilvolumen | 0,00 % |
| Körper +X mit Boden: Stirnfläche 50·40 − (4−π)·8² | 0,03 % |
| Körper −Y: Stirnfläche 120·40 − (4−π)·8² | 0,24 % |
| Kanallänge, Bodenhöhe, Lage Ein-/Auslass | exakt |
| Fluidvolumen + Bauteilvolumen = Kanalvolumen | 0,00 % |
| GUI: Reynoldszahl Rohrbogen 10 l/min Wasser (Re ≈ 10 570) | < 1 % |

**Beispielteile** (`build/make_flow_samples.py`): `samples/rohrbogen.step` (Rohr 24/20 mm, 90°-Bogen R 40),
`samples/koerper.step` (abgerundeter Quader 120 × 50 × 40 mm, 10 mm Bodenfreiheit).

## 4. Grenzen / offen

- Strömungsrichtung nur entlang der Achsen (±X/±Y/±Z); schräge Anströmung (Anstellwinkel) später.
- Deckel nur für ebene Stirnflächen mit innerer Kontur; nimmt die größte innere Kontur (bei Flanschen mit Bohrungen
  also die Hauptbohrung).
- Mitlaufender Boden ist im Modell, wirkt aber erst mit dem Rechnen (Phase 4).
- Vernetzung (Phase 3) und Rechnen in der Oberfläche (Phase 4) fehlen noch – *Rechnen* erzeugt bei Strömungsstudien
  vorerst nur das Gebiet.
