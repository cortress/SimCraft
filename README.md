# SimCraft – portable FEM simulation

[![Tests](https://github.com/cortress/SimCraft/actions/workflows/tests.yml/badge.svg)](https://github.com/cortress/SimCraft/actions/workflows/tests.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

Finite element and flow simulation for Windows, **no installation**: unzip the ZIP from the
[releases](https://github.com/cortress/SimCraft/releases) and run `SimCraft.exe`.
Requirements: Windows 10/11 64-bit, CPU with AVX2 (Intel from 2013, AMD from 2015).
User interface in **English and German** (File › Settings › Language).

Free software under the GPL-3.0 – **contributions are welcome**: see [CONTRIBUTING.md](CONTRIBUTING.md),
[TODO.md](TODO.md) and [known issues](docs/KNOWN_ISSUES.md). AI agents: [AGENTS.md](AGENTS.md).

## Features

| Area | Scope |
|---|---|
| Analyses | Linear static · modal analysis (natural frequencies, effective masses) · steady-state thermal · thermal stress (temperature field from thermal → static) |
| Import | STEP (`.step/.stp`), IGES, BREP · **STL** (ASCII/binary, dimensions in mm; faces by crease angle) · **SolidCraft `.sc`** (automatically via `solidcraft-cli`) · SolidWorks: export as STEP |
| Elements | Quadratic tetrahedra (Tet10), curved edges follow the CAD surface |
| Loads / BCs | Fixed support, support per direction (also prescribed displacement), force, pressure, gravity, thermal expansion, temperature, heat flux, heat power, convection, volumetric heat source |
| Results | Displacement, von Mises, principal stresses, stress components, safety factor, reaction forces, temperature, heat flux, energy balance; animation; export to VTU (ParaView) and CSV |
| Flow | Internal and external flow with SU2 (built in); nozzles and sprinklers discharging into open space with **OpenFOAM** as an add-on – SimCraft downloads it only when needed (File › Settings › Add-ons, 50 MB) |
| Multi-core | Meshing (gmsh HXT), element matrices (Numba) and solver (Intel MKL PARDISO) run in parallel on all cores |

## Forces, bolts and welds

**Force:** applied *on faces* (evenly distributed) or *at a point*: click a point in the 3D view and the force is
distributed over the surface within the radius of influence. *Direction* as X/Y/Z components, as magnitude +
direction vector, or normal to the face. An arrow in the model shows the point of application and the direction.

**Bolt** (M2 … M20, property classes 4.6, 5.6, 8.8, 10.9, 12.9, A2-70, A4-80):
1. *Add › Bolt*, choose the *head side* and click the hole wall or the contact face under the head.
2. Choose the *nut side* and click the hole/thread in the other part or the contact face of the nut.
3. Optional *preload* (default 70 % of R_p0.2 · A_s).

The bolt is a beam (tensile stress area A_s) coupled to the faces in a distributing way. Results per bolt: axial and
shear force, bending and torsional moment, equivalent stress σ_v = √(σ² + 3τ²) and safety factor against R_p0.2.

**Weld** between two bodies that touch over an area in the CAD (multi-body STEP): weld type (fillet weld or full
penetration butt weld), throat thickness a, weld length (default: perimeter of the contact face) and base material
(S235 … S460, stainless steel, aluminium). Check per EN 1993-1-8, simplified method: σ_w ≤ f_u / (√3 · β_w · γ_M2).

**Limits:** no contact. Parts that touch in the CAD are bonded rigidly (glued). Bolts therefore mainly act between
separate parts (gap) or bodies without a common face. Friction grip and lift-off are not modelled.

Example: `samples\winkel_verschraubt.step` (base, plate with two holes, welded rib).

## 3D printing and layer adhesion

Materials **PLA, PETG, PLA-CF, PETG-CF, ASA, ABS** (FDM guide values for solid material). They are transversely
isotropic: E applies in the layer plane, the smaller E_z across it.

- Choose the **build direction** (X/Y/Z in the CAD coordinate system) under *Material*; a green arrow shows it in the model.
- **Print settings** as in the slicer: wall thickness, infill density, infill pattern, top/bottom layers, layer
  height. Walls, top and bottom layers are computed as solid, the core with the infill. The summary shows the share of
  shell/infill and the printed mass. The infill uses guide values per pattern (gyroid ≈ ρ^1.6, grid/triangles in the
  plane ≈ 0.4·ρ or ρ/3, across ρ) – real infills scatter; shell and walls usually govern.
- **Automatic updates:** at start-up SimCraft looks for a new version, downloads it in the background and installs it
  on restart (File › Update automatically at start).
- **Large deformation** (static, checkbox): for soft or thin parts such as clips and snap hooks; the load is applied
  in steps and follows the rotation of the part.
- **Load G-code** (PrusaSlicer, OrcaSlicer, Bambu Studio also as `.gcode.3mf`, Cura): then the real toolpaths count,
  i.e. walls, layers and the local infill density. SimCraft finds the build direction and the position of the part in
  the printer itself; the summary shows how well the G-code matches the model ("G-code position", distance ≈ half the
  line width = matches). The result fields *3D print: shell share* and *Infill density* show where walls and infill
  are. The toolpath comments must be enabled in the slicer (default).
- Results: *Layer: normal stress (across)*, *Layer: shear stress*, *Layer: safety factor*, *Overall safety factor*
  (minimum of layer adhesion and strength in the layer plane, red = critical).
- Criterion: (σ⊥/R_z)² + (τ/T_z)² = 1 at failure; compression across the layers does not count.
- The summary also estimates the layer safety factor for the other two build directions and recommends a better one if
  there is one.
- The material properties vary strongly with printer, temperature, cooling and drying. For reliable results, measure
  your own tensile specimens (printed lying and standing) and enter the values in the material fields.

## Assessment, animation and PDF report

- **Assessment** (right, tab *Assessment*): after solving, plain language says whether the part **fails**, holds
  **narrowly**, is **safe** or **clearly oversized**. The basis is the smallest safety factor against the usual minimum
  safety of the material (steel/aluminium and ductile cast iron 1.5 · plastics 2.0 · grey cast iron and 3D print 2.5),
  plus deformation, bolts, welds, layer adhesion and notes on stress peaks at supports (singularities). Isolated
  single-node peaks (more than 1.5 × all neighbouring nodes) are reported separately and left out of the verdict.
  Modal: rigid-body modes and proximity to typical excitation frequencies. Thermal: continuous service temperature of
  the material.
- **Animation** (timeline at the bottom): the load grows from 0 to the simulated load; deformation, stresses and
  safety factor follow. Drag the slider to show a load level. Mode shapes (modal) oscillate about the rest position.
- **PDF report** (*Results › PDF report*): title page with verdict, initial situation (geometry, materials, boundary
  conditions, applied forces and support reactions, model picture with loads), von Mises stress, deformation and
  safety factor from 7 directions (isometric, front, back, left, right, top, bottom), result values with bolts/welds,
  and conclusion with assumptions and limits.

## Usage

Layout like SolidCraft: ribbon at the top (*Study*, *Loads & supports*, *Results*, *View*), the study panel on the
left, *Assessment / Values / Log* on the right, the timeline at the bottom.
Light or dark: *View › Theme* (the choice is saved).

1. **Open CAD** (Ctrl+O) – STEP, IGES or SolidCraft file.
2. Choose the **material** (library or adjust the values; one per body for several bodies).
3. **Click faces** (green = selected) → choose the boundary condition in the ribbon under *Loads & supports*. If a
   boundary condition is selected in the list, a click assigns faces directly to it or removes them. `Esc` clears the
   selection.
4. **Solve** (F5) – meshes automatically if needed. Mesh fineness under *Mesh*.
5. Choose a result, scale the deformation, play the timeline; clicking the model shows the value at the node.
6. The **space bar** opens the view selector as in SolidWorks: a cube with 26 view directions (faces, edges, corners)
   around the model; a click turns the view there. `Esc` or the space bar closes it.
7. More studies under *Study › New study* (static, modal, thermal) – they share geometry, mesh and material.
8. **Save** (Ctrl+S) creates a **`.simcraft` project file**: studies, loads, materials, mesh settings **and the CAD
   model** in one file – it alone is enough to pass on. *File › Open .simcraft files with SimCraft* associates the file
   type (current user only, no admin rights). Old `.femsim` projects can still be opened.

**Units:** mm, N, MPa, kg/m³, °C, W, W/(m·K), W/(m²·K).

**SolidWorks:** File › Save As › *STEP AP214*. The native `.SLDPRT` format is closed and is not read.

**STL:** the triangle mesh must be closed (watertight). SimCraft detects faces by crease angle (40°); a fillet that
blends into a plane without an edge becomes one face with it. Dimensions are read as mm. Please use STEP for flow
studies.

**SolidCraft:** found automatically (`D:\Programme\solidcraft-*`, `C:\Programme`, `PATH`). Otherwise *File › Set path
to SolidCraft*.

## Accuracy (self-test)

`SimCraft.exe --selftest` computes a cantilever beam and writes `selftest.txt`:

| Check | SimCraft | Hand calculation | Dev. |
|---|---|---|---|
| Cantilever deflection | 0.02432 mm | 0.02455 mm (Timoshenko) | 0.96 % (support prevents lateral contraction) |
| Bending stress at L/2 | 7.498 MPa | 7.5 MPa | 0.02 % |
| 1st natural frequency | 836.7 Hz | 835.5 Hz | 0.14 % |
| Free thermal expansion | 0.1200 mm | 0.1200 mm | 0.00 % |
| Heat conduction / convection | exact | exact | 0.00 % |

Performance (i9-11900K, 8 cores): 1.07 million degrees of freedom static in about 60 s, of which about 45 s PARDISO
factorisation. At the **very first** start SimCraft compiles its compute kernels (≈ 40 s, in the background); after
that they are in the `cache` folder and ready immediately.

## Limits of this version

- No plasticity, no contact between parts (large deformation is elastic only).
- Several bodies are merged (bonded).
- The assessment uses rules of thumb for static load; fatigue and buckling are not checked.
- Supports act in global X/Y/Z directions (no inclined sliding supports).
- Stresses at sharp inner edges and directly at supports are singularities – compare with a finer mesh there.

## Contributing

SimCraft is free software and open to contributions – bug reports, comparison calculations, translations, code.
Start here: [CONTRIBUTING.md](CONTRIBUTING.md) · tasks: [TODO.md](TODO.md) · issue list:
[docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) · AI agents: [AGENTS.md](AGENTS.md) ·
conduct: [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · security vulnerabilities: [SECURITY.md](SECURITY.md).

## License

GNU General Public License v3.0 or later ([LICENSE](LICENSE)). Open-source components used, their licences and
acknowledgements: [LICENSES.md](LICENSES.md) – add-ons (OpenFOAM, GPL-3.0) under "Optional add-ons".

## Development

```
src\simcraft\      source code (geometry, elements, assembly, solver, interpret, report, gui …)
src\tests\         validate.py (hand calculations), gui_smoke.py (GUI test), CFD, STL, G-code, updater, add-on tests
src\simcraft\locale\  translations (en.json); build\i18n_check.py finds missing ones
build\setup.ps1    sets up _tools\python on a new machine
build\build.ps1    creates dist\SimCraft
build\release.ps1  GitHub release with ZIP
build\make_addon_openfoam.py, release_addon.ps1   build and upload the OpenFOAM add-on
_tools\python\     portable Python with all packages (not in git)
```

Setup, architecture, conventions and decisions: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) ·
changes: [CHANGELOG.md](CHANGELOG.md) · flow simulation (in progress; the Aero/Flow studies already run from the GUI –
forces, c_D, pressure loss, ζ, flow rate, pressure/velocity on section planes, streamlines with moving particles, wall
shear stress and y⁺; laminar and turbulent with SST; nozzles and sprinklers discharging into open space, K-factor;
recommendations to apply): [docs/ROADMAP-CFD.md](docs/ROADMAP-CFD.md)
