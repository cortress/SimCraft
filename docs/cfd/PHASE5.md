# Strömung – Phase 5 (Ergebnisse im 3D-Fenster)

Stand: 2026-12-09 · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md) · vorher: [PHASE4.md](PHASE4.md)

## Ergebnis

Nach *Rechnen* zeigt das 3D-Fenster das Strömungsfeld. Gesteuert wird es im Menüband *Ergebnisse*: Das Feld wählt
man unter *Ergebnis*, die Darstellung in der neuen Gruppe *Strömung*.

| Feld | wo | Hinweis |
|---|---|---|
| Geschwindigkeit [m/s] | Schnitt, Stromlinien | Vorgabe bei Durchströmung |
| Druck [Pa] | Wand, Schnitt, Stromlinien | Überdruck gegen den Auslass |
| Druckbeiwert c_p | Wand, Schnitt, Stromlinien | nur Aero, Vorgabe; Skala symmetrisch um 0 |
| Totaldruck [Pa] | Wand, Schnitt, Stromlinien | p + ½ρv² |
| Wandschubspannung [Pa] | Bauteilwand | aus der ersten Prismenschicht, 2. Ordnung |
| y⁺ | Bauteilwand | Prüfung der Wandschichten (SST braucht ≈ 1) |
| Turbulente Energie k [m²/s²] | Schnitt, Stromlinien | nur turbulent |

Darstellung:
- **Schnitt** ⊥ X, Y oder Z, mit Regler für die Lage; die Lage in mm steht daneben.
  - Vorgabe Aero: Seitenschnitt durch die Bauteilmitte.
  - Vorgabe Durchströmung: Schnitt senkrecht zur kleinsten Ausdehnung, also durch die Rohrachse.
  - Bei Aero sind Schnitt und Stromlinien auf einen Ausschnitt um das Bauteil begrenzt: 1 L davor, 2,5 L Nachlauf,
    0,75 L seitlich. Sonst wäre das Bauteil im 1,4-m-Kanal nur ein Punkt.
- **Stromlinien:**
  - Aero: Startpunkte auf einem Rechen 0,3 L vor dem Bauteil über die Stirnfläche (+10–20 %).
  - Durchströmung: zufällig auf den Einlässen, nach Fläche gewichtet.
  - Gefärbt mit dem gewählten Feld; bei Wandfeldern hellgrau.
- **Bauteilwand:**
  - Bei Wandfeldern farbig.
  - Bei Durchströmung sonst durchsichtig (20 %), damit Schnitt und Stromlinien im Rohr sichtbar sind.
  - Bei Aero sonst grau.
- **Netz:** Netzlinien auf Wand und Schnitt. **Stufen** aus der FEM-Darstellung gilt auch hier (12 Farbstufen).
- **Ansicht beim ersten Anzeigen:** senkrecht auf den Schnitt (Aero von der Seite, Rohrbogen von oben).
- Kennwerte und Bewertung nennen jetzt y⁺ an der Wand (Mittel und Max). Bei turbulenter Rechnung mit y⁺ > 5 erscheint
  ein Hinweis.
- Für Strömung sind *PDF-Bericht* (Phase 8) und *CSV* gesperrt, *Bild* und *VTU* bleiben.

Code:
- `src/simcraft/cfd/fields.py`: `load` (restart.csv + mesh_view.npz → `FlowField`), `wall_shear`, `slice_plane`,
  `streamlines`, `seeds`, `cut_default`, `cut_range`, `view_box`.
- `main_window.py`: `_fill_flow_result_ui`, `_show_flow_field`; die Felder werden im Hintergrund nach der Rechnung
  geladen (`run_flow`).

## Wandschubspannung und y⁺

SU2 schreibt bei `RESTART_ASCII` keine Wandgrößen. SimCraft rechnet sie selbst aus dem Knotenstapel der Prismenschichten:
- Jeder Wandknoten w hat über die senkrechten Prismenkanten einen Nachbarn in Schicht 1 (Abstand d₁) und einen in
  Schicht 2 (d₂).
- Mit u(0) = 0 und u_t(y) ≈ a y + b y²:
  τ_w = μ · |u₁ d₂² − u₂ d₁²| / (d₁ d₂ (d₂ − d₁)),  y⁺ = d₁ √(τ_w/ρ) / ν.
- Nur 1. Ordnung (u₁/d₁) liegt im laminaren Rohr 1,75 % zu tief (Parabelprofil); 2. Ordnung ist im Profil exakt.
- Wandknoten ohne Schicht (Schichten ausgelaufen, z. B. Bodenberührung) bekommen keinen Wert und erscheinen grau.

## Fehler gefunden

`mesh_view.npz` speichert die Knoten in **mm**. Die Netzanzeige aus Phase 3 rechnete zusätzlich ×1000. Das Netz
wurde damit 1000-fach zu groß gezeichnet. Es fiel nicht auf, weil die Kamera es einpasst und das Bauteil dabei
ausgeblendet ist. Behoben in `_flow_mesh_view`.

## Validierung (`src/tests/cfd_fields_test.py`)

Nutzt die Rechnungen aus `cfd_run_test.py rohr kugel`:

| Prüfung | Ergebnis | Ziel |
|---|---|---|
| Rohr Re 50: τ_w = 8 μ ū / D (Hagen-Poiseuille) im Kern | 1,32 % | < 2 % ✓ |
| Rohr: größte Geschwindigkeit im Schnitt = 2 ū | 1,20 % | < 5 % ✓ |
| Rohr: Stromlinien vom Einlass bis zum Auslass | bis x = 149,6 mm (Ende der Verlängerung) | ✓ |
| Kugel Re 100: c_p am Staupunkt | 1,107 (Re 100: etwas über 1 durch Zähigkeit) | 1,0–1,15 ✓ |
| Kugel: c_p-Minimum an der Flanke | −0,57 | < −0,3 ✓ |

`gui_flow_smoke.py` prüft zusätzlich:
- Felder in der Auswahl; Schnitt, Stromlinien und Wand werden gezeichnet; Regler und Achse funktionieren; Wandfeld
  ohne Schnitt.
- Aero-Abbruch nach 110 Iterationen: Der Zwischenstand von Iteration 100 wird angezeigt.

Bildschirmfotos: `cache/shots/fluid_rohrbogen_geschwindigkeit.png`, `fluid_rohrbogen_yplus.png`, `aero_koerper_cp.png`,
`aero_koerper_geschwindigkeit.png`.

## Nachtrag 2026-12-10 (bisher offene Punkte)

- **Teilchen in der Zeitleiste:** Auf jeder Stromlinie wandern 6 Teilchen mit der echten Geschwindigkeit
  (`Viewer.set_particles`, Zeit aus `IntegrationTime` der Stromlinien, mm / (m/s) = ms).
  - Ein Durchlauf der Zeitleiste entspricht der Zeit, in der drei Viertel der Linien durchlaufen sind.
  - Die Anzeige rechts zeigt „Teilchen t = … s“. Abspielen läuft durchgehend (nicht hin und zurück wie bei der FEM).
- **Werte antasten:** Ein Klick auf die Schnittebene zeigt den interpolierten Wert, ein Klick auf die Wand den Wert am
  nächsten Wandknoten, mit Einheit und Position in der Statuszeile.
- **Verlustbeiwert ζ** = Totaldruckverlust / (½ ρ v²) mit v am (ersten) Einlass, in der Wertetabelle.
- **Strömungsergebnisse im Projekt:** Gebiet, Netz und Ergebnis jeder Strömungsstudie werden unter `flow/<Studie>/`
  in die `.simcraft`-Datei gepackt und beim Öffnen geladen. Neu rechnen ist nicht nötig. Nur aktuelle Ergebnisse
  werden gespeichert; die Netzsignatur muss zur Studie passen.
- `gui_flow_smoke.py` prüft alles davon. Bild: `cache/shots/fluid_rohrbogen_teilchen.png`.

## Offen

- Kräfte und Momente je Bauteilfläche → mit Phase 6 (Bewertung).
