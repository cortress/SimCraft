# Flow – computing time, phase 1 (data model) and phase 2 (flow domain)

As of: 2026-12-09 · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md) · before: [PHASE0.md](PHASE0.md)

## 1. Computing time SU2

Test case: sphere Re 100, quarter model, about 73,000 nodes (`cache/cfd_validate/kugel_hs0.0125_hw0.04`),
16 logical processors. Script: `src/tests/cfd_bench.py` (variants in the dict `VARIANTS`).

| Variant | Threads | Time | Iterations | ms/iteration | c_D |
|---|---|---|---|---|---|
| FGMRES + ILU (previous default) | 8 | 68.8 s | 131 | 525 | 1.07505 |
| FGMRES + ILU | 16 | 113.0 s | 329 | 343 | 1.07505 |
| FGMRES + ILU | 4 | 78.6 s | 85 | 925 | 1.07505 |
| **FGMRES + LU_SGS (new default)** | 8 | **48.5 s** | 144 | 337 | 1.07505 |
| FGMRES + Jacobi | 8 | 313.4 s | 1766 | 177 | 1.07505 |
| ILU, 5 linear iterations | 8 | 351.6 s | 842 | 418 | 1.07505 |

**Result:** c_D is identical in all variants (same convergence criterion). Adopted in `su2.py`:
- Preconditioner **LU_SGS** instead of ILU (−30 % time).
- Default threads **logical cores / 2** (= physical cores). With 16 threads ILU needs more iterations (the OpenMP
  split weakens the preconditioner) and is slower overall.
- Overall since phase 0: old setting (CFL 10, ILU 20 it. at 10⁻⁶) → now about **5× faster**.

Re-check with the new default: pipe (with control) Δp 1.50 %, u_max 0.63 %; sphere c_D 1.10 % – unchanged.

**Not measured any more (series aborted for the PC change):** multigrid `mg2`/`mg3`, CFL 10⁴, stop by Cauchy
criterion on c_D (`cauchy`, `cauchy_mg2`, `cauchy_lusgs…`) and relative residual drop (`rel4_…`). The Cauchy
criterion in particular promises a lot: for sphere and cylinder c_D is fixed to 4 digits after a fraction of the
iterations, but the computation continues until rms[P] < 10⁻¹¹. Continue with
`..\_tools\python\python.exe tests\cfd_bench.py mg2 mg3 cfl1e4 cauchy_lusgs rel4_lusgs` (folders already measured in
`cache/cfd_bench` are recomputed).

## 2. Phase 1 – data model

**Study types** (`simcraft/model.py`): `AERO` "Aerodynamics (external flow)" and `FLUID` "Flow (internal flow)",
`FLOW_KINDS`, `Study.is_flow`. New studies in the ribbon *Study › New study › Aero / Flow* and in the "+" menu.

**Fluid library** (`simcraft/fluids.py`, SI units like SU2):

| Fluid | ρ [kg/m³] | μ [Pa·s] | c_p [J/(kg·K)] | k [W/(m·K)] | c [m/s] |
|---|---|---|---|---|---|
| Air 20 °C | 1.204 | 1.813·10⁻⁵ | 1005 | 0.0257 | 343.2 |
| Air 40 °C | 1.127 | 1.907·10⁻⁵ | 1007 | 0.0271 | 355.3 |
| Water 20 °C | 998.2 | 1.002·10⁻³ | 4184 | 0.598 | 1482 |
| Water 60 °C | 983.2 | 0.467·10⁻³ | 4185 | 0.651 | 1551 |
| Water-glycol 50 % 20 °C | 1071 | 3.9·10⁻³ | 3300 | 0.38 | 1600 |
| Hydraulic oil HLP 46 (40 °C) | 862 | 0.0397 | 1900 | 0.13 | 1400 |
| Hydraulic oil HLP 46 (20 °C) | 875 | 0.112 | 1850 | 0.13 | 1450 |

New aero studies start with air 20 °C, fluid studies with water 20 °C.

**Boundary conditions** (click faces, ribbon *Loads & supports › Flow*):

| Type | Studies | Values |
|---|---|---|
| Inlet | Fluid | velocity [m/s], flow rate [l/min] or mass flow [kg/s] (`BC.flow_spec`, `BC.value`) |
| Outlet (pressure) | Fluid | static gauge pressure [Pa], usually 0 |
| Frictionless wall | Aero, Fluid | – |
| Symmetry plane | Aero, Fluid | – (half model) |

All other part faces are no-slip walls. For aero, inlet, outlet and channel walls follow from the wind tunnel.

**Flow settings** (`model.FlowSettings`, card *Flow* in the left panel): fluid, free-stream velocity, direction
(±X/±Y/±Z), floor (none / fixed / moving), upstream/downstream/lateral distance in part lengths L (default 3 / 8 / 3),
fluid region (cavity or part = fluid), flow type (automatic / laminar / turbulent SST), iterations. Saved in the
`.simcraft` file (`Study.to_json` → `"flow"`); older projects without `"flow"` load unchanged.

**Key figures** live in the card: Reynolds number (aero: part length, fluid: circle diameter of the inlet face from
the domain) and Mach number for gases with a warning above 0.3. "Automatic" chooses laminar below Re 1000 (aero) or
2300 (fluid), otherwise SST – this is a rule of thumb and will be refined in phase 6 (assessment).

**Flow-rate control** (`cfd/su2.py: regulate_inflow`): solve, integrate Q per inlet over the boundary triangles
(`flow_rate`, nodal values linear), scale the inlet velocity by Q_target/Q_actual, continue with a restart until
±0.5 %. **Checked** (`cfd_validate.py rohr`): after control 99.18 % of the target flows through the pipe
cross-section (inlet velocity 1.052 × u_m, 83 s), Δp for the target flow rate 0.66 % off. The remaining 0.8 % arise
because the control measures the flow rate *at the inlet boundary*, the test *in the pipe* – the sticking boundary
nodes lie at the boundary. It is below 2 % and can be refined in phase 4 (measurement on a section shortly behind the
inlet).

## 3. Phase 2 – flow domain (`simcraft/cfd/domain.py`)

Ribbon *Study › Compute › Domain* (or *Solve*, which for now only creates the domain). Runs in the background in its
own gmsh model; the part model stays unchanged. Result: `domain.brep` (mm) + `domain.json` in
`%LOCALAPPDATA%\SimCraft\cfd\<pid>_<study>`, boundaries as named groups (= later SU2 markers).

**Aero – virtual wind tunnel:** box around the part, part cut out. Groups `inlet`, `outlet`, `far` (sides and top,
later frictionless), `ground` (with floor: bottom of the channel = bottom of the part), `wall` (part),
`slip_wall_<i>` / `symmetry_<i>` for part faces marked accordingly. In addition the frontal area normal to the flow
(rasterising the silhouette, 400 × 400) as the reference area for c_D.

**Fluid – cavity with caps:** for every planar end face clicked as inlet/outlet a cap is created from its largest
inner contour (annular face at the pipe end → circular disc). Then: bounding box − part, fragmented with the caps;
fluid region = all sub-volumes that do not touch the bounding box. If a cap is missing there is no closed inner
space → clear error message.

**Fluid – the part is the fluid body:** the volume model itself is the fluid (if the inner space was modelled in the
CAD). Inlet/outlet are then directly the clicked faces.

Domain faces are classified geometrically after re-reading the BREP (channel planes, cap centroid, matching centroid
+ area with the CAD faces → `face_origin`).

**Display:** fluid – part semi-transparent, fluid region blue, inlet/outlet coloured. Aero – channel as a faint hull
with edges, inlet blue, outlet red, floor, arrow of the free stream with velocity. If settings that affect the domain
change, "⚠ Settings changed – rebuild domain" is shown.

**Tests:** `src/tests/cfd_domain_test.py` (geometry) and `src/tests/gui_flow_smoke.py` (GUI).

| Check | Result |
|---|---|
| Pipe bend cavity: fluid volume = π R_i² · pipe length (57,438 mm³) | 0.00 % |
| Pipe bend part as fluid: volume = part volume | 0.00 % |
| Body +X with floor: frontal area 50·40 − (4−π)·8² | 0.03 % |
| Body −Y: frontal area 120·40 − (4−π)·8² | 0.24 % |
| Channel length, floor height, position of inlet/outlet | exact |
| Fluid volume + part volume = channel volume | 0.00 % |
| GUI: Reynolds number pipe bend 10 l/min water (Re ≈ 10,570) | < 1 % |

**Sample parts** (`build/make_flow_samples.py`): `samples/rohrbogen.step` (pipe 24/20 mm, 90° bend R 40),
`samples/koerper.step` (rounded box 120 × 50 × 40 mm, 10 mm ground clearance).

## 4. Limits / open

- Flow direction only along the axes (±X/±Y/±Z); inclined flow (angle of attack) later.
- Caps only for planar end faces with an inner contour; takes the largest inner contour (for flanges with holes thus
  the main bore).
- The moving floor is in the model but only takes effect with solving (phase 4).
- Meshing (phase 3) and solving in the GUI (phase 4) are still missing – for flow studies *Solve* only creates the
  domain for now.
