# SimCraft – notes for Claude

Portable FEM software for Windows (formerly "FEMSim"), owned by the user. Talk to the user in **German**; everything
written into the repository (code comments, docs, changelog, commit messages) is **English**.
Details: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) · history: [CHANGELOG.md](CHANGELOG.md) ·
next big project: [docs/ROADMAP-CFD.md](docs/ROADMAP-CFD.md).

General rules for all AI agents (also apply here): @AGENTS.md
This file adds the way of working with the maintainer.

## Environment
- Python only the portable one: `_tools\python\python.exe` (if missing: `build\setup.ps1`). Never a system Python.
- Git: `_tools\git\cmd\git.exe` if no Git is installed. For pushing with PortableGit set `$env:GCM_INTERACTIVE="auto"`.
- Repo: https://github.com/cortress/SimCraft (public, GPL-3.0, open to contributors; until 2026-12 "FEMSim").
  Commit author: cortress <cortress@users.noreply.github.com>. Contributions by others come as pull requests (CI:
  `.github/workflows/tests.yml`); issue list `docs/KNOWN_ISSUES.md`, tasks `TODO.md`.

## Rules
- **Never** write `.py` files with PowerShell `Get-Content`/`Set-Content` (PS 5.1 breaks UTF-8). Use the edit tool
  or Python with `encoding="utf-8"`.
- Before every build/commit: `src\tests\validate.py` (all tolerances ≤ 2 % – the user's requirement, also for new
  analysis types) and `src\tests\gui_smoke.py ..\samples\platte_bohrungen.step` (not with `winkel_verschraubt.step`).
- After module renames delete the Numba cache (`*.nbi`, `*.nbc` under `src`).
- UI: Glow design (tokens in `gui/style.py`, accent `#59B233`), layout like SolidCraft (ribbon, panels, timeline).
  Check UI changes with screenshots.
- Push and release only with the user's explicit consent. Release: `build\build.ps1`, then
  `build\release.ps1 -Notes docs\release-notes\vX.Y.Z.md`.
- Flow (in progress): status and next phase in `docs/ROADMAP-CFD.md`, phase reports in `docs/cfd/`.
  SU2 lives in `_tools\su2` (setup.ps1). Tests: `src\tests\cfd_validate.py`, < 2 % against exact solutions/benchmarks,
  plus `cfd_domain_test.py`, `cfd_mesh_test.py` (mesh), `cfd_run_test.py` (solving), `cfd_fields_test.py`
  (result fields) and `gui_flow_smoke.py` (flow UI). Status: phases 0–5 and 4b done; next is phase 6
  (assessment, mesh study). SST starts in two stages (`run.START_ITERS`, see docs/cfd/PHASE4B.md).
  Nozzles/discharge into open space and recommendations: docs/cfd/NOZZLES.md, test `cfd_advice_test.py`.
- `mesh_view.npz` stores nodes in mm, SU2 (`restart.csv`, `.su2`) computes in m.
- Never `import vtk` (loads all VTK modules, blows up the build) – import specifically from `vtkmodules.vtkXxx`. If the
  EXE needs another VTK module: add it to `build/vtk_modules.txt` and check with `build\vtk_check.py <test>`.
- STL import: `src/tests/stl_test.py`; the EXE checks STL in its self-test (`--selftest`).
- 3D printing: print settings/G-code in `printing.py`, `gcode.py`; tests `validate.py` (6b–6g) and `gcode_test.py`.
- Languages: UI texts in the code are German, English in `src/simcraft/locale/en.json` (`i18n.py` translates at the
  Qt boundary). Add new texts there; `build\i18n_check.py` must report 0; check the UI in German and English
  (`i18n.init("en"); i18n.install_qt()` before importing `main_window`). Tests run in German.
- Settings: `gui/settings_dialog.py` (language, theme, projection, threads, updates, add-ons, SolidCraft path).
- Add-ons: `addons.py` (download from its own GitHub release, tag `addon-<id>-<ver>`, pre-release), UI
  `gui/addons_ui.py`, test `addons_test.py` (`SIMCRAFT_ADDON_INDEX` instead of GitHub). OpenFOAM: build the package
  with `build\make_addon_openfoam.py <installer>` (installs to `src\addons\openfoam` and packs `dist\addons\*.zip`),
  upload with `build\release_addon.ps1 -Id openfoam` (only with consent). Solver `cfd/openfoam.py`, report
  `docs/cfd/OPENFOAM.md`.
- gmsh helper process (issue 1): preview and mesh of the GUI run in `gmsh_worker.py` (own process, EXE:
  `SimCraft.exe --gmsh-worker`) so a gmsh crash does not take SimCraft down. Test crashes with
  `SIMCRAFT_GMSH_CRASH=all` or `=3,7` (faces); test `gmsh_worker_test.py`. Report `docs/issues/ISSUE-1.md`.
- Add new dependencies to `LICENSES.md` (GPL-3.0-compatible only).
- Updater: `updater.py` (GitHub releases, replacement after exit); test `src/tests/updater_test.py`. For testing
  `SIMCRAFT_FAKE_VERSION` (pretend an older version) and `SIMCRAFT_UPDATE_DIR` (test folder).
- Large deformation: `solver._NonlinearStatic`, kernel `elements.tet10_nl_batch`; test `validate.py` 10 (elastica).
- SU2 configuration: paths with `/` (`\` is a line continuation there). Read progress from `history.csv`, not from the
  console output (block-buffered in the pipe).
- After each phase write a report in `docs/cfd/` and keep the status in the roadmap up to date.
- After each version update `CHANGELOG.md`, `docs/DEVELOPMENT.md` (decisions, open points) and the README, so the
  full context is in the repo on every machine.
