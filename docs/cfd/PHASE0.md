# Flow – phase 0: SU2 feasibility

As of: 2026-12-09 · Result: **GO for SU2** · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md)

## Summary

| Question from the roadmap | Result |
|---|---|
| Does SU2 run portably without installation? | **Yes.** `SU2_v8.6.0_win64-omp.zip` (official release, 28 MB). `SU2_CFD.exe` (25 MB) and `SU2_SOL.exe` in `_tools\su2` are enough. |
| Multi-core without an MPI installation? | **Yes.** The OpenMP build computes with `SU2_CFD.exe -t <threads>`, MS-MPI is not needed. Risk 2 of the roadmap is done. |
| gmsh mesh → SU2? | **Yes.** `gmsh.write("mesh.su2")` writes mesh and boundary markers directly from the physical groups (names = `MARKER_TAG`). 2D and 3D tested. `Mesh.ScalingFactor = 1e-3` converts mm → m. |
| < 2 % against exact solutions and benchmarks? | **Yes**, see below. All three cases passed. |

## Validation (`src/tests/cfd_validate.py`)

Call: `..\_tools\python\python.exe tests\cfd_validate.py [rohr|zylinder|kugel][=parameters]`, working folder
`cache\cfd_validate\<case>` (not in git). Machine: i9-11900K, 8 cores / 16 threads.

### Pipe flow Hagen-Poiseuille (3D, tetrahedra)

D = 10 mm, L = 100 mm, water, Re = 50. Evaluated in the developed region x = 40 … 90 mm. The check is against the
flow rate Q actually passing through, integrated over the cross-section.

| Mesh (core / wall) | Nodes | Δp | u_max | Time |
|---|---|---|---|---|
| 0.5 / 0.5 mm | 48,539 | 3.82 % ✗ | 1.29 % | 70 s* |
| 0.5 / 0.25 mm | 65,561 | 2.64 % ✗ | 1.13 % | 90 s* |
| **0.35 / 0.35 mm** | 131,801 | **1.66 %** ✓ | **0.60 %** ✓ | 219 s* |

\* still measured with the old solver settings (CFL 100, inner solver 30 iterations at 10⁻⁸), today about 3.5 times faster.

Convergence about 2nd order (3.82 % → 1.66 % at h/1.43). For < 2 % in the pressure loss **≥ 14 nodes across the
radius** are needed. The velocity profile is parabolic already on the coarse mesh (0.2 to 0.4 % RMS).

### Cylinder in a channel, Schäfer & Turek 2D-1 (2D, triangles)

Re = 20, parabolic inlet (profile via `SPECIFIED_INLET_PROFILE`). Reference: c_D = 5.57954, Δp = 0.117520 (John & Matthies 2001).

| h cylinder / outside | Nodes | c_D | Δp | c_L (ref. 0.010619) | Time |
|---|---|---|---|---|---|
| 0.002 / 0.02 m | 6,435 | 0.10 % ✓ | 1.07 % ✓ | 0.00863 | 6 s |
| 0.001 / 0.01 m | 24,943 | 0.26 % ✓ | 0.37 % ✓ | 0.00994 | 22 s |
| 0.0005 / 0.005 m | 98,111 | 0.19 % ✓ | 0.09 % ✓ | 0.01030 | 96 s |

The lift is very small (c_L ≈ 0.01) and visibly converges to the reference. It is unsuitable for a 2 % check, so it
is only reported.

### Sphere Re = 100 (3D, tetrahedra, quarter model)

D = 1 m, U = 1 m/s, ν = 0.01 m²/s. Domain x = −10 … 20 D, y, z = 0 … 10 D, symmetry planes y = 0 and z = 0 (flow
axisymmetric up to Re ≈ 210), frictionless sides, wake refinement up to 4 D. Reference: c_D = 1.087 (Johnson & Patel
1999; other sources 1.08 to 1.10).

| h sphere / wake / outside | Nodes | c_D | Dev. | Time |
|---|---|---|---|---|
| 0.025 / 0.08 / 1.5 m | 10,646 | 1.0730 | 1.29 % ✓ | 11 s |
| 0.0125 / 0.04 / 0.75 m | 72,970 | 1.0751 | 1.10 % ✓ | 120 s |
| 0.008 / 0.025 / 0.5 m | 267,245 | 1.0809 | 0.56 % ✓ | 612 s |

The value converges monotonically to the reference. The rest is partly mesh, partly domain influence: blockage by the
side walls at 10 D would rather increase the drag, so the error comes from the mesh.

## Findings for the next phases

1. **Inlet as flow rate (phase 1):** SU2 stores values at the nodes (vertex-based). The nodes on the inlet/wall edge
   stick (u = 0), so a velocity specification loses a boundary ring of width ≈ h/2: in the pipe 5 to 8 % of the flow
   rate. The incompressible solver has **no mass-flow inlet** (only `VELOCITY_INLET` or `PRESSURE_INLET`). SimCraft
   therefore has to control the flow rate itself: solve, measure Q at the outlet, scale the inlet velocity by
   Q_target/Q_actual, continue with a restart. Alternative: an inlet profile that is zero at the boundary (developed
   pipe flow).
2. **Evaluate outputs ourselves:** `Avg_Massflow` from `MARKER_ANALYZE` gave an implausible value in the pipe
   (≈ 1/120 of the expected, cause open). Forces (`CD`, `CL`), however, are correct. SimCraft evaluates flow rate and
   pressure differences itself from the restart CSV (interpolation, integration).
3. **Reference values of the coefficients:** SU2 forms c_D and c_L with `INC_DENSITY_INIT`, the magnitude of
   `INC_VELOCITY_INIT` and `REF_AREA` (2D: reference length). Confirmed by the cylinder (0.1 %). So in SimCraft set
   `INC_VELOCITY_INIT` = free-stream velocity.
4. **Solver settings:** CFL 1000 with an inner FGMRES/ILU solver of 10 iterations at 10⁻⁴ is 3.5 times faster than
   CFL 100 with 30 iterations at 10⁻⁸ with the same result (pipe, 48 k nodes: 80 s → 23 s). Now the default in
   `su2.inc_base`.
5. **Convergence criterion:** the absolute `rms[P]` depends on the units. In the pipe with Δp ≈ 0.08 Pa it starts at
   −9.6 already. For the product version use the Cauchy criterion on the target quantity (c_D, Δp) plus residual drop
   instead (phase 4).
6. **Computing time:** about 7 µs per node and iteration with 8 threads, plus 3.5 s of preparation. Extrapolated to
   3 million nodes: ≈ 20 s per iteration, so 35 to 100 min for 100 to 300 iterations. That is too slow for the target
   of 10 to 60 min. To check: the MPI build (usually scales better than OpenMP with SU2, but needs msmpi.dll) and
   multigrid (`MGLEVEL`).
7. **2D meshes:** `MARKER_INLET` and `INC_VELOCITY_INIT` require three components in 2D as well.
8. **Mesh fineness:** for < 2 % walls need ≥ 14 nodes across the radius (pipe) or h ≈ D/100 at the body (cylinder).
   This confirms the roadmap: near-wall refinement is mandatory (phase 3).

## Decision

**GO:** SU2 8.6.0 (OpenMP) becomes SimCraft's flow solver. The next step is **phase 1** (data model: study types
AERO/FLUID, fluid library, boundary conditions, flow-rate control per finding 1). In parallel the computing-time
point 6 should be clarified before phase 3 creates large meshes.

## Licence

SU2 is under LGPL 2.1. SimCraft calls `SU2_CFD.exe` as a separate program and does not link against it. When the EXE
is distributed, the licence text and the reference to the source (github.com/su2code/SU2) must be included. This is
added in `build.ps1` when it is integrated (phase 4).
