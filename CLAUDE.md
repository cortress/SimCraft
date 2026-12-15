# SimCraft – Hinweise für Claude

Portable FEM-Software für Windows (früher „FEMSim“), Eigentum des Nutzers. Sprache mit dem Nutzer: **Deutsch**.
Ausführlich: [docs/ENTWICKLUNG.md](docs/ENTWICKLUNG.md) · Verlauf: [CHANGELOG.md](CHANGELOG.md) ·
nächstes großes Vorhaben: [docs/ROADMAP-CFD.md](docs/ROADMAP-CFD.md).

Allgemeine Regeln für alle KI-Agenten (englisch, gelten auch hier): @AGENTS.md
Diese Datei ergänzt sie um die Arbeitsweise mit dem Maintainer.

## Umgebung
- Python nur das portable: `_tools\python\python.exe` (fehlt es: `build\setup.ps1`). Kein System-Python verwenden.
- Git: `_tools\git\cmd\git.exe`, falls kein Git installiert ist. Für Push mit PortableGit `$env:GCM_INTERACTIVE="auto"`.
- Repo: https://github.com/cortress/SimCraft (öffentlich, GPL-3.0, offen für Mitwirkende; bis 2026-12 „FEMSim“).
  Commit-Autor: cortress <cortress@users.noreply.github.com>. Beiträge anderer kommen als Pull Requests (CI:
  `.github/workflows/tests.yml`); Fehlerliste `docs/KNOWN_ISSUES.md`, Aufgaben `TODO.md`.

## Regeln
- `.py`-Dateien **nie** mit PowerShell `Get-Content`/`Set-Content` schreiben (PS 5.1 zerstört UTF-8). Edit-Werkzeug
  oder Python mit `encoding="utf-8"`.
- Vor jedem Build/Commit: `src\tests\validate.py` (alle Toleranzen ≤ 2 % – Vorgabe des Nutzers, auch für neue
  Analysearten) und `src\tests\gui_smoke.py ..\samples\platte_bohrungen.step` (nicht mit `winkel_verschraubt.step`).
- Nach Modul-Umbenennungen Numba-Cache (`*.nbi`, `*.nbc` unter `src`) löschen.
- Oberfläche: Glow-Design (Tokens in `gui/style.py`, Akzent `#59B233`), Aufbau wie SolidCraft (Menüband, Panels,
  Zeitleiste). Änderungen an der Oberfläche mit Bildschirmfotos prüfen.
- Pushen und Releases nur nach ausdrücklicher Zustimmung des Nutzers. Release: `build\build.ps1`, dann
  `build\release.ps1 -Notes docs\release-notes\vX.Y.Z.md`.
- Strömung (in Arbeit): Stand und nächste Phase in `docs/ROADMAP-CFD.md`, Phasenberichte in `docs/cfd/`.
  SU2 liegt in `_tools\su2` (setup.ps1). Tests: `src\tests\cfd_validate.py`, < 2 % gegen exakte Lösungen/Benchmarks,
  dazu `cfd_domain_test.py`, `cfd_mesh_test.py` (Netz), `cfd_run_test.py` (Rechnen), `cfd_fields_test.py`
  (Ergebnisfelder) und `gui_flow_smoke.py` (Strömungsoberfläche). Stand: Phase 0–5 und 4b fertig; als Nächstes Phase 6
  (Bewertung, Netzstudie). SST startet zweistufig (`run.START_ITERS`, siehe docs/cfd/PHASE4B.md).
  Düsen/Austritt ins Freie und Empfehlungen: docs/cfd/DUESEN.md, Test `cfd_advice_test.py`.
- `mesh_view.npz` speichert Knoten in mm, SU2 (`restart.csv`, `.su2`) rechnet in m.
- Nie `import vtk` (lädt alle VTK-Module, sprengt den Build) – gezielt aus `vtkmodules.vtkXxx` importieren. Braucht die
  EXE ein weiteres VTK-Modul: in `build/vtk_modules.txt` eintragen und mit `build\vtk_check.py <test>` prüfen.
- STL-Import: `src/tests/stl_test.py`; die EXE prüft STL im Selbsttest (`--selftest`).
- 3D-Druck: Druckeinstellungen/G-Code in `printing.py`, `gcode.py`; Tests `validate.py` (6b–6g) und `gcode_test.py`.
- Sprachen: Texte im Code deutsch, Englisch in `src/simcraft/locale/en.json` (`i18n.py` übersetzt an der
  Qt-Grenze). Neue Texte dort eintragen, `build\i18n_check.py` muss 0 melden; Oberfläche auf Deutsch und Englisch
  prüfen (`i18n.init("en"); i18n.install_qt()` vor dem Import von `main_window`). Tests laufen auf Deutsch.
- Einstellungen: `gui/settings_dialog.py` (Sprache, Design, Projektion, Threads, Updates, Zusatzpakete,
  SolidCraft-Pfad).
- Zusatzpakete: `addons.py` (Download aus eigenem GitHub-Release, Tag `addon-<id>-<ver>`, Vorabversion), Oberfläche
  `gui/addons_ui.py`, Test `addons_test.py` (`SIMCRAFT_ADDON_INDEX` statt GitHub). OpenFOAM: Paket bauen mit
  `build\make_addon_openfoam.py <Installer>` (installiert nach `src\addons\openfoam` und packt `dist\addons\*.zip`),
  hochladen mit `build\release_addon.ps1 -Id openfoam` (nur mit Zustimmung). Löser `cfd/openfoam.py`, Bericht
  `docs/cfd/OPENFOAM.md`.
- gmsh-Hilfsprozess (Issue 1): Vorschau und Rechennetz der Oberfläche laufen in `gmsh_worker.py` (eigener Prozess,
  EXE: `SimCraft.exe --gmsh-worker`), damit ein gmsh-Absturz SimCraft nicht mitreißt. Absturz testen mit
  `SIMCRAFT_GMSH_CRASH=all` oder `=3,7` (Flächen); Test `gmsh_worker_test.py`. Bericht `docs/issues/ISSUE-1.md`.
- Neue Abhängigkeiten in `LICENSES.md` eintragen (nur GPL-3.0-kompatibel).
- Updater: `updater.py` (GitHub-Releases, Austausch nach dem Beenden); Test `src/tests/updater_test.py`. Zum
  Testen `SIMCRAFT_FAKE_VERSION` (ältere Version vortäuschen) und `SIMCRAFT_UPDATE_DIR` (Testordner).
- Große Verformung: `solver._NonlinearStatic`, Kernel `elements.tet10_nl_batch`; Test `validate.py` 10 (Elastica).
- SU2-Konfiguration: Pfade mit `/` (`\` ist dort Zeilenfortsetzung). Fortschritt aus `history.csv` lesen, nicht aus
  der Bildschirmausgabe (in der Pipe blockweise gepuffert).
- Nach jeder Phase einen Bericht in `docs/cfd/` und den Status in der Roadmap pflegen.
- Nach jeder Version `CHANGELOG.md`, `docs/ENTWICKLUNG.md` (Entscheidungen, offene Punkte) und README pflegen,
  damit auf jedem Rechner der volle Zusammenhang im Repo steht.
