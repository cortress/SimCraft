# SimCraft – developer handbook

Everything you need to continue work on another machine: setup, code structure, tests, build, release, conventions
and the decisions taken so far.

## 1. Setting up a new machine

```powershell
git clone https://github.com/cortress/SimCraft.git
cd SimCraft
powershell -ExecutionPolicy Bypass -File build\setup.ps1      # portable Python 3.12.8 + packages into _tools\python
_tools\python\python.exe src\tests\validate.py                # must report "ALLE TESTS BESTANDEN" (all tests passed)
_tools\python\python.exe src\simcraft_app.py                  # start the program from source
```

- `_tools\` (Python, PortableGit, downloads), `dist\`, `release\` and `cache\` are **not** in git (too large, can be
  regenerated at any time). `setup.ps1` creates `_tools\python`; Git can be a normally installed one.
- Package versions are pinned in `requirements.txt` – this keeps results reproducible.
- At the first start Numba compiles the compute kernels (≈ 40 s), afterwards they come from the cache.

## 2. Structure

```
src/simcraft_app.py          entry point: splash screen, self-test (--selftest), main window
src/simcraft/
  __init__.py                version (__version__), unit system
  model.py                   study, boundary conditions (BC), material assignment – data classes, JSON
  materials.py               material library (metals, plastics, 3D print transversely isotropic), PrintSettings
  printing.py                3D printing: shell (walls, top/bottom layers) and infill per element/integration point,
                             G-code field (paths as boxes) and alignment in the printer
  gcode.py                   read G-code (Prusa/Orca/Bambu/Cura): paths, type, volume, header data, infill pattern
  cad_import.py              STEP/IGES/BREP, SolidCraft .sc via solidcraft-cli
  geometry.py                gmsh/OpenCASCADE: import (also STL), face IDs, Tet10 mesh, surface triangles per face
  mesh_repair.py             castings: close bad faces, remove self-intersections, lift flat and straighten distorted elements
  gmsh_worker.py             preview and mesh of the GUI in a helper process (a gmsh crash does not take SimCraft
                             down), preview face by face if needed; face mapping after the BREP detour
  elements.py                Numba kernels: Tet10 stiffness/mass/conduction, Tri6 surface loads
  assembly.py                parallel assembly (block CSR), PARDISO binding
  connectors.py              bolts (beam + RBE3) and welds, strength checks
  solver.py                  static, modal (shift-invert), thermal, thermal stress; result fields, reactions
  interpret.py               plain-language assessment (failure/narrow/safe/oversized), conclusion, stress-peak outliers
  report.py                  PDF report (off-screen pyvista → images, QTextDocument → QPdfWriter)
  project.py                 .simcraft file (ZIP: project.json + cad/), file association HKCU
  settings.py                settings.json next to the EXE, otherwise %APPDATA%\SimCraft
  fluids.py                  fluid library (air, water, glycol, hydraulic oil; SI units)
  cfd/su2.py                 flow: start SU2, configuration, read CSV/mesh markers, flow rate, control
  cfd/domain.py              flow domain: wind tunnel (AERO), cavity with caps / part as fluid (FLUID)
  cfd/mesh.py                flow mesh: tetrahedra + own prism layers (y⁺ calculator), levels, .su2
  cfd/run.py                 solve flow: SU2 configuration from the study, run with progress/stop, key figures
  cfd/openfoam.py            second solver OpenFOAM (add-on): mesh → OpenFOAM, simpleFoam in two stages, result in SU2 form
  addons.py                  add-ons: download from GitHub release, checksum, install/remove (addons\<id>)
  cfd/fields.py              flow fields for display: wall shear stress/y⁺, section, streamlines
  gui/convergence.py         live history (residual, c_D) in the "History" tab
  selftest.py                cantilever static/modal/thermal against hand calculation
  gui/main_window.py         main window: title bar, ribbon, panels, timeline, worker threads
  gui/viewer.py              3D view (pyvistaqt): face selection, results, animation, view cube, projection
  gui/style.py               Glow design as Qt stylesheet (all colours/radii as tokens, themes dark/light)
  gui/icons.py               outline icons as SVG strings
src/tests/validate.py        validation against hand calculations (mandatory before every build)
src/tests/gui_smoke.py       GUI test (loads CAD, solves, checks display, PDF, project file)
src/tests/assess_test.py     assessment: stress-peak outliers, straightening of distorted elements
src/tests/cfd_validate.py    flow against exact solutions/benchmarks (pipe, cylinder, sphere), < 2 %
src/tests/cfd_bench.py       SU2 timing (threads, preconditioner, multigrid, convergence)
src/tests/cfd_domain_test.py flow domain (volume, end faces, boundary groups)
src/tests/cfd_mesh_test.py   flow mesh (y⁺ calculator, volume, cells positive, layers, markers, SU2 reads it)
src/tests/cfd_run_test.py    solve flow via run.py (sphere, pipe < 2 %; pipe bend, body turbulent plausible)
src/tests/cfd_fields_test.py result fields (τ_w pipe < 2 %, c_p sphere, section, streamlines; needs cfd_run_test)
src/tests/stl_test.py        STL import: STL against STEP/hand calculation < 2 %, fine STL, sliver cylinder, error cases
build/vtk_modules.txt        VTK modules of the portable version; build/vtk_check.py blocks all others in a test run
src/tests/gui_flow_smoke.py  flow GUI test (studies, boundary conditions, domain, mesh, saving)
build/make_flow_samples.py   samples/rohrbogen.step, samples/koerper.step
build/setup.ps1              set up the development environment
build/build.ps1              validate → PyInstaller → dist\SimCraft → EXE self-test
build/release.ps1            pack ZIP, push tag, create GitHub release with ZIP
build/simcraft.spec          PyInstaller configuration
build/make_icon.py, make_samples.py   create icon and sample parts
samples/                     platte_bohrungen.step, winkel_verschraubt.step
docs/                        this handbook, flow roadmap (+ docs/cfd/ phase reports), release notes
_tools/su2/                  SU2_CFD.exe 8.6.0 (OpenMP), downloaded by setup.ps1, not in git
```

**Internal units:** mm, N, s, t (tonne), MPa, mJ, mW, K. Input/display in common units (kg/m³, W/(m·K) …),
conversion in `materials.py`.

**Data flow:** CAD → `geometry` (mesh + face IDs) → study (`model`) → `solver` (assembles with `elements` +
`assembly`, solves with PARDISO) → result (`fields`, `summary`, `reactions`, `connectors`) → `interpret.assess` →
display (`viewer`) / PDF (`report`) / export (VTU, CSV).

**Computing in threads:** meshing and solving run in `QThread` workers (`main_window`), the UI stays responsive.
A background thread warms up the Numba kernels at start (`w._warm`).

## 3. Tests

```powershell
cd src
..\_tools\python\python.exe tests\validate.py                                    # hand calculations, tolerance ≤ 2 %
..\_tools\python\python.exe tests\gui_smoke.py ..\samples\platte_bohrungen.step  # complete GUI
..\_tools\python\python.exe tests\gcode_test.py                                   # 3D-print G-code
..\_tools\python\python.exe tests\gmsh_worker_test.py                             # gmsh helper process, forced crashes
..\_tools\python\python.exe tests\assess_test.py                                  # assessment, stress peaks
```

The tests print German summaries ("ALLE TESTS BESTANDEN" = all tests passed, "FEHLER" = failure), because the
program's source language for messages is German.

- **Accuracy target: ≤ 2 % deviation for all validations** (the user's requirement, also for future analysis types
  such as flow). Currently the largest deviation is 1.02 % (cantilever deflection, support prevents lateral
  contraction).
- Flow: `..\_tools\python\python.exe tests\cfd_validate.py` (all cases, about 10 min) or single cases with mesh
  parameters, e.g. `rohr=0.35` or `zylinder=0.0005,0.005`. Results and findings: [cfd/PHASE0.md](cfd/PHASE0.md).
- Flow domain, mesh and GUI: `tests\cfd_domain_test.py`, `tests\cfd_mesh_test.py [grob|mittel|fein] [--su2]`,
  `tests\gui_flow_smoke.py [image folder]`. Whole chain STEP → mesh → SU2: `cfd_validate.py rohr_netz=coarse
  kugel_netz=medium` (levels coarse/medium/fine; results in [cfd/PHASE3.md](cfd/PHASE3.md)).
- Run `gui_smoke.py` **with `platte_bohrungen.step`**: `winkel_verschraubt.step` consists of separate bodies (gap);
  without bolts it is statically indeterminate and the computation stops – that is correct.
- For UI changes also check screenshots (load the window by script, `w.grab().save(...)`).

## 4. Build and release

```powershell
powershell -ExecutionPolicy Bypass -File build\build.ps1          # → dist\SimCraft\SimCraft.exe, self-test
Copy-Item samples dist\SimCraft\ -Recurse -Force
# version raised in src\simcraft\__init__.py, CHANGELOG.md updated, docs\release-notes\vX.Y.Z.md written, committed, pushed:
powershell -ExecutionPolicy Bypass -File build\release.ps1 -Notes docs\release-notes\vX.Y.Z.md
```

- The ZIP is ≈ 280 MB (VTK, Qt, MKL). GitHub allows up to 2 GB per release file.
- Add-ons (OpenFOAM) do **not** belong in the ZIP: `build\make_addon_openfoam.py <OpenFOAM-v2606-windows-mingw.exe>`
  builds `dist\addons\SimCraft-Addon-OpenFOAM-<ver>-win64.zip` (needs `pip install py7zr` once),
  `build\release_addon.ps1 -Id openfoam` uploads it as a separate pre-release. New package version: raise
  `version`/`tag`/`asset` in `addons.CATALOG` – users then see "Update".
- `release.ps1` gets the token from the Git Credential Manager (`git credential fill`). One `git push` with sign-in in
  the browser is enough. With PortableGit set `GCM_INTERACTIVE=auto`.

## 5. Conventions and pitfalls

- **Never edit Python files with PowerShell `Get-Content`/`Set-Content`** – Windows PowerShell 5.1 breaks UTF-8
  (umlauts, σ, τ). Use an editor or Python with `encoding="utf-8"`.
- After renaming modules **delete the Numba cache** (`*.nbi`, `*.nbc` under `src`), otherwise
  `ModuleNotFoundError` from the old cache.
- Comments, docstrings, docs and commit messages in English; identifiers in English. UI texts in the code are German
  with real umlauts (source language of the UI), English in `locale/en.json`.
- Qt labels with `&` need `&&` ("Lasten && Lager").
- VTK windows cannot have rounded corners → keep the viewport frame square.
- Design: "Glow" (dark surfaces, one green accent `#59B233`, white primary buttons, concentric radii, outline icons
  stroke 1.8). All values as tokens in `gui/style.py`. UI layout like SolidCraft.
- Light theme: `style.THEMES["light"]`, `style.set_theme()` switches the module values. Other modules therefore
  always read colours as `style.X` at run time (never `from .style import X`), foreground with opacity via
  `style.fg(alpha)`. Set icons with `icons.set_icon()` so that `refresh_icons()` redraws them on switching.
  Setting `theme` in settings.json.
- Commit messages in English: first line "SimCraft x.y.z: keywords", bullet points below.

## 6. Decisions (history)

| Date | Decision | Reason |
|---|---|---|
| 2026-12-09 | Portable Python stack, no installation | the program must run from a folder/USB stick |
| 2026-12-09 | Analyses: linear static, modal, steady thermal (+ thermal stress) | scope of v0.x |
| 2026-12-09 | Tet10 (quadratic), gmsh HXT, Numba, PARDISO | accuracy on curved faces, all cores |
| 2026-12-09 | SolidWorks only via STEP export | `.SLDPRT` is a closed format |
| 2026-12-09 | SolidCraft `.sc` automatically via `solidcraft-cli` | the user's own CAD |
| 2026-12-09 | 3D print transversely isotropic with layer-adhesion criterion | FDM parts fail between the layers |
| 2026-12-09 | No contact: touching bodies are bonded | linear solver, contact would be nonlinear |
| 2026-12-09 | Renamed to **SimCraft**, UI like SolidCraft, Glow colours stay | the user's wish (v0.3.0) |
| 2026-12-09 | Project file `.simcraft` with embedded CAD | one file to pass on |
| 2026-12-09 | Animation only 0 → full load | more realistic than ± |
| 2026-12-09 | All validations ≤ 2 % | the user's requirement |
| 2026-12-09 | Flow: integrate SU2 instead of an own solver | see [ROADMAP-CFD.md](ROADMAP-CFD.md) |
| 2026-12-09 | Phase 0 → GO: SU2 8.6.0 **OpenMP** build (no MPI), gmsh writes `.su2` directly | portable, all cores, < 2 % in all cases ([PHASE0](cfd/PHASE0.md)) |
| 2026-12-09 | Flow evaluation (flow rate, Δp) computed from the restart CSV instead of SU2's `Avg_Massflow` | SU2 value in the pipe implausible |
| 2026-12-09 | Volume-flow inlet is controlled by SimCraft (inlet velocity scaled) | incompressible SU2 has no mass-flow inlet; boundary nodes stick |
| 2026-12-09 | Cavity openings: the user clicks the planar end face, cap = largest inner contour | in the CAD there is no face to click at an opening |
| 2026-12-09 | Flow domain in its own gmsh model, faces mapped geometrically after re-reading the BREP | the part model stays untouched; tags are not stable after Boolean operations |
| 2026-12-09 | Flow direction initially only along ±X/±Y/±Z | simple channel; angle of attack later |
| 2026-12-09 | Create prism layers ourselves (normals, ray test, smoothing), gmsh HXT fills the core | `extrudeBoundaryLayer` fails at seams; no snappyHexMesh needed ([PHASE3](cfd/PHASE3.md)) |
| 2026-12-09 | Layers fade out in gaps/contact points (pyramids/tetrahedra) instead of aborting | real parts always have gaps; the rest keeps its layers |
| 2026-12-09 | Mesh proof < 2 % from level "medium"; "coarse" is for trying out | sphere coarse 2.37 %, medium 1.44 % |
| 2026-12-09 | Aero stop by Cauchy criterion on c_D (10⁻⁴), internal flow by relative residual drop | −24 % time at +0.02 % c_D ([PHASE4](cfd/PHASE4.md)) |
| 2026-12-09 | SST: Venkatakrishnan limiter (coefficient 20), adaptive CFL; laminar unchanged without limiter | MUSCL without limiter diverges at y⁺≈1 cells; 0.05 makes it 1st order |
| 2026-12-10 | STL: rebuild the surface with gmsh when meshing (classifySurfaces with reparametrisation + createGeometry), assign surface pieces to the crease-angle faces by centroid | own edge refinement hangs at sliver fans, VTK decimation creates slivers → HXT crash/Delaunay hangs; reparametrisation handled all test cases in < 1 s (fine: 20 s). Important: do not delete the STL mesh before createGeometry |
| 2026-12-10 | SST in two stages: 400 it. Barth-Jespersen, then Venkatakrishnan 20 (restart) | Venkatakrishnan alone runs into a wrong field in the pipe bend (outlet 5× inlet at a good residual), Barth-Jespersen alone too sluggish (body c_D 0.55 instead of 0.29). Pipe bend now 600 it., mass balance 0.5 % ([cfd/PHASE4B.md](cfd/PHASE4B.md)) |
| 2026-12-10 | Discharge into open space: ambient box, plug 3 × inlet radius upstream, boundary as SU2 far field with 1 % of the inlet velocity | curved outlets (sprinkler slot) cannot be capped; a pressure outlet on the ambient boundary diverged (backflow). Far field does not diverge, but does not converge for the sprinkler either (mass balance open) – status: experiment ([cfd/NOZZLES.md](cfd/NOZZLES.md)) |
| 2026-12-14 | 3D view: MSAA (8 samples) instead of SSAA; position the legend ourselves | SSAA blurs VTK text; pyvista `map_loc_to_pos` uses the height as width for "right" (legend cut off) |
| 2026-12-14 | Light design as a second theme with switch, colours only via tokens | the user's wish; tokens were already central, the rest (3D view, icons, chart) followed |
| 2026-12-10 | Mesh per face by gap (classes h/2^k), exclude quiet faces by Darcy estimate (k = d²) | uniformly fine: 16.5 million cells; threads/knurls are narrow but hardly flowed through; pure potential flow ran through fit gaps |
| 2026-12-14 | Languages: source texts German, translation at the Qt boundary (patched setters/constructors) from JSON, templates for f-strings, splitting of composed texts | ~1100 texts, many in tables/data structures instead of at call sites – explicit `tr()` everywhere would be a risky big rework; German stays unchanged (no hooks). Combo boxes still give the code the German text |
| 2026-12-14 | Licence GPL-3.0-or-later | the EXE contains gmsh (GPL-2.0+), PySide6 (LGPL-3), SU2 (LGPL-2.1) – GPL-3 is compatible with all |
| 2026-12-14 | Updater: GitHub API without token, download + unpack in the program folder, replacement by PowerShell script after exit | the repo is public; unpack beforehand so the replacement is just renaming (same drive, seconds); a running EXE cannot replace itself; the script detaches from the job (CREATE_BREAKAWAY_FROM_JOB), otherwise it ends with SimCraft |
| 2026-12-14 | Large deformation: total Lagrange + St. Venant–Kirchhoff, Newton with load steps, PARDISO indefinite | large rotations at small strains (plastics/metals fail at a few %); D matrices incl. 3D print stay valid; indefinite because the tangent is not positive definite near stability limits |
| 2026-12-14 | Failure state for large deformation by secant on g = 1/SF | stress does not grow proportionally to the load; linear scaling gave 0.93 instead of 1 |
| 2026-12-14 | 1:1 view at SF < 1 limited to the failure load (deformation and values × SF_min) | linear kinematics distorts large displacements; beyond the failure load every shape is fictitious |
| 2026-12-14 | 3D print: thermal expansion load and conduction of mixed elements per integration point | same material distribution as the stiffness, otherwise spurious stresses; shell/infill across the layers in series |
| 2026-12-14 | Infill conducts heat: (1−r)·k_air + r·(2+r)/3·k | Lemlich factor 2/3 for wall structures; air 0.026 W/(m K) is not negligible for plastics. Approximation, not measured |
| 2026-12-14 | G-code: build direction automatic (24 orientations), exact point–triangle distance, one KD tree over triangle centroids | a user part was printed with X up; sampled distance too coarse for large parts |
| 2026-12-14 | G-code: check all elements with solid paths at 64 points | real paths leave gaps (~10 %); an 11-point pre-sieve took them as full |
| 2026-12-14 | G-code: shell = point lies in a solid path (box), no density grid | a 0.2 mm grid smeared the paths over the part surface, 7 % shell missing; now exact 1.3 % |
| 2026-12-15 | OpenFOAM as add-on for discharge into open space, SU2 stays the main solver and built in | SU2 is more accurate on SimCraft meshes (pipe 0.99 % vs. 1.85 %, sphere 1.44 % vs. 2.77 %) and uses all cores; OpenFOAM converges for the sprinkler (pressure boundary with backflow), but is 209 MB and single-core – not everyone needs it |
| 2026-12-15 | Add-ons as separate pre-releases in the same repo, download to `addons\<id>` | no second server; a pre-release does not disturb the updater's `/releases/latest`; the folder survives updates |
| 2026-12-15 | OpenFOAM on polyDualMesh, result as SU2 `restart.csv` per node | tetrahedra cell-centred +18 % wall friction; polyhedra per node fit the nodal evaluation; cell→node mapping via centres (boundaries reordered) |
| 2026-12-15 | OpenFOAM in two stages: upwind without convergence criterion, then linearUpwind; laminar without limiter + SIMPLEC | the sprinkler diverges with 2nd order from the start; upwind "converges" too early (pipe 9.8 %); limiter 5 % |
| 2026-12-15 | gmsh preview and GUI mesh in a helper process (issue 1), exchange via files | an access violation in gmsh took SimCraft down; caught in the same process gmsh stays damaged. Import and merging stay in the main process (no crash observed there, otherwise double loading time) |
| 2026-12-15 | Map faces/bodies after the BREP detour by content + centroid | gmsh does not number stably after `gmsh.write`/`importShapes` (2746 faces: 1204 different) |
| 2026-12-15 | Surface mesh with one thread (`Mesh.MaxNumThreads2D = 1`), preview with minimum size | parallel 2D fails/crashes on large assemblies, with 1 thread error-free in 16 s; BSpline faces without minimum size over 1 million triangles |
| 2026-12-14 | G-code position by search (8 orientations × box centre), choice by mean, display median | the median does not see small features (lettering); mean capped at 3 mm against outliers |
| 2026-12-14 | 3D print: shell/infill geometric per element, at the boundary material per integration point (64) | Voigt mixing per element was 2–4 % too soft (shell strands interrupted by soft mixed elements); smoothing helped tension, hurt bending |
| 2026-12-14 | Infill homogenised with guide values per pattern, f = c·ρⁿ·(1−ρ⁴)+ρ⁴ | no path model needed, 100 % = solid; uncertainty of infill values ±20 %, shell usually governs |
| 2026-12-10 | gmsh `AbortOnError=1` around `generate(3)` | after an HXT exception gmsh otherwise meshes nothing more in the process |
| 2026-12-10 | Internal flow: 5 % turbulence intensity at the inlet, aero 1 % | with 1 % the turbulence decays in a straight pipe after ~20 D (Δp/L 80 % of Blasius) |
| 2026-12-10 | Flow results in the project (domain, mesh, result under `flow/<study>/`) | SU2 computes for minutes; the project gets larger (coarse mesh a few MB) |
| 2026-12-10 | Portable version: no `import vtk`, VTK module list in `build/vtk_modules.txt`; MKL only AVX2 + def | 1.25 GB → 815 MB; requires an AVX2 CPU. Without mkl_def PARDISO crashes, VML is not needed |
| 2026-12-09 | Wall shear stress/y⁺ computed from the prism layers (2nd order) instead of SU2 surface output | no second output file type; exact in the parabolic profile, τ_w pipe 1.32 % |
| 2026-12-09 | Aero result in a window around the part (1 L / 2.5 L / 0.75 L), start normal to the section | the whole channel makes the part a dot; the iso view hides it |
| 2026-12-09 | Extend outlets by 5 D_h, measure pressure at the part opening | backflow at the pressure outlet behind bends made SU2 unstable |
| 2026-12-09 | Mark a fluid result with > 5 % mass-balance error as "unusable" | non-converged fields gave e.g. −23 bar |
| 2026-12-09 | Fixed floor with prism layers instead of wall function | without layers the SST floor boundary layer clogs the channel; wall functions crash |
| 2026-12-16 | Repair self-intersections in the surface mesh ourselves, volume mesh from an own discrete hull model | other mesh sizes, algorithms and OCC repair did not help for castings; gmsh remeshes empty faces of the CAD model in the 3D step and tears the hull open |
| 2026-12-16 | Straighten quadratic elements whose Jacobian ratio min/max < 0.2 | mid-nodes projected onto the CAD at small fillets produced single-node stress peaks (5,859 MPa next to 950 MPa) and a false "failure" verdict |
| 2026-12-16 | Isolated single-node peaks (> 1.5 × all neighbours) are reported and left out of the verdict, not silently removed; colour scale ends at the 99.9 % value | dropping the top values blindly would hide real notch peaks and depend on mesh size; real notch stresses rise over several nodes |
| 2026-12-17 | Project language English (docs, comments, changelog, commits); UI source texts stay German with `en.json` | easier for contributors; switching the UI source language would be a large, risky rework with no benefit for users (the app is bilingual already) |

## 7. Open points

Public issue list with IDs: [KNOWN_ISSUES.md](KNOWN_ISSUES.md); tasks: [TODO.md](../TODO.md).

- View cube tested only by script and screenshot, not with a real mouse.
- File association `.simcraft` works only from the EXE (not when started from source).
- Assessment thresholds are rules of thumb for static load; fatigue and buckling are not checked.
- Large deformation: no yielding/fracture (material stays elastic), no follower loads (pressure does not rotate),
  no arc-length method (the computation stops beyond a snap-through), no contact. Computing time about 5–20 × linear
  (bracket 30 k elements: 55 s instead of 5 s).
- Flow: phases 0–5 and 4b completed. Next step **phase 6 (assessment, mesh study)** – [ROADMAP-CFD.md](ROADMAP-CFD.md).
- Turbulent checks: straight pipe against Blasius (measured correlation, tolerance 8 %) and pipe bend on mass
  balance. Reference cases with exact solutions (flat plate, NACA 0012) are missing. Behind bluff bodies the steady
  computation oscillates; forces are averaged.
- Mesh: bodies lie exactly on the floor (acute angles, layers fade out there) – possibly a small gap in phase 2.
- SU2's `Avg_Massflow` in the pipe is implausible – cause not found (SimCraft integrates the flow rate itself).
- 3D print and temperature: material values apply at room temperature, a temperature-dependent Young's modulus is
  missing (only a warning above the service temperature). Conduction and thermal expansion isotropic (across the
  layers slightly different in reality); stress recovery in mixed elements with the element mean.
- Large assemblies (issue 1): import and merging (`occ.fragment`) still run in the main process, single-threaded and
  without cancel (37 bodies 140 s, 342 bodies ~120 s, 73 bodies over 15 min). The flow domain (`cfd/domain.py`)
  also still meshes in the main process. Report [issues/ISSUE-1.md](issues/ISSUE-1.md).
- A user STL (Bambu part) cannot be meshed at 2.5 mm, at 2.0 mm it can (gmsh "unable to find").
- Multigrid (`MGLEVEL`) not measured; Cauchy, CFL and threads measured ([cfd/PHASE4.md](cfd/PHASE4.md)).
- **Sprinkler not reliable with SU2** (residual stalls, mass balance open); with the OpenFOAM add-on it converges
  (mass balance 0.00 %) – [cfd/OPENFOAM.md](cfd/OPENFOAM.md). Open: OpenFOAM single-core only (MS-MPI would need admin
  rights), 3.8 % on a coarse SimCraft mesh (medium 1.85 %), the polyhedral mesh fails at squeezed wall layers (then
  the original mesh), the OpenFOAM source archive is only linked, not hosted by us.
- Nozzles: layers in the narrowest gaps (class ≥ 2) are dropped where they cut small fillets (tetrahedra there).
  Cause: layer surfaces intersect, gmsh reports the point only on stdout.
- Flow rate from nodal values on coarse boundary meshes ~1 % inaccurate (mass-balance check with 2 %).
- 3D print: infill values per pattern are literature guide values, not measured. Stresses and layer SF in boundary
  elements from proportionally mixed values (stiffness per integration point). Layer height only acts via the
  thickness of the top/bottom layers, not on strength.
- G-code: path direction (anisotropy of walls/layers) is not used, only where material is. Over-extrusion above
  100 % does not count. Several parts on one plate: position via the box of all paths – then it does not fit (warning
  from 0.6 mm). Scaling in the slicer is not detected. Checked only with the user's Cura and Bambu files and synthetic
  G-code (Prusa/Orca only synthetic). Rotationally symmetric parts: all rotations equally good, then only the build
  direction counts. Computing time rises because almost all shell elements need integration per point (Bambu part
  105 k elements: 76 s instead of ~45 s).

## 8. Hand-over / continuing (status 2026-12-10, phase 4b and rest of phase 5 done)

Last status: flow phases 0–5 and 4b done, all tests green (`validate.py`, `gui_smoke.py`, `cfd_domain_test.py`,
`cfd_mesh_test.py grob --su2`, `cfd_run_test.py`, `cfd_fields_test.py`, `gui_flow_smoke.py`, `stl_test.py`).
On the other machine:

```powershell
git pull
powershell -ExecutionPolicy Bypass -File build\setup.ps1     # fetches Python and SU2 into _tools if needed
cd src
..\_tools\python\python.exe tests\gui_flow_smoke.py          # check the flow GUI
..\_tools\python\python.exe simcraft_app.py                  # e.g. open samples\rohrbogen.step, study "Flow"
```

Next work, in this order:
1. **Phase 6 – assessment:** mesh study (3 levels, Richardson), validity (Re, y⁺, convergence), separation, forces per
   part face. Result fields in `cfd/fields.py` (y⁺ in `FlowResult.y_plus`, ζ in `FlowResult.zeta`).
2. Turbulent reference cases with exact solutions (flat plate, NACA 0012 from NASA TMR).

Important entry points:
- `simcraft/cfd/domain.py` (`build`, `FlowDomain.groups`)
- `simcraft/cfd/mesh.py` (`build`, `FlowMesh`, `layer_spec`, `mesh_sizes`)
- `simcraft/cfd/advice.py` (`recommend`, `apply`: recommendations; report [cfd/NOZZLES.md](cfd/NOZZLES.md))
- `simcraft/cfd/run.py` (`make_config`, `solve`, `evaluate`, `FlowResult`, `assess`)
- `simcraft/cfd/su2.py` (`inc_base`, `run` with `on_history`/`stop`, `regulate_inflow`, `flow_rate`)
- `gui/main_window.py` (`build_domain`, `build_flow_mesh`, `run_flow`, `stop_flow`, `_show_flow_result`)
