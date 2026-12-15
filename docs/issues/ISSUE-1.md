# Issue 1 – Absturz beim Öffnen größerer STEP-Baugruppen

https://github.com/cortress/SimCraft/issues/1

## Ziel

Eine große Baugruppe (≈ 10 MB STEP, ≈ 40–170 Körper, ≈ 2 000–8 000 Flächen) bringt SimCraft nicht mehr zum
Absturz:

1. **Öffnen:** Die 3D-Vorschau erscheint. Flächen, die gmsh nicht triangulieren kann, fehlen in der Vorschau und
   werden im Protokoll gemeldet (Anzahl und Flächennummern). SimCraft bleibt bedienbar.
2. **Vernetzen:** Stürzt gmsh beim Rechennetz ab, bleibt SimCraft offen und meldet verständlich, was passiert ist
   und was der Nutzer tun kann.
3. **Schneller:** Die Vorschau einer solchen Baugruppe ist deutlich gröber als heute (≈ 470 000 Dreiecke) und
   braucht nur noch einen Bruchteil der Zeit.
4. **Kleine Modelle unverändert:** `validate.py`, `gui_smoke.py` und der EXE-Selbsttest bestehen wie bisher.

Messbar: Die Baugruppen, mit denen der Fehler nachgestellt wird (lokal, vertraulich, nicht im Repo), öffnen ohne
Absturz. Ein neuer Test erzwingt einen gmsh-Absturz und prüft, dass SimCraft weiterläuft.

## Ursache (Stand der Untersuchung)

- Der Absturz passiert in `gmsh.model.mesh.generate(2)` (Zugriffsverletzung in `gmsh-4.15.dll`). gmsh läuft im
  selben Prozess wie die Oberfläche, deshalb reißt er SimCraft mit.
- Er hängt an einzelnen Flächen (bei jedem 2D-Algorithmus bleiben 30–45 Flächen leer), mit 16 Threads tritt er
  häufiger auf.
- Abfangen im selben Prozess reicht nicht: Nach einer abgefangenen Zugriffsverletzung ist gmsh beschädigt.

## Plan

| # | Schritt | Ergebnis |
|---|---|---|
| 1 | Absturz mit lokalen Baugruppen nachstellen | Reproduktion, Liste der kritischen Flächen und ihrer Typen |
| 2 | `gmsh_worker.py`: gmsh-Aufgaben in einem eigenen Prozess (Quellcode: `python -m`, EXE: `SimCraft.exe --gmsh-worker`), Austausch über Dateien, Absturz → Python-Ausnahme mit klarer Meldung | Grundlage für 3–5 |
| 3 | Vorschau im Hilfsprozess: erst alles auf einmal (schnell, alle Kerne); stürzt das ab, Fläche für Fläche in mehreren Hilfsprozessen, eine abstürzende Fläche wird übersprungen und der Prozess neu gestartet | Schritt 1 des Ziels |
| 4 | Vorschau gröber (Größe und Krümmungsauflösung an Modellgröße und Flächenzahl anpassen) | Schritt 3 des Ziels |
| 5 | Rechennetz (`generate_mesh`) ebenfalls im Hilfsprozess; bei Absturz Meldung mit Hinweis auf die betroffenen Flächen und Abhilfe (Teil einzeln rechnen, Flächen in CAD vereinfachen) | Schritt 2 des Ziels |
| 6 | Tests: erzwungener Absturz im Hilfsprozess (Testschalter), Vorschau und Netz über den Hilfsprozess, EXE-Selbsttest | Schritt 4 des Ziels |
| 7 | Doku: CHANGELOG, KNOWN_ISSUES, ENTWICKLUNG, dieses Dokument mit Ergebnissen | |

Nicht Teil dieses Issues: die kritischen Flächen selbst reparieren (gmsh-Fehler). Falls die Untersuchung einen
einfachen Ausweg zeigt (z. B. `Geometry.OCCFixDegenerated`, `OCCSewFaces`, anderer Algorithmus je Fläche), wird er
mitgenommen.

## Ergebnisse

Stand 2026-12-15 (lokale Baugruppen, vertraulich, nicht im Repo):

| Modell | vorher (im Hauptprozess) | jetzt |
|---|---|---|
| 37 Körper, 2746 BSpline-Flächen | Fehler „Identical points“ bzw. Absturz | Vorschau 40 200 Dreiecke, 27 s, alle Flächen; Flächennetz des Rechennetzes 10 s, Volumennetz scheitert sauber („HXT 3D mesh failed“, Meldung statt Absturz) |
| 342 Körper, 12 792 Flächen | Fehler „Identical points“; Gesamtvorschau mit 1 Thread hängt > 15 min | erst Einzelflächen: 4,85 Mio. Dreiecke / 12 min; mit Gruppen und gröberer Vorschau: 893 000 Dreiecke, 5 min, 152 Flächen ausgelassen (2 abgestürzt/hängend), kein Absturz |
| 73 Körper | Verschmelzen > 15 min (KI-27) | unverändert |

Erkenntnisse: paralleles 2D-Netz von gmsh ist die Hauptursache (1 Thread fehlerfrei); BREP-Umweg nummeriert Flächen
um (Zuordnung über Inhalt + Schwerpunkt); einzelne Flächen hängen ohne Absturz (Zeitgrenze 60 s).

Umgesetzt in 0.10.1 (EXE-Selbsttest prüft den Hilfsprozess). Offen:
Volumennetz großer Baugruppen (Delaunay-Rückfall?), Import/Verschmelzen im Hauptprozess (KI-27), Strömungsgebiet
(KI-28).
