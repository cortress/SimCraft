# Changelog

Format: newest version on top. Every version has a GitHub release with a portable ZIP (`SimCraft-x.y.z-win64.zip`,
up to 0.2.0 `FEMSim-x.y.z-win64.zip`).

## Unreleased

- Repository language is now English: documentation, changelog, release notes, code comments and docstrings. UI texts
  stay German in the code with the English translation in `locale/en.json`.
- English UI: the assessment conclusion is now translated completely (composed sentences were split at the wrong
  place and stayed German).

## 0.10.4 – 2026-12-16

- Assessment: single nodes whose stress is more than 1.5 times above all their neighbours count as outliers. They are
  reported as "Isolated stress peak" (with value); the verdict uses the value without them. Test `assess_test.py`.
- Castings: strongly distorted quadratic elements are straightened; they produced single spurious stresses (e.g.
  5,900 MPa next to 950 MPa) and thus a wrong "failure" assessment.
- Result display: if single peaks lie far above the rest, the colour scale ends at the 99.9 % value; a note names the
  peak.

## 0.10.3 – 2026-12-16

- New material **ductile cast iron EN-GJS-400-15** (ductile, minimum safety factor 1.5).
- STL parts are meshed directly as quadratic again, as up to 0.10.1; the change in 0.10.2 was only needed for CAD
  castings.

## 0.10.2 – 2026-12-16

- **Meshing castings** (`simcraft/mesh_repair.py`): a tiny leftover face that gmsh cannot mesh no longer prevents the
  mesh of the whole part; it is closed from its boundary nodes.
- **Wrongly meshed faces detected:** gmsh filled some cylinder faces on the wrong side of the boundary without an
  error (9510 instead of 2398 mm²). Every face is now compared with the CAD and remeshed if it deviates; if it stays
  suspicious, its number is in the log.
- **Intersections in the surface mesh** ("HXT 3D mesh failed"): at narrow gaps triangles intersect, fold or touch.
  SimCraft finds them, cuts them out together with their neighbours and closes the hole again; the volume mesh is
  then built from this shell in a separate gmsh model, and the mid-nodes go back onto the CAD surface. Also works for
  several bodies with shared contact faces. Four castings (2229–3957 faces) now mesh at all tested sizes.
- **Finer display of large parts:** up to 20 bodies and 5000 faces 36 instead of 6 segments per full circle; holes
  looked hexagonal before. Wrongly filled or unfilled faces are repaired in the display too.
- **Very flat elements** are raised (corner nodes moved by a few percent of the shortest edge); otherwise the
  equation system could not be solved (PARDISO -4).
- Meshing is linear; only the finished volume mesh becomes quadratic. Inverted elements are straightened instead of
  using the gmsh optimisation, which crashed on castings.
- The helper process meshes the original STEP/IGES file; the BREP copy only as a fallback and with a time limit (gmsh
  hung on the copy of a casting).
- Test `tests/mesh_repair_test.py`, also in CI.

## 0.10.1 – 2026-12-15

- **Large STEP assemblies no longer crash** ([Issue 1](https://github.com/cortress/SimCraft/issues/1)): gmsh
  triangulates the preview and creates the analysis mesh in a helper process (`simcraft/gmsh_worker.py`, EXE:
  `SimCraft.exe --gmsh-worker`). If gmsh crashes, SimCraft stays open: the preview is then created face by face in
  several helper processes, crashing faces are missing in the view and reported with their number in the log; for the
  analysis mesh a message with a remedy appears. Faces and bodies are mapped after the BREP detour via content and
  centroid (gmsh renumbers up to 44 % of the faces there).
- **Surface mesh with one thread** (`Mesh.MaxNumThreads2D = 1`, volume mesh still parallel): the parallel surface
  meshing of gmsh 4.15 fails on large assemblies ("unable to find", "Identical points") or crashes.
- **Preview in groups and coarser:** faces are triangulated in groups of 64 (large models in 4 helper processes in
  parallel); if a group fails it is halved, if gmsh crashes or a face hangs longer than 60 s it is retried alone or
  skipped. Large assemblies get a coarser preview (minimum size, boundary size not carried into the interior). 37
  bodies/2746 faces: before error or crash, now 40,000 triangles in 27 s, all faces present. 342 bodies/12,792 faces:
  893,000 triangles in 5 min, 152 faces skipped and reported.
- Message for a failed analysis mesh ("HXT 3D mesh failed" etc.) is understandable and names a remedy.
- The EXE self-test checks preview and mesh via the helper process.
- Test `tests/gmsh_worker_test.py` (forced access violation in the helper process via `SIMCRAFT_GMSH_CRASH`, mapping of
  swapped face numbers, mesh and STL via the helper process); also in CI.

## 0.10.0 – 2026-12-15

- **Add-ons:** large programs not needed by everyone are downloaded from GitHub on demand (File › Settings › Add-ons:
  install / update / remove with progress). Separate GitHub release per package (pre-release, tag
  `addon-<id>-<version>`), size and SHA-256 checked, only paths inside the package folder, atomic replacement via
  `.new`/`.old`. Folder `addons` next to the EXE; updates leave it in place. `simcraft/addons.py`,
  `gui/addons_ui.py`, test `tests/addons_test.py`.
- **OpenFOAM as second flow solver (add-on, 50 MB download):** computes nozzles and sprinklers discharging into open
  space, where SU2 does not converge (sprinkler 2 l/min: mass balance 0.00 % instead of 66 % off). Pressure boundary
  with backflow (`totalPressure`), exact flow rate (`flowRateInletVelocity`), polyhedral mesh around the nodes
  (polyDualMesh; on tetrahedra otherwise 18 % too much wall friction), two stages robust → accurate. Result in SU2
  form, so evaluation, fields and display stay the same. One processor core (MS-MPI would need admin rights).
- Flow card: **Solver** automatic / SU2 / OpenFOAM. Automatic = OpenFOAM for discharge into open space if installed;
  without the package SimCraft recommends it once. External flow always computes with SU2. The key-figure table names
  the solver.
- Package build `build/make_addon_openfoam.py` (from the official Windows installer, without running it; 65 of 414
  files, 209 MB instead of 650 MB), upload `build/release_addon.ps1`. Report `docs/cfd/OPENFOAM.md`.
- Convergence with OpenFOAM also via the key figure: inlet pressure fixed to 0.2 % over 100 iterations (residuals
  stall at 10⁻⁵ for jets into open space).
- Tests: `cfd_run_test.py rohr_of` (Hagen-Poiseuille 1.85 %, medium mesh), `duese_frei_of` (mass balance 0.00 %;
  discharge coefficient coarse 0.82, medium 0.87, expected ~0.9 – KI-26). `duese_frei` (SU2) now checks that the
  unconverged result is marked as unusable (it was already 89 % off in 0.9.0).
- Recommendations in the Flow card: headings now in English too.
- Licences: `LICENSES.md` section "Optional add-ons" (OpenFOAM GPL-3.0 with source link, GCC runtime, winpthreads,
  zlib, Scotch, METIS; MS-MPI not included). `CONTRIBUTING.md`/`AGENTS.md`: add-ons.

## 0.9.0 – 2026-12-14

- **English UI:** File › Settings › Language (automatic by Windows language, German, English). Texts in the code stay
  German; `simcraft/i18n.py` translates at the Qt boundary (labels, buttons, menus, tooltips, messages, combo boxes,
  log) from `simcraft/locale/en.json` (~1100 entries, templates for f-strings with `{}`), plus 3D view and PDF report.
  Numbers per language (0,5 / 0.5; 66.230 / 66,230). `build/i18n_check.py` finds texts without translation;
  `SIMCRAFT_I18N_MISSING` logs them at run time.
- **Settings dialog** (File › Settings …, Ctrl+,): language, theme, projection at start, threads for solver/meshing,
  automatic updates, SolidCraft path, file association; restart on request.
- **Open source:** licence GPL-3.0 (`LICENSE`), third-party licences and acknowledgements in `LICENSES.md` (also in the
  EXE and in the "About SimCraft" note). For contributors: `CONTRIBUTING.md`, `AGENTS.md` (guide for AI agents),
  `CODE_OF_CONDUCT.md`, `SECURITY.md`, `TODO.md`, `docs/KNOWN_ISSUES.md` (issue list with IDs), issue and PR
  templates, GitHub Actions tests (`.github/workflows/tests.yml`).

## 0.8.0 – 2026-12-14

- **Automatic updates:** at start (after 4 s, in the background) the EXE checks the newest release on GitHub
  (`cortress/SimCraft`, public, no login). If it is newer, it downloads the ZIP into `_update` in the program folder,
  checks size and SHA-256 and unpacks it. "Update x.y.z – restart" appears at the top right; otherwise the update is
  applied on exit. A helper script swaps `SimCraft.exe`, `_internal`, `samples`, `su2` and `README.md` by renaming
  after exit (seconds), clears the Numba cache and restarts. `settings.json` and own files stay; on an error (file
  locked) it restores the old state (`_update\update.log`).
- File menu: "Check for updates …" and "Update automatically at start" (can be switched off).
- No write permission in the program folder or too little space: no update, note on the manual check.
- Test `src/tests/updater_test.py` (small test release, replacement, fallback); the EXE self-test checks HTTPS.
- The repo is now called `cortress/SimCraft`.

## 0.7.0 – 2026-12-14

- **Large deformation (geometrically nonlinear)** as an option of the static analysis ("Analysis" → checkbox). Total
  Lagrangian, St. Venant–Kirchhoff with the existing material matrices (3D printing transversely isotropic,
  shell/infill per integration point), Newton-Raphson with load steps and adaptive step size; stresses as Cauchy
  stress in the deformed configuration. Thermal expansion, prescribed displacements and bolts are included. Forces
  and pressure keep their direction (act in the original direction).
- Overload with large deformation: SimCraft searches the load fraction at which the smallest safety factor reaches 1
  (secant, accurate to 1 %) and shows this state in the 1:1 view; the animation follows the real load steps.
- If the solver finds no solution (buckling, snap-through), it reports the load fraction it reached.
- Validation case `validate.py` 10: cantilever with a large end load against the exact elastica (Mattiasson 1981):
  deflection 0.14 %, shortening 0.27 %. The EXE self-test checks large deformation too.
- Assessment: a linear analysis with large deformation recommends the option; "failure at … %" from the nonlinear
  analysis.

## 0.6.1 – 2026-12-14

- **Bambu Studio / OrcaSlicer `.gcode.3mf`** loaded directly (ZIP with `Metadata/plate_N.gcode`); slicer name
  recognised from the header line "; BambuStudio …".
- **Print direction from the G-code:** the search runs over all three axes × 4 rotations × upright/upside down; the
  direction found is used for the material direction and the layer assessment and is applied in the UI.
- Placement measure now exact (distance of the outer-wall path to the nearest surface triangle). Before, for large
  parts it was too coarse due to thinned samples (median 0.4–0.5 instead of 0.21 mm).
- Shell from G-code: elements with solid paths are checked at all 64 integration points. Gaps remain between real
  paths; "purely solid" elements were only ~90 % filled, the shell was 4–5 % too large.
- Checked with a user's Bambu part (ABS, 400 layers, 104 × 104 × 80 mm): outer wall 0.21 mm from the surface (= half
  the line width 0.42), mass 105.4 g against 106.9 g according to the G-code (overlap does not count twice).
- A long G-code file name no longer widens the panel.
- **Overload in 1:1:** if a part does not withstand the load (safety factor < 1), the 1:1 view shows deformation and
  values at the moment of failure (load = smallest safety factor) instead of the impossible full load; the animation
  runs up to there ("Load 4 %"). Before, overloaded parts were shown hugely distorted.
- 3D view: if the deformation exceeds 10 % of the part size (or is exaggerated), a note explains that the linear
  analysis distorts the shape (points move in straight lines instead of on an arc).
- **3D printing checked in all analysis types:**
  - Thermal expansion: the load is computed per integration point at the shell/infill boundaries like the stiffness.
    Before, free thermal expansion produced spurious stresses (16 MPa at 40 K in a PLA bar, now 0).
  - Heat conduction: shell and infill in series per integration point. The infill now also conducts through the air
    in the cells (before only plastic × infill density, at 15 % half the correct value).
  - Statics with temperature load: the assessment warns when the part temperature reaches the service limit of the
    material (PLA about 50 °C, ABS 80 °C); the summary shows "part temperature max.".
  - New validation cases in `validate.py`: 6e free thermal expansion (0.00 %, no spurious stress), 6f heat conduction
    across a printed plate (0.6 %), 6g longitudinal natural frequency of a printed bar (0.8 %).

## 0.6.0 – 2026-12-14

**3D printing with walls and infill**
- New print settings under *Material* (for printed materials): wall thickness, infill density, infill pattern (gyroid,
  grid, triangles, cubic), top layers, bottom layers, layer height. Values as in the slicer.
- Walls (around all side faces and holes), top and bottom layers compute as solid, the core with the infill.
  Stiffness, strength, mass and heat conduction of the infill from guide values per pattern (Gibson/Ashby).
- Elements at the shell/infill boundary: material per integration point (64 points), so the thin shell stays in place
  even with a coarse mesh. Without it the bar was 2–3 % too soft, the beam up to 4 %.
- The summary shows settings, shell/infill share and printed mass in g.
- Check (`validate.py` 6b/6c): tension bar EA 0.03 %, cantilever EI 0.42 %, mass 0.35 % against hand calculation.
- Older projects without print settings compute as solid as before (100 %); new studies start with 0.8 mm wall, 15 %
  gyroid, 5/3 layers of 0.2 mm.

**G-code instead of settings**
- *Print settings › Load G-code*: the real paths from PrusaSlicer, OrcaSlicer, Bambu Studio or Cura (comments
  `;TYPE:` / `; FEATURE:`) determine walls, top/bottom layers and the local infill density. Skirt, brim, supports and
  wipe tower do not count. G0/G1, G2/G3 arcs, M82/M83, G92, G90/G91.
- Placement in the printer automatically: print direction → printer Z, 4 rotations × upright/upside down, offset via
  the bounding box, measure = distance of the outer wall to the part surface. The summary shows the placement, the
  distance (≈ half the line width when it fits) and warns from 0.6 mm.
- A point counts as shell if it lies in a solid path (box from the centre line, width from the volume, layer height).
  Infill pattern recognised from the header or from the paths (Cura does not write the default).
- New result fields *3D print: shell share* and *3D print: infill density*; summary with mass according to the G-code.
- Test `gcode_test.py`: volume exact, shell in the mesh 1.3 %, infill 0.9 %, EA 0.8 %, mass 0.8 %. Real Cura
  calibration cube: shell 3009 instead of 3044 mm³ (overlap), infill 1479 instead of 1473 mm³.

## 0.5.1 – 2026-12-14 (not published as a separate release, included in 0.6.0)

- Text in the 3D view (colour bar, title, legend, min/max) is sharp again. Anti-aliasing now MSAA instead of SSAA;
  SSAA renders the whole image larger and scales it down, which also blurred the text.
- The legend at the top right stuck out of the window ("Feste Einspa…"). Cause: for "upper right" pyvista computes the
  x position from the height instead of the width. SimCraft now sets the position itself and sizes the width by the
  longest entry.

## 0.5.0 – 2026-12-14

**Light theme**
- Switch "Light/Dark" in the ribbon under View › Theme. The choice is saved and applies at the next start.
- UI, icons, 3D view (background, labels, edges, streamlines) and history chart switch without restart.

**Robust turbulent flow (phase 4b, [report](docs/cfd/PHASE4B.md))**
- The turbulent pipe bend (SST) now converges in 600 iterations (before not after 2000, result unusable). Mass balance
  0.5 %, flow rate 0.6 %.
- Cause: the 2nd-order reconstruction ran from the initial field into a wrong solution (outlet 5× inlet), although the
  residual looked good.
- Solution: two-stage start, first 400 iterations with the strict Barth-Jespersen limiter, then accurately with
  Venkatakrishnan. Barth-Jespersen alone would be too inaccurate (body: c_D 0.55 instead of 0.29).
- Internal flow computes with 5 % turbulence intensity at the inlet (before 1 %, turbulence decayed in the pipe).
- Straight pipe Re 10,600 against Blasius: new test `cfd_run_test.py rohr_turb`.
- The moving floor is now a wall moving with the free-stream velocity (before approximated as frictionless).

**Nozzles and sprinklers, recommendations ([report](docs/cfd/NOZZLES.md))**
- "Discharge into open space" (experimental, not yet reliable, see report): nozzles and sprinklers whose outlet lies
  on curved faces no longer need an outlet. SimCraft places an ambient region around the part, the jet discharges
  there.
- New key figures: K-factor, jet velocity, effective cross-section and ζ referred to the narrowest opening.
- The mesh is refined per face according to the narrowest flowed-through gap. Gaps hardly flowed through (thread,
  knurl) and fit gaps between parts stay coarse, which saves cells (sprinkler 0.9 million instead of 16.5 million).
- The first wall cell follows the highest velocity, no longer the inlet. Where layers intersect in narrow gaps,
  meshing is done without layers there instead of everywhere.
- Recommendations in the Flow card: proposals from part, study, mesh and result (flow type, iterations, mesh level,
  wall layers, discharge into open space …), applied with one click. Plus general notes.

**Flow results ([report](docs/cfd/PHASE5.md#addendum-2026-12-10-points-open-until-then))**
- Particles move along the streamlines in the timeline with the real velocity.
- Probing values: a click on the section plane or wall shows the value in the status bar.
- Loss coefficient ζ for internal flow in the value table.
- Flow results are saved in the project; after opening no recomputation is needed.

## 0.4.0 – 2026-12-09

**STL import**
- STL files (ASCII and binary) can be opened like STEP and computed with FEM.
- Faces are detected by crease angle (40°): planes, holes and fillets can be clicked individually.
- When meshing, gmsh rebuilds the STL surface (reparametrisation) and meshes it at the chosen mesh size. The resulting
  surface patches are mapped back to the faces.
  - Robust with sliver triangles from CAD exports (fans on caps, long strips) and with very fine STL (270,000
    triangles → about 32,000 elements in 20 s).
  - Rejected: own refinement of the STL triangles (hangs on fans) and decimation with VTK (produces slivers on which
    the mesher crashes). The refinement remains as a fallback.
- Open STL (holes, non-manifold edges) are rejected with a clear message. Dimensions are read as mm.
- Flow studies still need STEP (message for STL).
- Accuracy (`src/tests/stl_test.py`):
  - cantilever from 12 triangles 0.96 % to Timoshenko.
  - plate with holes, STL against STEP: deflection 0.08 %, stress 0.62 %; fine STL 0.09 %.
  - cylinder with sliver fans: compression 0.36 % to hand calculation.
- The EXE self-test (`--selftest`) now also computes an STL cylinder.
- Sample `samples/platte_bohrungen.stl`.

**Leaner portable version (1.25 GB → 815 MB unpacked, incl. flow solver)**
- `import vtk` loaded all ~170 VTK modules; now specific imports (VTK 243 → 160 MB).
  - Allowed modules are listed in `build/vtk_modules.txt`.
  - `build/vtk_check.py` runs tests with exactly these modules. Missing modules (pyvista loads many only on use) thus
    show up before the build, not only in the EXE.
- Intel MKL only with AVX2 kernels (`MKL_ENABLE_INSTRUCTIONS=AVX2`), without AVX-512/AVX10/SSE4 and VML
  (500 → 220 MB). Requirement: processor with AVX2 (Intel from 2013, AMD from 2015).
- Without Qt Quick/QML/PDF/network, software OpenGL, foreign translations, unused SciPy parts, AVIF codec and
  matplotlib fonts.
- The flow solver `SU2_CFD.exe` is now in the build (`su2\`), plus the sample models under `samples\`.

**Flow phases 0–5** (details below)

**Flow simulation, phase 0 (feasibility) – GO for SU2** ([report](docs/cfd/PHASE0.md))
- SU2 8.6.0 (OpenMP build) portable in `_tools\su2`; `build/setup.ps1` downloads it automatically.
- `src/simcraft/cfd/su2.py`: find and start SU2 (threads, abort, log), write the configuration, read CSV, base
  configuration incompressible laminar (CFL 1000, FGMRES/ILU 10 iterations at 10⁻⁴).
- `src/tests/cfd_validate.py`: pipe flow Hagen-Poiseuille (3D), cylinder Schäfer/Turek 2D-1, sphere Re 100 (3D) – all
  < 2 %. Not yet in the UI.

**Flow: computing time, phase 1 (data model) and phase 2 (flow domain)** ([report](docs/cfd/PHASE1_2.md))
- Computing time measured (`src/tests/cfd_bench.py`): preconditioner LU_SGS instead of ILU (−30 %), threads = physical
  cores (16 logical threads were slower than 8). Results unchanged (pipe Δp 1.50 %, sphere c_D 1.10 %).
- New studies **Aero (external flow)** and **Flow (internal flow)** in the ribbon and in the "+" menu.
- Fluid library `simcraft/fluids.py` (air 20/40 °C, water 20/60 °C, water-glycol, HLP 46).
- Boundary conditions inlet (velocity, flow rate l/min, mass flow kg/s), outlet (pressure), frictionless wall,
  symmetry plane – ribbon *Loads & supports › Flow*.
- *Flow* card: fluid, free stream, direction, floor, channel distances, fluid region, flow type, Reynolds/Mach number.
- Flow-rate control (`su2.regulate_inflow`): the inlet velocity is controlled to the target within ±0.5 %.
- `simcraft/cfd/domain.py`: virtual wind tunnel, cavity with automatically placed caps, part as fluid; ribbon *Domain*
  creates it and shows it in the 3D view. Saved in `.simcraft`.
- Sample parts `samples/rohrbogen.step`, `samples/koerper.step`; tests `cfd_domain_test.py`, `gui_flow_smoke.py`.
- Meshing and solving the flow in the UI follow (phase 3/4).

**Flow: phase 3 (meshing)** ([report](docs/cfd/PHASE3.md))
- `src/simcraft/cfd/mesh.py`: flow mesh from the domain.
  - Tetrahedra in the core, refined at the wall and in the wake.
  - Own prism layers at no-slip walls: first cell height from y⁺ ≈ 1 for turbulent, 6 layers for laminar. In gaps and
    at contact points the layers fade out (pyramids/tetrahedra).
  - Mesh levels coarse/medium/fine; output `.su2` with SU2-compatible boundary markers.
- y⁺ calculator (plate/pipe) for the first cell height.
- UI:
  - *Mesh* creates the flow mesh in flow studies; *Solve* creates domain and mesh.
  - *Flow* card: mesh level, wall layers on/off, mesh summary; "remesh" appears when settings change.
  - Section view of the mesh in the 3D view.
- Validation over the whole chain (STEP → domain → mesh → SU2):
  - pipe: Δp 0.5–1.3 % on all levels.
  - sphere Re 100: c_D 1.44 % (medium), 0.41 % (fine).
- New tests: `cfd_mesh_test.py`; `cfd_validate.py rohr_netz / kugel_netz`.

**Flow: phase 4 (solving from the UI)** ([report](docs/cfd/PHASE4.md))
- *Solve* computes flow studies completely: domain → mesh → SU2 in the background.
  - *Stop* aborts and evaluates the intermediate state.
  - New tab *History* with residual and c_D live.
- `src/simcraft/cfd/run.py`: SU2 configuration from the study (all boundary types, laminar or turbulent with SST),
  flow-rate control and evaluation.
  - Aero: forces [N], c_D, c_L.
  - Internal flow: static and total pressure loss, flow rate per opening.
  - Both: maximum velocity.
- Aero ends as soon as c_D is stable (Cauchy 10⁻⁴; measured −24 % computing time at +0.02 % c_D).
- A fixed floor gets prism layers. Without them the SST floor boundary layer blocked the wind tunnel.
- Outlets are extended by 5 hydraulic diameters so that no backflow occurs at the pressure outlet.
- Fluid results with a violated mass balance (> 5 %) are called "result unusable" in the assessment.
  - Known limit: turbulent internal flow with deflection (pipe bend, SST) does not converge yet.

**Flow: phase 5 (results in the 3D view)** ([report](docs/cfd/PHASE5.md))
- After solving, the 3D view shows the flow field.
  - Fields: velocity, pressure, c_p (aero), total pressure, wall shear stress, y⁺, turbulent energy.
  - Section plane ⊥ X/Y/Z with slider, streamlines; aero window around the part.
- Wall shear stress and y⁺ from the prism layers (2nd order; pipe 1.32 % to Hagen-Poiseuille).
  - y⁺ is listed in the key figures.
  - With SST and y⁺ > 5 a note appears in the assessment.
- Fixed: the flow mesh display was scaled by 1000 (mm converted twice).
- New test `cfd_fields_test.py`. `gui_flow_smoke.py` checks section, streamlines and wall fields.
- New test `cfd_run_test.py`; `gui_flow_smoke.py` solves and aborts; `cfd_bench.py --base`.

## 0.3.0 – 2026-12-09 · "SimCraft"

**Renaming FEMSim → SimCraft**
- Package `src/femsim` → `src/simcraft`, `femsim_app.py` → `simcraft_app.py`, `build/femsim.spec` →
  `build/simcraft.spec`, EXE `dist\SimCraft\SimCraft.exe`, app ID `SimCraft.SimCraft`, settings under
  `%APPDATA%\SimCraft`.
- The GitHub repo is still called `cortress/SimCraft` (renaming only possible on github.com).

**Project file `.simcraft`** (`src/simcraft/project.py`)
- ZIP with `project.json` (studies, loads, materials, mesh) and `cad/<file>` – the CAD is embedded, the file alone is
  enough to pass on. On opening, the CAD is unpacked to `%LOCALAPPDATA%\SimCraft\projekte\<sha1>`.
- Saving is atomic (temporary file + `os.replace`). Old `.femsim` JSON projects are still read.
- *File › Open .simcraft files with SimCraft*: file association per user (HKCU), only from the EXE.

**Assessment of the results** (`src/simcraft/interpret.py`)
- Levels: failure (red) · tight (orange) · safe (green) · clearly oversized (blue) · info.
- Minimum safety factor per material kind: ductile 1.5 · plastic 2.0 · brittle/cast 2.5 · 3D print 2.5; "oversized"
  from SF ≥ 4 × minimum safety factor. On failure: from which load fraction.
- Additional points: unused material, singularity note (minimum on fixed nodes), deformation relative to the part
  diagonal (> 2 % warning, > 0.5 % info), bolts/welds, bonded multi-body parts, layer adhesion.
- Modal: rigid-body modes, 1st natural frequency against 20/120 Hz, effective mass < 80 %. Thermal: service
  temperature.

**Animation and timeline**
- Statics: load factor 0 → 1 → 0 (instead of ±). Fields scale with the load factor, safety factor with 1/f. Max/min
  markers only at full load. Modal keeps oscillating ± (a mode shape has no load).
- Timeline at the bottom (start, back, play/pause, forward, end, slider draggable with the mouse, "Load x %").

**View selector (space bar)** like SolidWorks: cube with 26 view directions around the model, hover green, click
rotates there animated, Esc/space closes.

**Projection perspective / parallel** (orthographic): ribbon *View › Projection*, button in the view bar, key **P**.
Saved; also applies to the view selector, results and PDF.

**PDF report** (`src/simcraft/report.py`, *Results › PDF report*)
- Title page with verdict · initial situation (geometry, materials, boundary conditions, applied forces, support
  reactions, model image with loads) · von Mises, deformation, safety factor in 7 views each · result values,
  bolts/welds · assessment, conclusion, assumptions and limits. Modal: up to 6 mode shapes. Thermal: temperature,
  heat flux.
- Technique: off-screen pyvista plotter, HTML via `QTextDocument` → `QPdfWriter` (A4, 220 dpi).

**UI in the SolidCraft layout** (Glow colour scheme stays)
- Title bar with *File* menu, ribbon with tabs *Study · Loads & supports · Results · View*, panel *Study* on the left,
  *Assessment · Values · Log* on the right, timeline and status bar at the bottom.
- Fix: the left sidebar was cut off at a narrow width (minimum width, shrinkable fields, line wrapping).
- Fix: corners of the 3D view stood over the frame (VTK cannot do round corners → viewport now square).

**Tests**
- All tolerances in `validate.py` and in the EXE self-test at ≤ 2 % (before up to 6 %); largest deviation 1.02 %.
- `gui_smoke.py` additionally checks assessment, timeline, view selector, PDF (> 50 KB) and `.simcraft` with CAD.

**Planning:** flow simulation (aero/fluid) see [docs/ROADMAP-CFD.md](docs/ROADMAP-CFD.md).

## 0.2.0 – 2026-12-09

- Bolts M2–M20, property classes 4.6 … 12.9, A2-70/A4-80: Timoshenko beam with distributing coupling (RBE3), optional
  preload, check of σv against Rp0.2.
- Welds (fillet/butt weld) between touching bodies, check according to EN 1993-1-8 (simplified).
- Force at a point (click, influence radius), direction as components, vector or face normal; force arrows.
- Colour legend of the boundary conditions; bolts/welds coloured by safety factor in the result.
- Window/taskbar icon, brighter colour scale. Fix: the colour scale disappeared after the first redraw.
- Sample `samples/winkel_verschraubt.step`.

## 0.1.0 – 2026-12-09

- First version "FEMSim": linear static, modal analysis, steady thermal, thermal stress.
- Quadratic tetrahedra (Tet10), meshing gmsh, element matrices Numba, solver PARDISO – all cores.
- Import STEP/IGES/BREP, SolidCraft `.sc` via `solidcraft-cli`.
- 3D-print materials (PLA, PETG, PLA-CF, PETG-CF, ASA, ABS), transversely isotropic, layer adhesion criterion.
- Portable EXE (PyInstaller), self-test `--selftest`, Glow UI (PySide6 + pyvista).
