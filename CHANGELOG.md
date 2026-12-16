# Änderungen

Format: neueste Version oben. Jede Version hat ein GitHub-Release mit portabler ZIP (`SimCraft-x.y.z-win64.zip`,
bis 0.2.0 `FEMSim-x.y.z-win64.zip`).

## 0.10.4 – 2026-12-16

- Bewertung: einzelne Knoten, deren Spannung mehr als 1,5-mal über allen Nachbarn liegt, gelten als Ausreißer. Sie werden als „Einzelne Spannungsspitze“ gemeldet (mit Wert), das Urteil nutzt den Wert ohne sie. Test `assess_test.py`.
- Gussteile: stark verzerrte quadratische Elemente werden gerade gezogen; sie erzeugten einzelne Scheinspannungen (z. B. 5.900 MPa neben 950 MPa) und damit eine falsche Bewertung „Versagen“.
- Ergebnisanzeige: liegen einzelne Spitzen weit über dem Rest, endet die Farbskala beim 99,9-%-Wert; ein Hinweis nennt die Spitze.

## 0.10.3 – 2026-12-16

- Neuer Werkstoff **Sphäroguss EN-GJS-400-15** (duktil, Mindestsicherheit 1,5).
- STL-Teile werden wieder wie bis 0.10.1 direkt quadratisch vernetzt; die Umstellung in 0.10.2 war nur für
  CAD-Gussteile nötig.

## 0.10.2 – 2026-12-16

- **Gussteile vernetzen** (`simcraft/mesh_repair.py`): Eine winzige Restfläche, die gmsh nicht vernetzen kann,
  verhindert nicht mehr das Netz des ganzen Teils; sie wird aus ihren Randknoten geschlossen.
- **Falsch vernetzte Flächen erkannt:** gmsh füllte manche Zylinderfläche ohne Fehlermeldung auf der falschen Seite
  des Randes (9510 statt 2398 mm²). Jede Fläche wird jetzt mit dem CAD verglichen und bei Abweichung neu vernetzt;
  bleibt sie auffällig, steht ihre Nummer im Protokoll.
- **Durchdringungen im Flächennetz** („HXT 3D mesh failed“): An schmalen Spalten durchdringen, falten oder berühren sich
  Dreiecke. SimCraft findet sie, schneidet sie samt Nachbarn heraus und schließt das Loch neu; das Volumennetz entsteht
  dann aus dieser Hülle in einem eigenen gmsh-Modell, die Mittelknoten kommen zurück auf die CAD-Fläche. Geht auch bei
  mehreren Körpern mit gemeinsamen Kontaktflächen. Vier Gussteile (2229–3957 Flächen) vernetzen jetzt bei allen
  getesteten Größen.
- **Feinere Anzeige großer Teile:** bis 20 Körper und 5000 Flächen 36 statt 6 Teilstücke je Vollkreis; Bohrungen
  sahen vorher sechseckig aus. Falsch oder gar nicht gefüllte Flächen werden auch in der Anzeige repariert.
- **Sehr flache Elemente** werden aufgerichtet (Eckknoten um wenige Prozent der kürzesten Kante verschoben), sonst
  war das Gleichungssystem nicht lösbar (PARDISO -4).
- Vernetzt wird linear, erst das fertige Volumennetz wird quadratisch; umgestülpte Elemente werden begradigt statt
  mit der gmsh-Optimierung, die an Gussteilen abstürzte.
- Der Hilfsprozess vernetzt die Original-STEP/IGES-Datei, die BREP-Kopie nur ersatzweise und mit Zeitlimit (gmsh blieb
  an der Kopie eines Gussteils hängen).
- Test `tests/mesh_repair_test.py`, auch in der CI.

## 0.10.1 – 2026-12-15

- **Große STEP-Baugruppen stürzen nicht mehr ab** ([Issue 1](https://github.com/cortress/SimCraft/issues/1)):
  gmsh trianguliert die Vorschau und erzeugt das Rechennetz in einem Hilfsprozess (`simcraft/gmsh_worker.py`, EXE:
  `SimCraft.exe --gmsh-worker`). Stürzt gmsh ab, bleibt SimCraft offen: die Vorschau wird dann Fläche für Fläche in
  mehreren Hilfsprozessen erzeugt, abstürzende Flächen fehlen in der Ansicht und werden im Protokoll mit Nummer
  gemeldet; beim Rechennetz erscheint eine Meldung mit Abhilfe. Flächen und Körper werden nach dem BREP-Umweg über
  Inhalt und Schwerpunkt zugeordnet (gmsh nummeriert dort bis zu 44 % der Flächen anders).
- **Flächennetz mit einem Thread** (`Mesh.MaxNumThreads2D = 1`, Volumennetz weiter parallel): das parallele
  Flächennetz von gmsh 4.15 scheitert an großen Baugruppen („unable to find“, „Identical points“) oder stürzt ab.
- **Vorschau in Gruppen und gröber:** die Flächen werden in Gruppen zu 64 trianguliert (große Modelle in 4
  Hilfsprozessen parallel); scheitert eine Gruppe, wird sie halbiert, stürzt gmsh ab oder hängt eine Fläche länger als
  60 s, wird sie einzeln wiederholt bzw. ausgelassen. Große Baugruppen bekommen eine gröbere Vorschau (Mindestgröße,
  Randgröße nicht ins Innere übernommen). 37 Körper/2746 Flächen: vorher Fehler bzw. Absturz, jetzt 40 000 Dreiecke in
  27 s, alle Flächen da. 342 Körper/12 792 Flächen: 893 000 Dreiecke in 5 min, 152 Flächen ausgelassen und gemeldet.
- Meldung bei gescheitertem Rechennetz („HXT 3D mesh failed“ u. ä.) verständlich mit Abhilfe.
- EXE-Selbsttest prüft Vorschau und Netz über den Hilfsprozess.
- Test `tests/gmsh_worker_test.py` (erzwungene Zugriffsverletzung im Hilfsprozess über `SIMCRAFT_GMSH_CRASH`,
  Zuordnung vertauschter Flächennummern, Netz und STL über den Hilfsprozess); auch in der CI.

## 0.10.0 – 2026-12-15

- **Zusatzpakete:** Große, nicht von allen gebrauchte Programme lädt SimCraft erst bei Bedarf von GitHub
  (Datei › Einstellungen › Zusatzpakete: Installieren / Aktualisieren / Entfernen mit Fortschritt). Eigenes
  GitHub-Release je Paket (Vorabversion, Tag `addon-<id>-<version>`), Größe und SHA-256 geprüft, nur Pfade im
  Paketordner, Austausch atomar über `.new`/`.old`. Ordner `addons` neben der EXE; Updates lassen ihn stehen.
  `simcraft/addons.py`, `gui/addons_ui.py`, Test `tests/addons_test.py`.
- **OpenFOAM als zweiter Strömungslöser (Zusatzpaket, 50 MB Download):** rechnet Düsen und Sprinkler mit Austritt
  ins Freie, an denen SU2 nicht konvergiert (Sprinkler 2 l/min: Massenbilanz 0,00 % statt 66 % daneben).
  Druckrand mit Rückströmung (`totalPressure`), Volumenstrom exakt (`flowRateInletVelocity`), Polyedernetz um die
  Knoten (polyDualMesh, auf Tetraedern sonst 18 % zu viel Wandreibung), zweistufig robust → genau. Ergebnis in
  SU2-Form, Auswertung, Felder und Anzeige bleiben gleich. Ein Prozessorkern (MS-MPI bräuchte Adminrechte).
- Karte Strömung: **Löser** automatisch / SU2 / OpenFOAM. Automatisch = OpenFOAM bei Austritt ins Freie, wenn
  installiert; ohne Paket empfiehlt SimCraft es einmal. Umströmung rechnet immer SU2. Kennwertetabelle nennt den Löser.
- Paketbau `build/make_addon_openfoam.py` (aus dem offiziellen Windows-Installer, ohne ihn auszuführen; 65 von
  414 Dateien, 209 MB statt 650 MB), Upload `build/release_addon.ps1`. Bericht `docs/cfd/OPENFOAM.md`.
- Konvergenz bei OpenFOAM auch über den Kennwert: Einlassdruck 100 Iterationen auf 0,2 % fest (Residuen bleiben bei
  Strahlen ins Freie bei 10⁻⁵ stehen).
- Tests: `cfd_run_test.py rohr_of` (Hagen-Poiseuille 1,85 %, Netz mittel), `duese_frei_of` (Massenbilanz 0,00 %;
  Ausflusszahl grob 0,82, mittel 0,87, erwartet ~0,9 – KI-26). `duese_frei` (SU2) prüft jetzt, dass das nicht
  konvergierte Ergebnis als unbrauchbar gekennzeichnet wird (war schon in 0.9.0 89 % daneben).
- Empfehlungen in der Karte Strömung: Überschriften jetzt auch auf Englisch.
- Lizenzen: `LICENSES.md` Abschnitt „Optional add-ons“ (OpenFOAM GPL-3.0 mit Quellcode-Link, GCC-Laufzeit,
  winpthreads, zlib, Scotch, METIS; MS-MPI nicht enthalten). `CONTRIBUTING.md`/`AGENTS.md`: Zusatzpakete.

## 0.9.0 – 2026-12-14

- **Englische Oberfläche:** Datei › Einstellungen › Sprache (Automatisch nach Windows-Sprache, Deutsch, English).
  Texte im Code bleiben deutsch; `simcraft/i18n.py` übersetzt an der Qt-Grenze (Beschriftungen, Knöpfe, Menüs,
  Tooltips, Meldungen, Auswahllisten, Protokoll) aus `simcraft/locale/en.json` (~1100 Einträge, Vorlagen für
  f-Strings mit `{}`), dazu 3D-Fenster und PDF-Bericht. Zahlen je Sprache (0,5 / 0.5; 66.230 / 66,230).
  `build/i18n_check.py` findet Texte ohne Übersetzung; `SIMCRAFT_I18N_MISSING` protokolliert zur Laufzeit.
- **Einstellungsdialog** (Datei › Einstellungen …, Strg+,): Sprache, Design, Projektion beim Start, Threads für
  Löser/Vernetzung, automatische Updates, SolidCraft-Pfad, Dateizuordnung; Neustart auf Wunsch.
- **Open Source:** Lizenz GPL-3.0 (`LICENSE`), Drittlizenzen und Danksagungen in `LICENSES.md` (auch in der EXE und
  im „Über SimCraft“-Hinweis). Für Mitwirkende: `CONTRIBUTING.md`, `AGENTS.md` (Anleitung für KI-Agenten),
  `CODE_OF_CONDUCT.md`, `SECURITY.md`, `TODO.md`, `docs/KNOWN_ISSUES.md` (Fehlerliste mit IDs), Issue- und
  PR-Vorlagen, GitHub-Actions-Tests (`.github/workflows/tests.yml`).

## 0.8.0 – 2026-12-14

- **Automatische Updates:** Die EXE prüft beim Start (nach 4 s, im Hintergrund) das neueste Release auf GitHub
  (`cortress/SimCraft`, öffentlich, ohne Anmeldung). Ist es neuer, lädt sie das ZIP in `_update` im Programmordner,
  prüft Größe und SHA-256 und entpackt es. Oben rechts erscheint „Update x.y.z – neu starten“; sonst wird das Update
  beim Beenden eingespielt. Ein Hilfsskript tauscht nach dem Beenden `SimCraft.exe`, `_internal`, `samples`, `su2`
  und `README.md` per Umbenennen (Sekunden), leert den Numba-Cache und startet neu. `settings.json` und eigene
  Dateien bleiben; bei einem Fehler (Datei gesperrt) stellt es den alten Stand wieder her (`_update\update.log`).
- Datei-Menü: „Nach Updates suchen …“ und „Beim Start automatisch aktualisieren“ (abschaltbar).
- Kein Schreibrecht im Programmordner oder zu wenig Speicher: kein Update, Hinweis bei der manuellen Suche.
- Test `src/tests/updater_test.py` (kleines Test-Release, Austausch, Rückfall); Selbsttest der EXE prüft HTTPS.
- Repo heißt jetzt `cortress/SimCraft`.

## 0.7.0 – 2026-12-14

- **Große Verformung (geometrisch nichtlinear)** als Option der Statik („Rechnung“ → Häkchen). Total-Lagrange,
  St. Venant–Kirchhoff mit den vorhandenen Werkstoffmatrizen (3D-Druck transversal isotrop, Hülle/Füllung je
  Integrationspunkt), Newton-Raphson mit Laststufen und selbst angepasster Schrittweite; Spannungen als
  Cauchy-Spannung in der verformten Lage. Wärmedehnung, vorgegebene Verschiebungen und Schrauben laufen mit.
  Kräfte und Druck bleiben richtungstreu (wirken in der Ausgangsrichtung).
- Überlast mit großer Verformung: SimCraft sucht den Lastanteil, bei dem der kleinste Sicherheitsfaktor 1 erreicht
  (Sekante, auf 1 % genau), und zeigt in der 1:1-Ansicht diesen Zustand; die Animation folgt den echten Laststufen.
- Findet der Löser keine Lösung (Knicken, Durchschlagen), meldet er, bis zu welchem Lastanteil er kam.
- Prüffall `validate.py` 10: Kragbalken mit großer Endlast gegen die exakte Elastica (Mattiasson 1981):
  Absenkung 0,14 %, Verkürzung 0,27 %. Selbsttest der EXE prüft die große Verformung mit.
- Bewertung: lineare Rechnung mit großer Verformung empfiehlt die Option; „Versagen bei … %“ aus der nichtlinearen
  Rechnung.

## 0.6.1 – 2026-12-14

- **Bambu Studio / OrcaSlicer `.gcode.3mf`** direkt laden (ZIP mit `Metadata/plate_N.gcode`); Slicer-Name aus der
  Kopfzeile „; BambuStudio …“ erkannt.
- **Druckrichtung aus dem G-Code:** Gesucht wird über alle drei Achsen × 4 Drehungen × aufrecht/kopfüber; die
  gefundene Richtung gilt für Werkstoffrichtung und Layer-Bewertung und wird in der Oberfläche übernommen.
- Lage-Maß jetzt exakt (Abstand Außenwand-Bahn zum nächsten Oberflächendreieck). Vorher bei großen Teilen über
  ausgedünnte Stichproben zu grob (Median 0,4–0,5 statt 0,21 mm).
- Hülle aus G-Code: Elemente mit massiven Bahnen werden an allen 64 Integrationspunkten geprüft. Zwischen echten
  Bahnen bleiben Lücken; „rein massive“ Elemente waren nur zu ~90 % gefüllt, die Hülle war 4–5 % zu groß.
- Geprüft mit einem Bambu-Teil des Nutzers (ABS, 400 Schichten, 104 × 104 × 80 mm): Außenwand 0,21 mm von der
  Oberfläche (= halbe Linienbreite 0,42), Masse 105,4 g gegen 106,9 g laut G-Code (Überlappung zählt nicht doppelt).
- Langer G-Code-Dateiname verbreitert das Panel nicht mehr.
- **Überlast in 1:1:** Hält ein Teil die Last nicht (Sicherheitsfaktor < 1), zeigt die 1:1-Ansicht Verformung und
  Werte im Moment des Versagens (Last = kleinster Sicherheitsfaktor) statt der unmöglichen vollen Last; die Animation
  läuft bis dorthin („Last 4 %“). Vorher wurden überlastete Teile riesig verzerrt dargestellt.
- 3D-Ansicht: Bleibt die Verformung über 10 % der Bauteilgröße (oder ist sie überhöht), erklärt ein Hinweis, dass die
  lineare Rechnung die Form verzerrt (Punkte wandern geradlinig statt auf einem Bogen).
- **3D-Druck in allen Analysearten geprüft:**
  - Wärmedehnung: Die Last wird an den Grenzen Hülle/Füllung je Integrationspunkt gerechnet wie die Steifigkeit.
    Vorher erzeugte freie Wärmedehnung Scheinspannungen (16 MPa bei 40 K an einem PLA-Stab, jetzt 0).
  - Wärmeleitung: Hülle und Füllung in Reihe je Integrationspunkt. Die Füllung leitet jetzt auch über die Luft in
    den Zellen (vorher nur Kunststoff × Fülldichte, bei 15 % halb so viel wie richtig).
  - Statik mit Temperaturlast: Bewertung warnt, wenn die Bauteiltemperatur die Gebrauchsgrenze des Werkstoffs
    erreicht (PLA etwa 50 °C, ABS 80 °C); Zusammenfassung zeigt „Bauteiltemperatur max.“.
  - Neue Prüffälle in `validate.py`: 6e freie Wärmedehnung (0,00 %, keine Scheinspannung), 6f Wärmeleitung quer
    durch eine gedruckte Platte (0,6 %), 6g Längseigenfrequenz eines gedruckten Stabs (0,8 %).

## 0.6.0 – 2026-12-14

**3D-Druck mit Wänden und Füllung**
- Neue Druckeinstellungen unter *Werkstoff* (bei gedruckten Werkstoffen): Wandstärke, Fülldichte, Füllmuster
  (Gyroid, Gitter, Dreiecke, Kubisch), Decklagen, Bodenlagen, Schichthöhe. Werte wie im Slicer.
- Wände (um alle Seitenflächen und Bohrungen), Deck- und Bodenlagen rechnen massiv, der Kern mit der Füllung.
  Steifigkeit, Festigkeit, Masse und Wärmeleitung der Füllung nach Richtwerten je Muster (Gibson/Ashby).
- Elemente an der Grenze Hülle/Füllung: Werkstoff je Integrationspunkt (64 Punkte), so bleibt die dünne Hülle
  auch bei grobem Netz an ihrem Ort. Ohne das war der Stab 2–3 % zu weich, der Balken bis 4 %.
- Zusammenfassung zeigt Einstellungen, Anteil Hülle/Füllung und gedruckte Masse in g.
- Prüfung (`validate.py` 6b/6c): Zugstab EA 0,03 %, Kragbalken EI 0,42 %, Masse 0,35 % gegen Handrechnung.
- Ältere Projekte ohne Druckeinstellungen rechnen wie bisher massiv (100 %); neue Studien starten mit 0,8 mm Wand,
  15 % Gyroid, 5/3 Lagen à 0,2 mm.

**G-Code statt Einstellungen**
- *Druckeinstellungen › G-Code laden*: Die echten Bahnen aus PrusaSlicer, OrcaSlicer, Bambu Studio oder Cura
  (Kommentare `;TYPE:` / `; FEATURE:`) bestimmen Wände, Deck-/Bodenlagen und die örtliche Fülldichte.
  Schürze, Rand, Stützen und Reinigungsturm zählen nicht. G0/G1, G2/G3-Bögen, M82/M83, G92, G90/G91.
- Lage im Drucker automatisch: Druckrichtung → Drucker-Z, 4 Drehungen × aufrecht/kopfüber, Verschiebung über die
  Begrenzungsbox, Maß = Abstand der Außenwand zur Bauteiloberfläche. Die Zusammenfassung zeigt die Lage, den Abstand
  (≈ halbe Linienbreite, wenn es passt) und warnt ab 0,6 mm.
- Ein Punkt zählt zur Hülle, wenn er in einer massiven Bahn liegt (Quader aus Mittellinie, Breite aus dem Volumen,
  Schichthöhe). Füllmuster aus dem Kopf oder aus den Bahnen erkannt (Cura schreibt den Standard nicht hin).
- Neue Ergebnisfelder *3D-Druck: Hüllanteil* und *3D-Druck: Fülldichte*; Zusammenfassung mit Masse laut G-Code.
- Test `gcode_test.py`: Volumen exakt, Hülle im Netz 1,3 %, Füllung 0,9 %, EA 0,8 %, Masse 0,8 %. Echter
  Cura-Kalibrierwürfel: Hülle 3009 statt 3044 mm³ (Überlappung), Füllung 1479 statt 1473 mm³.

## 0.5.1 – 2026-12-14 (nicht als eigenes Release veröffentlicht, enthalten in 0.6.0)

- Schrift im 3D-Fenster (Farbskala, Titel, Legende, Min/Max) ist wieder scharf. Kantenglättung jetzt MSAA statt SSAA;
  SSAA rendert das ganze Bild größer und rechnet es herunter, das zeichnete auch die Schrift weich.
- Legende oben rechts ragte aus dem Fenster („Feste Einspa…“). Ursache: pyvista berechnet bei „upper right“ die
  x-Position aus der Höhe statt der Breite. SimCraft setzt die Position jetzt selbst und bemisst die Breite nach dem
  längsten Eintrag.

## 0.5.0 – 2026-12-14

**Helles Design**
- Schalter „Hell/Dunkel“ im Menüband unter Ansicht › Design. Die Wahl wird gespeichert und gilt beim nächsten Start.
- Umgeschaltet werden Oberfläche, Icons, 3D-Fenster (Hintergrund, Beschriftungen, Kanten, Stromlinien) und
  Verlaufsdiagramm, ohne Neustart.

**Turbulente Strömung robust (Phase 4b, [Bericht](docs/cfd/PHASE4B.md))**
- Der turbulente Rohrbogen (SST) konvergiert jetzt in 600 Iterationen (vorher nach 2000 nicht, Ergebnis
  unbrauchbar). Massenbilanz 0,5 %, Volumenstrom 0,6 %.
- Ursache: Die Rekonstruktion 2. Ordnung lief aus dem Anfangsfeld in eine falsche Lösung (Auslass 5× Einlass), obwohl
  das Residuum gut aussah.
- Lösung: zweistufiger Start, zuerst 400 Iterationen mit dem strengen Barth-Jespersen-Begrenzer, dann genau mit
  Venkatakrishnan. Barth-Jespersen allein wäre zu ungenau (Körper: c_W 0,55 statt 0,29).
- Durchströmung rechnet mit 5 % Turbulenzgrad am Einlass (vorher 1 %, Turbulenz klang im Rohr ab).
- Gerades Rohr Re 10 600 gegen Blasius: neuer Test `cfd_run_test.py rohr_turb`.
- Mitlaufender Boden ist jetzt eine bewegte Wand mit Anströmgeschwindigkeit (vorher reibungsfrei angenähert).

**Düsen und Sprinkler, Empfehlungen ([Bericht](docs/cfd/DUESEN.md))**
- „Austritt ins Freie“ (Versuch, noch nicht verlässlich, siehe Bericht): Für Düsen und Sprinkler, deren Austritt auf gewölbten Flächen liegt, braucht es keinen
  Auslass mehr. SimCraft legt einen Umgebungsraum um das Bauteil, der Strahl tritt dort aus.
- Neue Kennwerte: K-Faktor, Strahlgeschwindigkeit, wirksamer Querschnitt und ζ bezogen auf die engste Öffnung.
- Das Netz wird je Fläche nach dem engsten durchströmten Spalt verfeinert. Kaum durchströmte Spalte (Gewinde, Rändel)
  und Passungsspalte zwischen Teilen bleiben grob, das spart Zellen (Sprinkler 0,9 Mio. statt 16,5 Mio.).
- Die erste Wandzelle richtet sich nach der höchsten Geschwindigkeit, nicht mehr nach dem Einlass. Wo sich Schichten in
  engen Spalten schneiden, wird dort ohne Schichten vernetzt statt überall.
- Empfehlungen in der Karte Strömung: Vorschläge aus Bauteil, Studie, Netz und Ergebnis (Strömungsart, Iterationen,
  Netzstufe, Wandschichten, Austritt ins Freie …), mit einem Klick übernehmen. Dazu allgemeine Hinweise.

**Strömungsergebnisse ([Bericht](docs/cfd/PHASE5.md#nachtrag-2026-12-10-bisher-offene-punkte))**
- Teilchen wandern in der Zeitleiste mit der echten Geschwindigkeit entlang der Stromlinien.
- Werte antasten: Klick auf Schnittebene oder Wand zeigt den Wert in der Statuszeile.
- Verlustbeiwert ζ für Durchströmungen in der Wertetabelle.
- Strömungsergebnisse werden im Projekt gespeichert; nach dem Öffnen muss nicht neu gerechnet werden.

## 0.4.0 – 2026-12-09

**STL-Import**
- STL-Dateien (ASCII und binär) lassen sich wie STEP öffnen und mit FEM rechnen.
- Flächen werden nach Knickwinkel (40°) erkannt: Ebenen, Bohrungen und Rundungen sind einzeln anklickbar.
- Beim Vernetzen baut gmsh die STL-Oberfläche neu auf (Reparametrisierung) und vernetzt sie in der gewählten
  Netzgröße. Die dabei entstehenden Flächenstücke werden den Flächen wieder zugeordnet.
  - Robust bei Splitterdreiecken aus CAD-Exporten (Fächer auf Deckeln, lange Streifen) und bei sehr feinen STL
    (270.000 Dreiecke → ca. 32.000 Elemente in 20 s).
  - Verworfen: eigene Verfeinerung der STL-Dreiecke (hängt bei Fächern) und Ausdünnen mit VTK (erzeugt Splitter,
    an denen der Vernetzer abstürzt). Die Verfeinerung bleibt als Rückfall.
- Offene STL (Löcher, Mehrfachkanten) werden mit klarer Meldung abgelehnt. Maße werden als mm gelesen.
- Strömungsstudien brauchen weiterhin STEP (Meldung bei STL).
- Genauigkeit (`src/tests/stl_test.py`):
  - Kragbalken aus 12 Dreiecken 0,96 % zu Timoshenko.
  - Platte mit Bohrungen, STL gegen STEP: Durchbiegung 0,08 %, Spannung 0,62 %; feine STL 0,09 %.
  - Zylinder mit Splitter-Fächern: Stauchung 0,36 % zur Handrechnung.
- Der Selbsttest der EXE (`--selftest`) rechnet jetzt auch einen STL-Zylinder.
- Beispiel `samples/platte_bohrungen.stl`.

**Schlankere portable Version (1,25 GB → 815 MB entpackt, inkl. Strömungslöser)**
- `import vtk` lud alle ~170 VTK-Module; jetzt gezielte Importe (VTK 243 → 160 MB).
  - Erlaubte Module stehen in `build/vtk_modules.txt`.
  - `build/vtk_check.py` lässt Tests mit genau diesen Modulen laufen. Fehlende Module (pyvista lädt viele erst beim
    Benutzen) fallen so vor dem Build auf, nicht erst in der EXE.
- Intel MKL nur mit AVX2-Kernen (`MKL_ENABLE_INSTRUCTIONS=AVX2`), ohne AVX-512/AVX10/SSE4 und VML (500 → 220 MB).
  Voraussetzung: Prozessor mit AVX2 (Intel ab 2013, AMD ab 2015).
- Ohne Qt Quick/QML/PDF/Netzwerk, Software-OpenGL, fremde Übersetzungen, unbenutzte SciPy-Teile, AVIF-Codec und
  matplotlib-Schriften.
- Der Strömungslöser `SU2_CFD.exe` liegt jetzt im Build (`su2\`), dazu die Beispielmodelle unter `samples\`.

**Strömung Phase 0–5** (Einzelheiten unten)

**Strömungssimulation, Phase 0 (Machbarkeit) – GO für SU2** ([Bericht](docs/cfd/PHASE0.md))
- SU2 8.6.0 (OpenMP-Build) portabel in `_tools\su2`, `build/setup.ps1` lädt es automatisch.
- `src/simcraft/cfd/su2.py`: SU2 finden und starten (Threads, Abbruch, Log), Konfiguration schreiben, CSV lesen,
  Grundkonfiguration inkompressibel-laminar (CFL 1000, FGMRES/ILU 10 Iterationen bei 10⁻⁴).
- `src/tests/cfd_validate.py`: Rohrströmung Hagen-Poiseuille (3D), Zylinder Schäfer/Turek 2D-1, Kugel Re 100 (3D) –
  alle < 2 %. Noch nicht in der Oberfläche.

**Strömung: Rechenzeit, Phase 1 (Datenmodell) und Phase 2 (Strömungsgebiet)** ([Bericht](docs/cfd/PHASE1_2.md))
- Rechenzeit gemessen (`src/tests/cfd_bench.py`): Vorkonditionierer LU_SGS statt ILU (−30 %), Threads = physische
  Kerne (16 logische Threads waren langsamer als 8). Ergebnisse unverändert (Rohr Δp 1,50 %, Kugel c_W 1,10 %).
- Neue Studien **Aero (Umströmung)** und **Strömung (Durchströmung)** im Menüband und im „+“-Menü.
- Fluid-Bibliothek `simcraft/fluids.py` (Luft 20/40 °C, Wasser 20/60 °C, Wasser-Glykol, HLP 46).
- Randbedingungen Einlass (Geschwindigkeit, Volumenstrom l/min, Massenstrom kg/s), Auslass (Druck),
  reibungsfreie Wand, Symmetrieebene – Menüband *Lasten & Lager › Strömung*.
- Karte *Strömung*: Fluid, Anströmung, Richtung, Boden, Kanalabstände, Fluidraum, Strömungsart, Reynolds-/Machzahl.
- Volumenstrom-Regelung (`su2.regulate_inflow`): Einlassgeschwindigkeit wird bis ±0,5 % auf den Sollwert geregelt.
- `simcraft/cfd/domain.py`: virtueller Windkanal, Hohlraum mit automatisch gesetzten Deckeln, Bauteil als Fluid;
  Menüband *Gebiet* erzeugt und zeigt es im 3D-Fenster. Speichern in `.simcraft`.
- Beispielteile `samples/rohrbogen.step`, `samples/koerper.step`; Tests `cfd_domain_test.py`, `gui_flow_smoke.py`.
- Vernetzen und Rechnen der Strömung in der Oberfläche folgen (Phase 3/4).

**Strömung: Phase 3 (Vernetzung)** ([Bericht](docs/cfd/PHASE3.md))
- `src/simcraft/cfd/mesh.py`: Strömungsnetz aus dem Gebiet.
  - Tetraeder im Kern, verfeinert an der Wand und im Nachlauf.
  - Eigene Prismenschichten an haftenden Wänden: erste Zellhöhe aus y⁺ ≈ 1 bei turbulent, 6 Schichten bei
    laminar. In Spalten und an Berührstellen laufen die Schichten aus (Pyramiden/Tetraeder).
  - Netzstufen grob/mittel/fein; Ausgabe `.su2` mit SU2-gerechten Randmarkern.
- y⁺-Rechner (Platte/Rohr) für die erste Zellhöhe.
- Oberfläche:
  - *Vernetzen* erzeugt in Strömungsstudien das Strömungsnetz; *Rechnen* erzeugt Gebiet und Netz.
  - Karte *Strömung*: Netzstufe, Wandschichten an/aus, Netzzusammenfassung; „neu vernetzen“ erscheint bei
    geänderten Einstellungen.
  - Schnittansicht des Netzes im 3D-Fenster.
- Validierung über die ganze Kette (STEP → Gebiet → Netz → SU2):
  - Rohr: Δp 0,5–1,3 % auf allen Stufen.
  - Kugel Re 100: c_W 1,44 % (mittel), 0,41 % (fein).
- Neue Tests: `cfd_mesh_test.py`; `cfd_validate.py rohr_netz / kugel_netz`.

**Strömung: Phase 4 (Rechnen aus der Oberfläche)** ([Bericht](docs/cfd/PHASE4.md))
- *Rechnen* löst Strömungsstudien vollständig: Gebiet → Netz → SU2 im Hintergrund.
  - *Stopp* bricht ab und wertet den Zwischenstand aus.
  - Neuer Reiter *Verlauf* mit Residuum und c_W live.
- `src/simcraft/cfd/run.py`: SU2-Konfiguration aus der Studie (alle Randarten, laminar oder turbulent mit SST),
  Volumenstrom-Regelung und Auswertung.
  - Aero: Kräfte [N], c_W, c_A.
  - Durchströmung: Druckverlust statisch und total, Volumenstrom je Öffnung.
  - Beide: größte Geschwindigkeit.
- Aero endet, sobald c_W stabil ist (Cauchy 10⁻⁴; gemessen −24 % Rechenzeit bei +0,02 % c_W).
- Fester Boden bekommt Prismenschichten. Ohne sie verstopfte die SST-Bodengrenzschicht den Windkanal.
- Auslässe werden um 5 hydraulische Durchmesser verlängert, damit am Druckauslass keine Rückströmung entsteht.
- Fluid-Ergebnisse mit verletzter Massenbilanz (> 5 %) heißen in der Bewertung „Ergebnis unbrauchbar“.
  - Bekannte Grenze: Turbulente Durchströmung mit Umlenkung (Rohrbogen, SST) konvergiert noch nicht.

**Strömung: Phase 5 (Ergebnisse im 3D-Fenster)** ([Bericht](docs/cfd/PHASE5.md))
- Das 3D-Fenster zeigt nach dem Rechnen das Strömungsfeld.
  - Felder: Geschwindigkeit, Druck, c_p (Aero), Totaldruck, Wandschubspannung, y⁺, turbulente Energie.
  - Schnittebene ⊥ X/Y/Z mit Regler, Stromlinien; Aero-Ausschnitt um das Bauteil.
- Wandschubspannung und y⁺ aus den Prismenschichten (2. Ordnung; Rohr 1,32 % zu Hagen-Poiseuille).
  - y⁺ steht in den Kennwerten.
  - Bei SST mit y⁺ > 5 erscheint ein Hinweis in der Bewertung.
- Behoben: Die Netzanzeige der Strömung war 1000-fach skaliert (mm doppelt umgerechnet).
- Neuer Test `cfd_fields_test.py`. `gui_flow_smoke.py` prüft Schnitt, Stromlinien und Wandfelder.
- Neuer Test `cfd_run_test.py`; `gui_flow_smoke.py` rechnet und bricht ab; `cfd_bench.py --base`.

## 0.3.0 – 2026-12-09 · „SimCraft“

**Umbenennung FEMSim → SimCraft**
- Paket `src/femsim` → `src/simcraft`, `femsim_app.py` → `simcraft_app.py`, `build/femsim.spec` → `build/simcraft.spec`,
  EXE `dist\SimCraft\SimCraft.exe`, App-ID `SimCraft.SimCraft`, Einstellungen unter `%APPDATA%\SimCraft`.
- GitHub-Repo heißt weiterhin `cortress/SimCraft` (Umbenennen nur auf github.com möglich).

**Projektdatei `.simcraft`** (`src/simcraft/project.py`)
- ZIP mit `project.json` (Studien, Lasten, Werkstoffe, Netz) und `cad/<datei>` – das CAD ist eingebettet,
  die Datei allein genügt zum Weitergeben. Beim Öffnen wird das CAD nach `%LOCALAPPDATA%\SimCraft\projekte\<sha1>` entpackt.
- Speichern atomar (temporäre Datei + `os.replace`). Alte `.femsim`-JSON-Projekte werden weiter gelesen.
- *Datei › .simcraft-Dateien mit SimCraft öffnen*: Dateizuordnung pro Benutzer (HKCU), nur aus der EXE heraus.

**Bewertung der Ergebnisse** (`src/simcraft/interpret.py`)
- Stufen: Versagen (rot) · knapp (orange) · sicher (grün) · deutlich überdimensioniert (blau) · Info.
- Mindestsicherheit je Werkstoffart: duktil 1,5 · Kunststoff 2,0 · spröde/Guss 2,5 · 3D-Druck 2,5;
  „überdimensioniert“ ab SF ≥ 4 × Mindestsicherheit. Bei Versagen: ab welchem Lastanteil.
- Zusatzpunkte: ungenutztes Material, Singularitätshinweis (Minimum auf Einspannknoten), Verformung relativ zur
  Bauteildiagonale (> 2 % Warnung, > 0,5 % Info), Schrauben/Nähte, verklebte Mehrkörper, Layerhaftung.
- Modal: Starrkörpermoden, 1. Eigenfrequenz gegen 20/120 Hz, effektive Masse < 80 %. Thermik: Gebrauchstemperatur.

**Animation und Zeitleiste**
- Statik: Lastfaktor 0 → 1 → 0 (statt ±). Felder skalieren mit dem Lastfaktor, Sicherheitsfaktor mit 1/f.
  Max/Min-Marken nur bei voller Last. Modal schwingt weiter ± (Eigenform hat keine Last).
- Zeitleiste unten (Anfang, zurück, Play/Pause, vor, Ende, Regler mit Maus ziehbar, „Last x %“).

**Ansichtsauswahl (Leertaste)** wie SolidWorks: Würfel mit 26 Blickrichtungen um das Modell, Hover grün,
Klick dreht animiert dorthin, Esc/Leertaste schließt.

**Projektion perspektivisch / parallel** (orthografisch): Menüband *Ansicht › Projektion*, Knopf in der Ansichtsleiste,
Taste **P**. Wird gespeichert, gilt auch für Ansichtsauswahl, Ergebnisse und PDF.

**PDF-Bericht** (`src/simcraft/report.py`, *Ergebnisse › PDF-Bericht*)
- Titelseite mit Urteil · Ausgangslage (Geometrie, Werkstoffe, Randbedingungen, einfließende Kräfte, Lagerreaktionen,
  Modellbild mit Lasten) · Von-Mises, Verformung, Sicherheitsfaktor je 7 Ansichten · Ergebniswerte, Schrauben/Nähte ·
  Bewertung, Fazit, Annahmen und Grenzen. Modal: bis 6 Eigenformen. Thermik: Temperatur, Wärmestrom.
- Technik: Offscreen-pyvista-Plotter, HTML über `QTextDocument` → `QPdfWriter` (A4, 220 dpi).

**Oberfläche im SolidCraft-Aufbau** (Glow-Farbschema bleibt)
- Titelzeile mit *Datei*-Menü, Menüband mit Reitern *Studie · Lasten & Lager · Ergebnisse · Ansicht*,
  links Panel *Studie*, rechts *Bewertung · Werte · Protokoll*, unten Zeitleiste und Statusleiste.
- Fix: linke Seitenleiste wurde bei schmaler Breite abgeschnitten (Mindestbreite, schrumpfbare Felder, Zeilenumbruch).
- Fix: Ecken des 3D-Fensters standen über den Rahmen (VTK kann keine runden Ecken → Viewport jetzt eckig).

**Tests**
- Alle Toleranzen in `validate.py` und im EXE-Selbsttest auf ≤ 2 % (vorher bis 6 %); größte Abweichung 1,02 %.
- `gui_smoke.py` prüft zusätzlich Bewertung, Zeitleiste, Ansichtsauswahl, PDF (> 50 KB) und `.simcraft` mit CAD.

**Planung:** Strömungssimulation (Aero/Fluid) siehe [docs/ROADMAP-CFD.md](docs/ROADMAP-CFD.md).

## 0.2.0 – 2026-12-09

- Schrauben M2–M20, Festigkeitsklassen 4.6 … 12.9, A2-70/A4-80: Timoshenko-Balken mit verteilender Kopplung (RBE3),
  optionale Vorspannung, Nachweis σv gegen Rp0,2.
- Schweißnähte (Kehl-/Stumpfnaht) zwischen sich berührenden Körpern, Nachweis nach EN 1993-1-8 (vereinfacht).
- Kraft an einem Punkt (Klick, Einflussradius), Richtung als Komponenten, Vektor oder Flächennormale; Kraftpfeile.
- Farblegende der Randbedingungen, Schrauben/Nähte im Ergebnis nach Sicherheitsfaktor eingefärbt.
- Fenster-/Taskleisten-Icon, hellere Farbskala. Fix: Farbskala verschwand nach erstem Neuzeichnen.
- Beispiel `samples/winkel_verschraubt.step`.

## 0.1.0 – 2026-12-09

- Erste Version „FEMSim“: linear-statisch, Modalanalyse, stationäre Thermik, Wärmespannung.
- Quadratische Tetraeder (Tet10), Vernetzung gmsh, Elementmatrizen Numba, Löser PARDISO – alle Kerne.
- Import STEP/IGES/BREP, SolidCraft `.sc` über `solidcraft-cli`.
- 3D-Druck-Werkstoffe (PLA, PETG, PLA-CF, PETG-CF, ASA, ABS), transversal isotrop, Layerhaftungs-Kriterium.
- Portable EXE (PyInstaller), Selbsttest `--selftest`, Glow-Oberfläche (PySide6 + pyvista).
