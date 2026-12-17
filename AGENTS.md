# AGENTS.md – guide for AI coding agents

This file tells AI agents (Claude Code, Codex, Copilot, Cursor, …) how to work on SimCraft. Humans: see
[CONTRIBUTING.md](CONTRIBUTING.md). Both apply; where they differ, this file is stricter.

## What SimCraft is

Portable FEM and CFD simulation for Windows (Python 3.12, PySide6, VTK/PyVista, gmsh, Numba, Intel MKL PARDISO,
SU2; OpenFOAM as optional add-on). Users unzip and run `SimCraft.exe` – no installation. Linear statics, modal,
steady thermal, large deformation, bolts/welds, 3D-print (FDM) material model with G-code import, internal/external
flow with SU2, nozzles/discharge into open space with OpenFOAM (downloaded on demand).

Start here: [README.md](README.md) (features), [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) (architecture,
conventions, decision log), [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md), [TODO.md](TODO.md).

## Environment

- Use the **portable Python only**: `_tools\python\python.exe` (create it with
  `powershell -ExecutionPolicy Bypass -File build\setup.ps1`). Never a system Python – package versions are pinned
  in `requirements.txt`, and the build depends on them.
- Run scripts from `src\` (e.g. `cd src; ..\_tools\python\python.exe tests\validate.py`).
- Set `PYTHONIOENCODING=utf-8` when capturing output (texts contain umlauts, Greek letters, superscripts).
- Windows only. Paths with `#` and spaces occur – quote them.

## Hard rules

1. **Never write `.py` files with PowerShell `Get-Content`/`Set-Content`/`Out-File`** (Windows PowerShell 5.1
   breaks UTF-8). Use your edit tool or Python with `encoding="utf-8"`.
2. **Tests before every commit** (all must pass):
   - `tests\validate.py` – FEM against analytical solutions. **Every tolerance ≤ 2 %**, also for new analysis
     types (maintainer's requirement). A new feature needs a new validation case.
   - `tests\gui_smoke.py ..\samples\platte_bohrungen.step` – GUI end to end.
   - Touching CFD: `cfd_validate.py`, `cfd_domain_test.py`, `cfd_mesh_test.py`, `cfd_run_test.py`,
     `cfd_fields_test.py`, `gui_flow_smoke.py`; OpenFOAM: `cfd_run_test.py rohr_of duese_frei_of` (needs the
     add-on: `build\make_addon_openfoam.py`). Touching STL/G-code/updater/add-ons: `stl_test.py`, `gcode_test.py`,
     `updater_test.py`, `addons_test.py`. Touching CAD import, preview or meshing: `gmsh_worker_test.py`,
     `mesh_repair_test.py`. Touching the assessment (`interpret.py`): `assess_test.py`.
3. **Never `import vtk`** – it loads all ~170 VTK modules and breaks the build size. Import from
   `vtkmodules.vtkXxx`. A new VTK module for the EXE goes into `build/vtk_modules.txt` (check with
   `build\vtk_check.py`).
4. **New Numba kernels must be added to `solver.warmup()`** (precompiled in the background at start).
5. SciPy submodules `ndimage, stats, optimize, interpolate, integrate, signal, fft …` are **excluded from the EXE**
   (`build/simcraft.spec`). Runtime code may use only `scipy.sparse`, `sparse.linalg`, `linalg`, `spatial`, `special`.
6. **GUI changes must be checked with a screenshot** (render the window with `widget.grab()`; set
   `Qt.WA_ShowWithoutActivating` so no window steals focus) – in German *and* English.
7. **Do not push, tag, or publish releases** unless the human you work for explicitly asks. Releases are made by
   the maintainer only (`build\build.ps1`, then `build\release.ps1`; add-ons `build\release_addon.ps1`).
   Never put add-on programs (OpenFOAM) into the SimCraft ZIP or into git (`addons/` is ignored).
8. No secrets, tokens, personal paths or personal data in code, tests, docs or commit messages.
9. After a module rename, delete the Numba cache (`*.nbi`, `*.nbc` under `src`).

## Code conventions

- **User-facing text is written in German in the code.** English (and future languages) come from
  `src/simcraft/locale/<lang>.json`; `simcraft/i18n.py` translates at the Qt boundary (labels, buttons, menus,
  tooltips, message boxes, combo boxes, log). Non-Qt output (3D view text, PDF report) calls `i18n.tr()`.
  - New or changed German text ⇒ add the English entry to `locale/en.json`. f-strings become templates with
    `{}` (`"Netz: {} Knoten"` → `"Mesh: {} nodes"`); keep placeholder count and order (`{0}`, `{1}` to reorder).
  - Check: `_tools\python\python.exe build\i18n_check.py` (static) and a run with
    `SIMCRAFT_LANG=en SIMCRAFT_I18N_MISSING=missing.txt` (texts actually shown).
  - Numbers in sentences: `i18n.num(x)` / `i18n.grp(n)` (decimal comma vs. point, thousands separator).
  - Never use a displayed text as a key; combo boxes return the German original via `currentText()`, but prefer
    `itemData`.
  - Avoid gluing plural endings onto words (`f"Ergebnis{'se' if n > 1 else ''}"`) – write both forms.
- Units inside SimCraft: mm, N, MPa, s, °C, W (SU2 works in m – convert at the boundary; `mesh_view.npz` is mm).
- SU2 config: paths with `/` (`\` is a line continuation there). Read progress from `history.csv`, not stdout.
- Code comments, docstrings, docs, commit messages and the changelog: **English**, short; explain *why*, not
  *what*. Only user-facing UI text stays German in the code (see above).
- UI design: "Glow" tokens in `gui/style.py` (accent `#59B233`), layout like SolidCraft (ribbon, panels,
  timeline). Use the tokens, no hard-coded colours.

## Where things are

| Area | Files |
|---|---|
| Geometry / CAD import | `geometry.py`, `cad_import.py` (STEP/IGES/BREP/STL, SolidCraft `.sc`) |
| Mesh, elements, assembly | `geometry.py` (gmsh), `elements.py` (Tet10 kernels, Numba), `assembly.py` |
| Solvers | `solver.py` (static, modal, thermal, `_NonlinearStatic` large deformation), `connectors.py` (bolts, welds) |
| Materials, 3D printing | `materials.py`, `printing.py` (infill homogenisation, G-code layout), `gcode.py` |
| Assessment, report | `interpret.py` (plain-language verdict), `report.py` (PDF) |
| CFD | `cfd/domain.py`, `cfd/mesh.py`, `cfd/run.py`, `cfd/su2.py`, `cfd/openfoam.py` (add-on solver), `cfd/fields.py`, `cfd/advice.py` |
| GUI | `gui/main_window.py`, `gui/viewer.py`, `gui/style.py`, `gui/settings_dialog.py` |
| App services | `settings.py`, `i18n.py`, `updater.py`, `addons.py` (on-demand add-ons), `gmsh_worker.py` (gmsh preview/meshing in a helper process), `project.py`, `selftest.py` (`SimCraft.exe --selftest`) |

## Definition of done

- Tests above pass; validation tolerance ≤ 2 %.
- GUI screenshots checked (DE + EN) if the UI changed; `build\i18n_check.py` shows no new missing strings.
- `CHANGELOG.md` updated (under the upcoming version); `docs/DEVELOPMENT.md` decision log / open points and
  `README.md` updated when behaviour changes; new known limitations go to `docs/KNOWN_ISSUES.md`.
- Commit message: first line `SimCraft x.y.z: <summary>` (or a plain summary for docs/chores), then bullet points.
  Mention AI assistance with a `Co-Authored-By:` trailer if your tool adds one.
