# SimCraft – portable FEM-Simulation

[![Tests](https://github.com/cortress/SimCraft/actions/workflows/tests.yml/badge.svg)](https://github.com/cortress/SimCraft/actions/workflows/tests.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

Finite-Elemente- und Strömungssimulation für Windows, **ohne Installation**: ZIP von den
[Releases](https://github.com/cortress/SimCraft/releases) entpacken und `SimCraft.exe` starten.
Voraussetzung: Windows 10/11 64 Bit, Prozessor mit AVX2 (Intel ab 2013, AMD ab 2015).
Oberfläche auf **Deutsch und Englisch** (Datei › Einstellungen › Sprache).

> **English:** SimCraft is a portable FEM and CFD tool for Windows – unzip a
> [release](https://github.com/cortress/SimCraft/releases) and run `SimCraft.exe`. Linear statics, modal and steady
> thermal analysis, large deformation, bolts and welds, a 3D-printing (FDM) material model with G-code import, and
> internal/external flow (SU2; OpenFOAM as optional add-on for nozzles and sprinklers). Results come with a plain-language assessment and a PDF report. The user interface is
> available in German and English (File › Settings › Language). Free software under the GPL-3.0 –
> **contributions are welcome**: see [CONTRIBUTING.md](CONTRIBUTING.md), [TODO.md](TODO.md) and
> [known issues](docs/KNOWN_ISSUES.md). AI agents: [AGENTS.md](AGENTS.md).

## Was es kann

| Bereich | Umfang |
|---|---|
| Analysen | Linear-statisch · Modalanalyse (Eigenfrequenzen, effektive Massen) · stationäre Thermik · Wärmespannung (Temperaturfeld aus Thermik → Statik) |
| Import | STEP (`.step/.stp`), IGES, BREP · **STL** (ASCII/binär, Maße in mm; Flächen nach Knickwinkel) · **SolidCraft `.sc`** (automatisch über `solidcraft-cli`) · SolidWorks: als STEP exportieren |
| Elemente | Quadratische Tetraeder (Tet10), gekrümmte Kanten folgen der CAD-Fläche |
| Lasten / RB | Feste Einspannung, Lager je Richtung (auch vorgegebene Verschiebung), Kraft, Druck, Schwerkraft, Wärmedehnung, Temperatur, Wärmestromdichte, Wärmeleistung, Konvektion, Volumen-Wärmequelle |
| Ergebnisse | Verschiebung, Von-Mises, Hauptspannungen, Spannungskomponenten, Sicherheitsfaktor, Reaktionskräfte, Temperatur, Wärmestrom, Energiebilanz; Animation; Export VTU (ParaView) und CSV |
| Strömung | Durch- und Umströmung mit SU2 (eingebaut); Düsen und Sprinkler mit Austritt ins Freie mit **OpenFOAM** als Zusatzpaket – lädt SimCraft erst bei Bedarf (Datei › Einstellungen › Zusatzpakete, 50 MB) |
| Mehrkern | Vernetzung (gmsh HXT), Elementmatrizen (Numba), Löser (Intel MKL PARDISO) laufen parallel auf allen Kernen |

## Kräfte, Schrauben und Schweißnähte

**Kraft:** *Angriff* an Flächen (gleichmäßig verteilt) oder *an einem Punkt*: Punkt im 3D-Fenster anklicken, die Kraft
wird auf die Oberfläche im Einflussradius verteilt. *Richtung* als Komponenten X/Y/Z, als Betrag + Richtungsvektor oder
senkrecht zur Fläche. Ein Pfeil im Modell zeigt Angriffspunkt und Richtung.

**Schraube** (M2 … M20, Festigkeitsklassen 4.6, 5.6, 8.8, 10.9, 12.9, A2-70, A4-80):
1. *Hinzufügen › Schraube*, Seite *Kopfseite* wählen und die Bohrungswand oder Auflagefläche unter dem Kopf anklicken.
2. *Mutterseite* wählen und die Bohrung/das Gewinde im anderen Teil bzw. die Auflage der Mutter anklicken.
3. Optional *Vorspannung* (Vorgabe 70 % von R_p0,2 · A_s).

Die Schraube ist ein Balken (Spannungsquerschnitt A_s), verteilend an die Flächen gekoppelt. Ergebnis je Schraube:
Längs- und Querkraft, Biege- und Torsionsmoment, Vergleichsspannung σ_v = √(σ² + 3τ²) und Sicherheitsfaktor gegen R_p0,2.

**Schweißnaht** zwischen zwei Körpern, die sich im CAD flächig berühren (Mehrkörper-STEP): Nahtart (Kehlnaht oder
durchgeschweißte Stumpfnaht), a-Maß, Nahtlänge (Vorgabe: Umfang der Kontaktfläche) und Grundwerkstoff (S235 … S460,
Edelstahl, Aluminium). Nachweis nach EN 1993-1-8, vereinfachtes Verfahren: σ_w ≤ f_u / (√3 · β_w · γ_M2).

**Grenzen:** Kein Kontakt. Teile, die sich im CAD berühren, werden fest miteinander verbunden (verklebt). Schrauben
wirken daher vor allem zwischen getrennten Teilen (Spalt) oder Körpern ohne gemeinsame Fläche. Reibschluss und
Abheben werden nicht abgebildet.

Beispiel: `samples\winkel_verschraubt.step` (Fuß, Platte mit zwei Bohrungen, angeschweißte Rippe).

## 3D-Druck und Layerhaftung

Werkstoffe **PLA, PETG, PLA-CF, PETG-CF, ASA, ABS** (FDM-Richtwerte für massives Material). Sie sind
transversal isotrop: in der Layer-Ebene gilt E, quer dazu das kleinere E_z.

- **Druckrichtung** (X/Y/Z im CAD-Koordinatensystem) unter *Werkstoff* wählen; ein grüner Pfeil zeigt sie im Modell.
- **Druckeinstellungen** wie im Slicer: Wandstärke, Fülldichte, Füllmuster, Deck-/Bodenlagen, Schichthöhe. Wände,
  Deck- und Bodenlagen rechnen massiv, der Kern mit der Füllung. Die Zusammenfassung zeigt den Anteil Hülle/Füllung
  und die gedruckte Masse. Die Füllung ist mit Richtwerten je Muster gerechnet (Gyroid ≈ ρ^1,6, Gitter/Dreiecke in
  der Ebene ≈ 0,4·ρ bzw. ρ/3, quer ρ) – echte Füllungen streuen; Hülle und Wände sind meist maßgebend.
- **Automatische Updates:** Beim Start sucht SimCraft nach einer neuen Version, lädt sie im Hintergrund und
  installiert sie beim Neustart (Datei › Beim Start automatisch aktualisieren).
- **Große Verformung** (Statik, Häkchen): für weiche oder dünne Teile wie Clips und Schnapphaken; die Last wird in
  Stufen aufgebracht und folgt der Drehung des Teils.
- **G-Code laden** (PrusaSlicer, OrcaSlicer, Bambu Studio auch als `.gcode.3mf`, Cura): Dann zählen die echten Bahnen,
  also Wände, Lagen und die örtliche Fülldichte. SimCraft sucht Druckrichtung und Lage des Teils im Drucker selbst; die Zusammenfassung zeigt, wie gut der
  G-Code zum Modell passt („G-Code-Lage“, Abstand ≈ halbe Linienbreite = passt). Ergebnisfelder *3D-Druck: Hüllanteil*
  und *Fülldichte* zeigen, wo Wand und Füllung liegen. Im Slicer müssen die Bahn-Kommentare an sein (Standard).
- Ergebnisse: *Layer: Normalspannung (quer)*, *Layer: Schubspannung*, *Layer: Sicherheitsfaktor*, *Sicherheitsfaktor gesamt*
  (Minimum aus Layerhaftung und Festigkeit in der Layer-Ebene, rot = kritisch).
- Kriterium: (σ⊥/R_z)² + (τ/T_z)² = 1 bei Versagen; Druck quer zu den Layern zählt nicht.
- Die Zusammenfassung schätzt den Layer-Sicherheitsfaktor auch für die anderen beiden Druckrichtungen und empfiehlt ggf. eine bessere.
- Die Kennwerte schwanken stark mit Drucker, Temperatur, Kühlung und Trocknung. Für verlässliche Ergebnisse eigene Zugproben (liegend und stehend gedruckt) messen und die Werte im Werkstoff-Feld eintragen.

## Bewertung, Animation und PDF-Bericht

- **Bewertung** (rechts, Reiter *Bewertung*): Nach dem Rechnen steht in Klartext, ob das Bauteil **versagt**,
  **knapp** hält, **sicher** ist oder **deutlich überdimensioniert**. Grundlage ist der kleinste Sicherheitsfaktor gegen
  die übliche Mindestsicherheit des Werkstoffs (Stahl/Alu 1,5 · Kunststoff 2,0 · Guss und 3D-Druck 2,5), dazu
  Verformung, Schrauben, Nähte, Layerhaftung und Hinweise auf Spannungsspitzen an Einspannungen (Singularitäten).
  Modal: Starrkörpermoden und Nähe zu typischen Erregerfrequenzen. Thermik: Dauergebrauchstemperatur des Werkstoffs.
- **Animation** (Zeitleiste unten): Die Last wächst von 0 bis zur simulierten Last; Verformung, Spannungen und
  Sicherheitsfaktor laufen mit. Den Regler mit der Maus ziehen, um einen Laststand anzuzeigen. Eigenformen (Modal)
  schwingen um die Ruhelage.
- **PDF-Bericht** (*Ergebnisse › PDF-Bericht*): Titelseite mit Urteil, Ausgangslage (Geometrie, Werkstoffe,
  Randbedingungen, einfließende Kräfte und Lagerreaktionen, Modellbild mit Lasten), Von-Mises-Spannung, Verformung und
  Sicherheitsfaktor aus 7 Richtungen (isometrisch, vorne, hinten, links, rechts, oben, unten), Ergebniswerte mit
  Schrauben/Nähten und Fazit mit Annahmen und Grenzen.

## Bedienung

Aufbau wie SolidCraft: Menüband oben (*Studie*, *Lasten & Lager*, *Ergebnisse*, *Ansicht*), links das Studien-Panel,
rechts *Bewertung / Werte / Protokoll*, unten die Zeitleiste.
Hell oder dunkel: *Ansicht › Design* (die Wahl bleibt gespeichert).

1. **CAD öffnen** (Strg+O) – STEP, IGES oder SolidCraft-Datei.
2. **Werkstoff** wählen (Bibliothek oder Werte anpassen; bei mehreren Körpern je Körper).
3. **Flächen anklicken** (grün = ausgewählt) → im Menüband *Lasten & Lager* die Randbedingung wählen. Ist eine Randbedingung in der Liste markiert, ordnet ein Klick Flächen direkt ihr zu bzw. entfernt sie. `Esc` hebt Auswahl auf.
4. **Rechnen** (F5) – vernetzt automatisch, falls nötig. Netzfeinheit unter *Netz*.
5. Ergebnis wählen, Verformung skalieren, Zeitleiste abspielen, ins Modell klicken zeigt den Wert am Knoten.
6. **Leertaste** öffnet die Ansichtsauswahl wie in SolidWorks: ein Würfel mit 26 Blickrichtungen (Flächen, Kanten,
   Ecken) um das Modell, Klick dreht die Ansicht dorthin. `Esc` oder Leertaste schließt sie.
7. Weitere Studien unter *Studie › Neue Studie* (Statik, Modal, Thermik) – sie teilen Geometrie, Netz und Werkstoff.
8. **Speichern** (Strg+S) legt eine **`.simcraft`-Projektdatei** an: Studien, Lasten, Werkstoffe, Netzeinstellungen
   **und das CAD-Modell** in einer Datei – zum Weitergeben genügt sie allein. *Datei › .simcraft-Dateien mit SimCraft
   öffnen* verknüpft den Dateityp (nur für den aktuellen Benutzer, keine Adminrechte). Alte `.femsim`-Projekte lassen
   sich weiter öffnen.

**Einheiten:** mm, N, MPa, kg/m³, °C, W, W/(m·K), W/(m²·K).

**SolidWorks:** Datei › Speichern unter › *STEP AP214*. Das native `.SLDPRT`-Format ist geschlossen und wird nicht gelesen.

**STL:** Das Dreiecksnetz muss geschlossen sein (wasserdicht). Flächen erkennt SimCraft am Knickwinkel (40°); eine
Rundung, die ohne Kante in eine Ebene übergeht, wird mit ihr zu einer Fläche. Maße werden als mm gelesen. Für
Strömungsstudien bitte STEP verwenden.

**SolidCraft:** wird automatisch gefunden (`D:\Programme\solidcraft-*`, `C:\Programme`, `PATH`). Sonst *Datei › Pfad zu SolidCraft festlegen*.

## Genauigkeit (Selbsttest)

`SimCraft.exe --selftest` rechnet einen Kragbalken und schreibt `selftest.txt`:

| Prüfung | SimCraft | Handrechnung | Abw. |
|---|---|---|---|
| Durchbiegung Kragbalken | 0,02432 mm | 0,02455 mm (Timoshenko) | 0,96 % (Einspannung verhindert Querdehnung) |
| Biegespannung bei L/2 | 7,498 MPa | 7,5 MPa | 0,02 % |
| 1. Eigenfrequenz | 836,7 Hz | 835,5 Hz | 0,14 % |
| Freie Wärmedehnung | 0,1200 mm | 0,1200 mm | 0,00 % |
| Wärmeleitung / Konvektion | exakt | exakt | 0,00 % |

Leistung (i9-11900K, 8 Kerne): 1,07 Mio. Freiheitsgrade statisch in ca. 60 s, davon ca. 45 s PARDISO-Faktorisierung.
Beim **allerersten** Start kompiliert SimCraft seine Rechenkerne (≈ 40 s, im Hintergrund); danach liegen sie im Ordner `cache` und sind sofort bereit.

## Grenzen dieser Version

- Keine Plastizität, kein Kontakt zwischen Bauteilen (große Verformung nur elastisch).
- Mehrere Körper werden verschmolzen (verklebt).
- Die Bewertung nutzt Faustwerte für statische Last; Ermüdung und Knicken werden nicht geprüft.
- Lager gelten in globalen X/Y/Z-Richtungen (keine schrägen Gleitlager).
- Spannungen an scharfen Innenkanten und direkt an Einspannungen sind Singularitäten – dort mit feinerem Netz vergleichen.

## Mitmachen

SimCraft ist freie Software und offen für Beiträge – Fehlermeldungen, Vergleichsrechnungen, Übersetzungen, Code.
Einstieg: [CONTRIBUTING.md](CONTRIBUTING.md) · Aufgaben: [TODO.md](TODO.md) · Fehlerliste:
[docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) · KI-Agenten: [AGENTS.md](AGENTS.md) ·
Verhalten: [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · Sicherheitslücken: [SECURITY.md](SECURITY.md).

## Lizenz

GNU General Public License v3.0 oder später ([LICENSE](LICENSE)). Verwendete Open-Source-Komponenten, ihre Lizenzen
und Danksagungen: [LICENSES.md](LICENSES.md) – Zusatzpakete (OpenFOAM, GPL-3.0) dort unter „Optional add-ons“.

## Entwicklung

```
src\simcraft\      Quellcode (geometry, elements, assembly, solver, interpret, report, gui …)
src\tests\         validate.py (Handrechnungen), gui_smoke.py (Oberflächentest), CFD-, STL-, G-Code-, Updater-, Zusatzpaket-Tests
src\simcraft\locale\  Übersetzungen (en.json); build\i18n_check.py findet fehlende
build\setup.ps1    richtet _tools\python auf einem neuen Rechner ein
build\build.ps1    erzeugt dist\SimCraft
build\release.ps1  GitHub-Release mit ZIP
build\make_addon_openfoam.py, release_addon.ps1   Zusatzpaket OpenFOAM bauen und hochladen
_tools\python\     portables Python mit allen Paketen (nicht im Git)
```

Einrichtung, Aufbau, Konventionen und Entscheidungen: [docs/ENTWICKLUNG.md](docs/ENTWICKLUNG.md) ·
Änderungen: [CHANGELOG.md](CHANGELOG.md) · Strömungssimulation (in Arbeit; die Studien Aero/Strömung rechnen schon aus der Oberfläche – Kräfte, c_W, Druckverlust, ζ, Durchfluss,
Druck/Geschwindigkeit auf Schnittebenen, Stromlinien mit wandernden Teilchen, Wandschubspannung und y⁺; laminar
und turbulent mit SST; Düsen und Sprinkler mit Austritt ins Freie, K-Faktor; Empfehlungen zum Übernehmen):
[docs/ROADMAP-CFD.md](docs/ROADMAP-CFD.md)
