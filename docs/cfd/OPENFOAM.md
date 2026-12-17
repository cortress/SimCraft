# OpenFOAM as second flow solver – feasibility, accuracy, integration (December 2026)

The user's question: is the OpenFOAM core better than SU2 for flow computation? And can it be loaded only on demand
("add-on"), since not everyone computes flow?

**Result:** SU2 stays the main solver (all cores, more accurate on SimCraft meshes, 30 MB). OpenFOAM is added as an
**add-on** and computes the cases where SU2 fails: **nozzles and sprinklers discharging into open space**. Package
50 MB download / 209 MB installed, from GitHub, with SHA-256 check.

## Package

- Source: official Windows package `OpenFOAM-v2606-windows-mingw.exe` (openfoam.com, ESI-OpenCFD, GPL v3, MinGW
  cross build, 203 MB). NSIS installer with `msys64.7z` (651 MB, 414 files in `platforms/win64MingwDPInt32Opt/bin`),
  start scripts and MS-MPI setup.
- Runs **portably** without installation: set `WM_PROJECT_DIR`, `PATH` (bin) and `HOME`, start programs with the full
  path (CreateProcess does not search the PATH passed to it).
- `libPstream.dll` is the MS-MPI version and does not start without an installed MS-MPI (0xC0000135). The supplied
  `libPstream.dll-dummy` (without MPI) replaces it → **one process**. MS-MPI would need administrator rights; the
  portable variant could not be unpacked. Multi-core OpenFOAM remains open.
- `build/make_addon_openfoam.py` reads the installer without running it and takes only the programs used
  (simpleFoam, gmshToFoam, polyDualMesh, checkMesh, foamToVTK, postProcess, foamDictionary), their DLL dependencies
  (PE import tables) and the libraries loaded at run time: **65 files, 209 MB instead of 650 MB**, ZIP 50 MB. Plus
  `etc`, `COPYING` (GPL v3), `SOURCE.txt` (source code link, run-time libraries).
- Published as a separate GitHub release (pre-release, tag `addon-openfoam-2606.1`, `build/release_addon.ps1`), so
  that the updater (`/releases/latest`) does not take it for a SimCraft update.

## Accuracy

Pipe laminar Re 50 (Hagen-Poiseuille, Δp in the developed region), sphere Re 100 (c_D, reference 1.087):

| Mesh | OpenFOAM | SU2 |
|---|---|---|
| pure tetrahedra h = 0.5 mm | Δp **+18.1 %** (also 0.35 mm: +17 %) | – |
| extruded prisms 0.5 / 0.35 mm | 0.26 % / 0.17 % | – |
| tetrahedra 0.5 mm → polyDualMesh | **+1.13 %** | 3.82 % |
| SimCraft mesh coarse, polyhedra (test `rohr_of`) | +3.8 % | < 2 % |
| SimCraft mesh medium, polyhedra (test `rohr_of`) | **1.85 %** | 0.99 % |
| sphere, quarter model tetrahedra → polyhedra | c_D +1.35 % (216 s, 1 core) | 1.10 % (69 s, 8 cores) |
| sphere, SimCraft mesh medium, polyhedra | +2.77 % (477 s) | 1.44 % |

- Cell-centred finite volumes on **tetrahedra** are inherently inaccurate at the wall (wall friction +18 %,
  independent of the schemes: uncorrected, leastSquares, more non-orthogonality corrections, tighter tolerances – all
  +20 … +32 % at h = 1 mm). Remedy: prisms/hexahedra or **polyDualMesh** (polyhedra around every node, like SU2's
  control volumes). SimCraft uses polyDualMesh; if checkMesh reports errors afterwards (squeezed wall layers), it
  computes on the original mesh.
- Laminar needs the accurate stage **without limiter** (gradients Gauss linear, snGrad corrected, SIMPLEC): with
  cellLimited/limited 0.5 the pipe was at 5 %, with upwind (stage 1 only) at 9.8 %.
- The flow rate is **exact** with OpenFOAM (`flowRateInletVelocity`, balance from the face fluxes), no control needed.

## Discharge into open space (sprinkler)

Sprinkler 1.8 mm / 60°, water 2 l/min, SimCraft mesh coarse (917,000 cells, 14 wall layers), k-ω SST:

- SU2: the far field does not converge, mass balance 66 % off ([NOZZLES.md](NOZZLES.md)).
- OpenFOAM, boundary `totalPressure` p0 = 0 + `pressureInletOutletVelocity`, k/ω `inletOutlet`:
  - 2nd order from the start (linearUpwind, relax. U 0.7 / p 0.3): diverges at iteration 36.
  - Polyhedral mesh: 7 negative cells (squeezed layers), diverges at iteration 84.
  - **Robust** (upwind, cellLimited, limited corrected 0.33, relax. U/k/ω 0.5, p 0.2, 2 correctors): **converges**,
    mass balance 0.00 %, inlet pressure 0.0328 bar stable from iteration 300, K ≈ 11 l/min/√bar, jet ≈ 2.5 m/s. 600
    iterations in 2176 s (3.7 s per iteration, one core).
  - **Stage 2** (linearUpwind from the robust solution, iteration 600 → 1000, 1503 s): stable, balance ±0.002 %,
    inlet pressure **0.0263 bar** (1st order 0.0328 bar – i.e. 25 % too high), fixed to 0.2 % from iteration ~750.

Nozzle Ø20 → Ø8 mm (cone 30 mm, bore 20 mm), water 10 l/min, into open space, SST, test `duese_frei_of`:

| | SU2 (0.9.0 and 0.10.0 the same) | OpenFOAM |
|---|---|---|
| Mass balance ambient | **82–91 % off**, not converged | **0.00 %**; coarse 551 it. (413 s), medium 476 it. (1059 s) |
| Discharge coefficient A_eff / A_mouth | 0.37 (unusable) | coarse **0.82**, medium **0.87** |
| Pressure loss | 0.42 bar (unusable) | coarse 0.080 bar, medium 0.071 bar |
| K-factor | – | coarse 35.3, medium 37.4 l/min/√bar |

A discharge coefficient of about 0.9 would be expected (jet profile α ≈ 1.05, friction in the bore L/D = 2.5, hardly
any loss in the cone). OpenFOAM approaches that with a finer mesh (0.82 → 0.87); on the coarse mesh the pressure loss is
about 20 % too high. For nozzles with OpenFOAM use at least the medium mesh. Cause of the mesh dependence: the
polyhedral mesh has 19 (medium 31) cells with negative volume at the wall layers, so OpenFOAM computes on the
tetrahedral/prism mesh (as in the pipe on tetrahedra, too much friction). For K-factors this is an estimate, not a
validated value (KI-26). SU2 rightly marks its result as unusable.

**Convergence:** OpenFOAM's normalised residuals stall at 10⁻⁵ (U, k) for jets into open space although nothing changes
any more. SimCraft therefore also ends stage 2 when the area-averaged inlet pressure is fixed to 0.2 % over 100
iterations (pressure residual < 10⁻³), and reports the computation as converged.

Hence the procedure in `cfd/openfoam.py`: **stage 1** robust (upwind, without convergence criterion so that the
inaccurate solution does not count as finished), **stage 2** accurate from the start solution; if stage 2 diverges,
stage 1 applies with a warning.

## Integration

- `simcraft/addons.py`: catalogue, download via the GitHub API (`/releases/tags/<tag>`), size and SHA-256 (digest of
  the asset) checked, only paths below the package folder, replacement via `.new`/`.old`, removal. Folder
  `<program>\addons\<id>`; updates leave it in place (not in `updater.PROGRAM_ITEMS`).
- `simcraft/cfd/openfoam.py`: SimCraft mesh (mesh.su2) → gmsh MSH 2.2 (prisms reordered: VTK wedge → gmsh) →
  gmshToFoam → polyDualMesh/checkMesh → boundary conditions from `run.make_config` → simpleFoam in two stages →
  result in SU2 form (`restart.csv` with nodal values in mesh-node order, `history.csv`), so that `run.evaluate`,
  result fields and display stay unchanged. Polyhedral cells mostly belong to the node with the same number, but not
  always at boundaries – mapping via cell centres (KD tree).
- Study: `FlowSettings.solver` = auto / su2 / openfoam. **Automatic** = OpenFOAM for discharge into open space, if
  installed. External flow (aero) always computes with SU2.
- GUI: Flow card "Solver"; Settings › Add-ons (install/remove with progress); solving with OpenFOAM without the package
  offers the installation, discharge into open space recommends it once.
- Tests: `tests/addons_test.py` (without network), `tests/cfd_run_test.py rohr_of duese_frei_of`.
