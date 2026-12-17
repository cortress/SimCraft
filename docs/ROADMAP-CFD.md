# Roadmap: flow simulation (aero and fluid)

As of: 2026-12-10 · Status: **phases 0–5 and 4b completed** ([phase 0](cfd/PHASE0.md), [computing time, phase 1 and 2](cfd/PHASE1_2.md), [phase 3](cfd/PHASE3.md), [phase 4](cfd/PHASE4.md), [phase 4b](cfd/PHASE4B.md), [phase 5](cfd/PHASE5.md), [nozzles](cfd/NOZZLES.md), [OpenFOAM](cfd/OPENFOAM.md)) · Next step: phase 6 (assessment, mesh study)

| Phase | Status |
|---|---|
| 0 Feasibility | ✓ completed 2026-12-09: SU2 8.6.0 OpenMP portable, gmsh → .su2, pipe / cylinder / sphere < 2 % |
| Computing time | ✓ investigated 2026-12-09 ([report](cfd/PHASE1_2.md#1-computing-time-su2)) |
| 1 Data model | ✓ 2026-12-09: studies AERO/FLUID, fluid library, flow boundary conditions, settings, Re/Ma, flow-rate control ([report](cfd/PHASE1_2.md)) |
| 2 Flow domain | ✓ 2026-12-09: wind tunnel, cavity with automatic caps, part as fluid, preview ([report](cfd/PHASE1_2.md)) |
| 3 Meshing | ✓ 2026-12-09: tetrahedra + own prism layers (y⁺ ≈ 1, fading out in gaps), levels coarse/medium/fine, section view; pipe < 1.3 %, sphere medium 1.44 % / fine 0.41 % over the whole chain ([report](cfd/PHASE3.md)) |
| 4 Solving | ✓ 2026-12-09: SU2 from the GUI (configuration from the study, laminar/SST), stop, live history, forces/Δp/flow rate; sphere 1.27 %, pipe 1.14 % via `run.py` ([report](cfd/PHASE4.md)) |
| 4b Robust turbulence | ✓ 2026-12-10: two-stage SST start (Barth-Jespersen, then Venkatakrishnan), 5 % turbulence intensity inside, moving floor as moving wall; pipe bend converges in 600 it., mass balance 0.5 % ([report](cfd/PHASE4B.md)) |
| 5 Results | ✓ 2026-12-09: pressure/c_p, velocity, total pressure, wall shear stress, y⁺, k; section with slider, streamlines; τ_w in the pipe 1.32 %; particles in the timeline, probing, ζ, result in the project ([report](cfd/PHASE5.md)) |
| Nozzles, recommendations | ✓ 2026-12-10: discharge into open space (ambient region, far field), gap analysis with Darcy estimate, mesh per face by gap, K-factor/ζ at the narrowest opening, recommendations with apply ([report](cfd/NOZZLES.md)) |
| OpenFOAM (add-on) | ✓ 2026-12-15: second solver for discharge into open space, download from GitHub on demand, polyDualMesh, two stages, result in SU2 form ([report](cfd/OPENFOAM.md)) |
| 6 Assessment | **next step** |
| 7–10 | open |

## Goal

Two new study types that work like the existing ones (open CAD, click boundary conditions, solve, read the
assessment, PDF):

- **Aero (external flow):** body in an air stream (housing, drone, spoiler, vehicle shape) → drag, lift, pressure
  distribution, wake.
- **Fluid (internal flow):** pipes, channels, valves, heat sinks, manifolds → pressure loss, flow rate, velocities,
  dead-water zones.

**Accuracy target: < 2 % for all validation cases** (the user's requirement, same as for FEM).

## Basic decision: solver

An own flow solver would be far larger than the structural solver (turbulence, pressure–velocity coupling,
stability). Therefore integrate a proven open-source solver; SimCraft does preparation, meshing, control, evaluation
and assessment – as it does today with gmsh and PARDISO.

| Option | Advantages | Disadvantages |
|---|---|---|
| **SU2** (chosen) | Ready Windows programs, portable. Reads gmsh meshes (`.su2`). Incompressible and compressible, SA/SST, heat transfer. LGPL, called as a separate program. Multi-core via OpenMP build without MPI (phase 0). | Near-wall prism layers in 3D with gmsh are laborious. Computing time ~7 µs/node/iteration (8 threads). |
| OpenFOAM (blueCFD-Core) | Very powerful, snappyHexMesh creates wall layers automatically. | Several GB, unwieldy on Windows, controlled via many text files. |
| Own lattice Boltzmann solver (Numba, voxels) | No third-party program, live preview in seconds. | Coarse (c_D ±15 %), not reliable as the only solver. |

**Recommendation:** SU2 as main solver; optionally later lattice Boltzmann as "wind tunnel preview" (phase 9).

**First stage:** steady, incompressible (< Mach 0.3: air < ~100 m/s, all liquids), laminar or turbulent (SST).
Transient, compressible and heat transfer later.

## Phases

| # | Phase | Content | Effort |
|---|---|---|---|
| 0 | **Feasibility** | SU2 portable in `_tools\su2`, check multi-core on Windows without installation, gmsh mesh as `.su2`. Pipe flow, sphere and **cylinder benchmark (Schäfer/Turek) with gmsh meshes < 2 %** – go/no-go criterion. | small |
| 1 | **Data model** | Study types `AERO`, `FLUID`. Fluid library (air 20 °C, water, hydraulic oil, water-glycol: ρ, μ, c_p, k). Boundary conditions inlet (velocity/flow rate), outlet (pressure), wall (no-slip/slip), symmetry, far field. Save in `.simcraft`. | small |
| 2 | **Flow domain** | *Aero:* wind-tunnel assistant (box ~3 L in front, 3 L sideways, 8 L behind), direction, velocity, optional floor (fixed/moving); cut out the part with OpenCASCADE. *Fluid:* cavity as fluid body, close openings by click as inlet/outlet. Preview in the 3D view. | medium |
| 3 | **Meshing** | Tetrahedra with refinement at the body and in the wake. **Prism layers at walls mandatory (y⁺ ≈ 1)** for < 2 %; otherwise add snappyHexMesh. y⁺ calculator for the first cell height. Mesh levels coarse/medium/fine. ~3–10 million cells. | large (main risk) |
| 4 | **Solving** | Create the SU2 configuration, start in the background, cancellable. Live chart of residuals and forces (history file). Automatic end when c_D is stable. | medium |
| 5 | **Results** | Velocity, pressure, c_p, wall shear stress, y⁺. Section planes with slider. Streamlines. Forces/moments with c_D, c_L, frontal area automatic. Fluid: Δp inlet/outlet, flow rate, zeta. Timeline: moving particles. | medium |
| 6 | **Assessment** | Validity (Re, Ma, convergence, y⁺ for the model, mesh). **Mesh study in every computation:** three mesh levels, Richardson extrapolation, mesh error in the assessment and PDF ("mesh error c_D ≈ 0.8 %"). Physics: separation, pressure loss, c_D comparison, hints ("round the trailing edge"). | medium |
| 7 | **Coupling** | Surface pressure as load in a static study (one-way FSI: does the spoiler hold at 200 km/h?). Pass heat transfer coefficients to the thermal study. | medium |
| 8 | **PDF report** | Initial situation (fluid, velocity, domain, mesh), pressure/velocity pictures, streamlines, sections, force table, convergence, mesh error, conclusion. | small |
| 9 | *Optional: wind tunnel preview* | Lattice Boltzmann on voxels (Numba), animated flow around in seconds for comparing shapes. | medium |
| 10 | *Later* | Transient (vortex shedding), compressible, conjugate heat transfer, rotating parts (fans, propellers). | large |

## Validation (mandatory before every release, target < 2 %)

Against wind-tunnel measurements 2 % is not achievable: turbulence models (RANS) deviate 5–20 % from experiments
where flow separates, and the measurements themselves scatter by several per cent. Therefore checks against **exact
solutions and precise reference computations** – they prove the error that SimCraft itself causes.

| Case | Reference | Target |
|---|---|---|
| Laminar pipe flow (Hagen-Poiseuille) | exact: Δp = 128 μ L Q / (π d⁴), profile | < 2 % |
| Laminar gap flow (Couette / plane channel) | exact | < 2 % |
| Laminar flat plate (Blasius) | c_f = 0.664 / √Re_x | < 2 % |
| Lid-driven cavity, Re 100 / 1000 | Ghia et al. 1982, Erturk 2005 | < 2 % |
| Cylinder in a channel, Re 20 (Schäfer/Turek 2D-1, 3D-1Z) | c_D = 5.5795, Δp = 0.1175 (2D) | < 2 % |
| Sphere laminar, Re 100 | high-accuracy reference computation, c_D ≈ 1.09 | < 2 % |
| Turbulent flat plate SA/SST (NASA Turbulence Modeling Resource) | converged reference computations | < 2 % |
| NACA 0012, α = 0°/10°/15°, SA/SST (NASA TMR) | converged reference computations c_L, c_D | < 2 % |
| *Later:* laminar heat transfer in a pipe | Nu = 3.66 / 4.36 (exact) | < 2 % |

**Plausibility cases** (the deviation is reported, does not decide pass/fail): sphere Re 10⁴–10⁵ (c_D ≈ 0.40–0.47),
Ahmed body 25° (c_D ≈ 0.29).

## Risks

1. ~~Near-wall mesh layers in 3D with gmsh~~ – solved in phase 3 with own prism generation (see
   [PHASE3.md](cfd/PHASE3.md)); snappyHexMesh not needed.
2. ~~SU2 multi-core on Windows without installation~~ – done: OpenMP build (`-t <threads>`), no MPI needed.
3. Computing time/memory: measured ~7 µs per node and iteration (8 threads) → 3 million nodes ≈ 35–100 min. Check an
   MPI build and multigrid (`MGLEVEL`) before phase 3. Progress and cancel are needed.
4. Expectation: < 2 % applies to the computation (mesh, solver), not to the comparison RANS ↔ reality with
   separation – must be stated clearly in the assessment and PDF.
5. Package size: SU2 + ~50–150 MB.

## Order

Phase 0 as prototype → go/no-go. On go: 1 → 2 → 3 → 4 → 5 first for **internal flow** (domain and mesh simpler),
then aero, then 6 → 8 → 7, phase 9 when needed.
