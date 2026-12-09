# FEMSim – portable FEM-Simulation

Lineare Finite-Elemente-Analyse für Windows, **ohne Installation**: Ordner `dist\FEMSim` kopieren und `FEMSim.exe` starten.

## Was es kann

| Bereich | Umfang |
|---|---|
| Analysen | Linear-statisch · Modalanalyse (Eigenfrequenzen, effektive Massen) · stationäre Thermik · Wärmespannung (Temperaturfeld aus Thermik → Statik) |
| Import | STEP (`.step/.stp`), IGES, BREP · **SolidCraft `.sc`** (automatisch über `solidcraft-cli`) · SolidWorks: als STEP exportieren |
| Elemente | Quadratische Tetraeder (Tet10), gekrümmte Kanten folgen der CAD-Fläche |
| Lasten / RB | Feste Einspannung, Lager je Richtung (auch vorgegebene Verschiebung), Kraft, Druck, Schwerkraft, Wärmedehnung, Temperatur, Wärmestromdichte, Wärmeleistung, Konvektion, Volumen-Wärmequelle |
| Ergebnisse | Verschiebung, Von-Mises, Hauptspannungen, Spannungskomponenten, Sicherheitsfaktor, Reaktionskräfte, Temperatur, Wärmestrom, Energiebilanz; Animation; Export VTU (ParaView) und CSV |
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

Werkstoffe **PLA, PETG, PLA-CF, PETG-CF, ASA, ABS** (FDM-Richtwerte, 100 % Füllung, 0,2 mm Layer). Sie sind
transversal isotrop: in der Layer-Ebene gilt E, quer dazu das kleinere E_z.

- **Druckrichtung** (X/Y/Z im CAD-Koordinatensystem) unter *Werkstoff* wählen; ein grüner Pfeil zeigt sie im Modell.
- Ergebnisse: *Layer: Normalspannung (quer)*, *Layer: Schubspannung*, *Layer: Sicherheitsfaktor*, *Sicherheitsfaktor gesamt*
  (Minimum aus Layerhaftung und Festigkeit in der Layer-Ebene, rot = kritisch).
- Kriterium: (σ⊥/R_z)² + (τ/T_z)² = 1 bei Versagen; Druck quer zu den Layern zählt nicht.
- Die Zusammenfassung schätzt den Layer-Sicherheitsfaktor auch für die anderen beiden Druckrichtungen und empfiehlt ggf. eine bessere.
- Die Kennwerte schwanken stark mit Drucker, Temperatur, Kühlung und Trocknung. Für verlässliche Ergebnisse eigene Zugproben (liegend und stehend gedruckt) messen und die Werte im Werkstoff-Feld eintragen.

## Bedienung

1. **CAD öffnen** (Strg+O) – STEP, IGES oder SolidCraft-Datei.
2. **Werkstoff** wählen (Bibliothek oder Werte anpassen; bei mehreren Körpern je Körper).
3. **Flächen anklicken** (grün = ausgewählt) → **Hinzufügen** → Randbedingung. Ist eine Randbedingung in der Liste markiert, ordnet ein Klick Flächen direkt ihr zu bzw. entfernt sie. `Esc` hebt Auswahl auf.
4. **Rechnen** (F5) – vernetzt automatisch, falls nötig. Netzfeinheit unter *Netz*.
5. Ergebnis wählen, Verformung skalieren, **Animieren**, ins Modell klicken zeigt den Wert am Knoten.
6. Weitere Studien mit **+** (Statik, Modal, Thermik) – sie teilen Geometrie, Netz und Werkstoff.
7. **Projekt › speichern** legt eine `.femsim`-Datei an (Studien, Lasten, Werkstoffe; CAD wird verlinkt).

**Einheiten:** mm, N, MPa, kg/m³, °C, W, W/(m·K), W/(m²·K).

**SolidWorks:** Datei › Speichern unter › *STEP AP214*. Das native `.SLDPRT`-Format ist geschlossen und wird nicht gelesen.

**SolidCraft:** wird automatisch gefunden (`D:\Programme\solidcraft-*`, `C:\Programme`, `PATH`). Sonst *Projekt › Pfad zu SolidCraft festlegen*.

## Genauigkeit (Selbsttest)

`FEMSim.exe --selftest` rechnet einen Kragbalken und schreibt `selftest.txt`:

| Prüfung | FEMSim | Handrechnung | Abw. |
|---|---|---|---|
| Durchbiegung Kragbalken | 0,02432 mm | 0,02455 mm (Timoshenko) | 0,96 % (Einspannung verhindert Querdehnung) |
| Biegespannung bei L/2 | 7,498 MPa | 7,5 MPa | 0,02 % |
| 1. Eigenfrequenz | 836,7 Hz | 835,5 Hz | 0,14 % |
| Freie Wärmedehnung | 0,1200 mm | 0,1200 mm | 0,00 % |
| Wärmeleitung / Konvektion | exakt | exakt | 0,00 % |

Leistung (i9-11900K, 8 Kerne): 1,07 Mio. Freiheitsgrade statisch in ca. 60 s, davon ca. 45 s PARDISO-Faktorisierung.
Beim **allerersten** Start kompiliert FEMSim seine Rechenkerne (≈ 40 s, im Hintergrund); danach liegen sie im Ordner `cache` und sind sofort bereit.

## Grenzen dieser Version

- Nur linear: keine Plastizität, kein Kontakt zwischen Bauteilen, keine großen Verformungen.
- Mehrere Körper werden verschmolzen (verklebt).
- Lager gelten in globalen X/Y/Z-Richtungen (keine schrägen Gleitlager).
- Spannungen an scharfen Innenkanten und direkt an Einspannungen sind Singularitäten – dort mit feinerem Netz vergleichen.

## Entwicklung

```
src\femsim\        Quellcode (geometry, elements, assembly, solver, gui …)
src\tests\         validate.py (Handrechnungen), gui_smoke.py (Oberflächentest)
build\build.ps1    erzeugt dist\FEMSim
_tools\python\     portables Python mit allen Paketen
```
