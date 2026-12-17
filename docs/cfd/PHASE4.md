# Flow – phase 4 (solving from the GUI)

As of: 2026-12-09 · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md) · before: [PHASE3.md](PHASE3.md)

## Result

*Solve* now solves flow studies completely. If needed, domain and mesh are created first, then SU2 runs in the
background.

- **Cancel:** *Stop* in the ribbon cancels; the intermediate state is evaluated.
- **History:** the new tab *History* shows the pressure residual (log) and, for aero, c_D live per iteration.
- **Values:**
  - Aero: drag, lift, side force [N], c_D, c_L, frontal area, dynamic pressure.
  - Internal flow: static and total pressure loss, flow rate, velocity and pressure per opening.
  - Both: maximum velocity, iterations, convergence.
- **Assessment:** a short plain-language summary. The actual assessment with mesh study follows in phase 6.

Code:
- `src/simcraft/cfd/run.py`: `make_config` (study → SU2), `solve`, `evaluate`, `FlowResult`
  (`result.json` in the case folder `…\solve`), `assess`.
- `gui/convergence.py`: history chart.
- `main_window.py`: `run_flow`, `stop_flow`, `_show_flow_result`.

Tests: `src/tests/cfd_run_test.py [kugel rohr rohrbogen koerper]`, `gui_flow_smoke.py` (solving, history, stop).

## Configuration from the study (`make_config`)

| Boundary | SU2 |
|---|---|
| `inlet` (aero) | velocity inlet in flow direction |
| `inlet_<i>` (fluid) | velocity normal to the cap (normal from the mesh); flow rate and mass flow are controlled (`su2.regulate_inflow`) |
| `outlet`, `outlet_<i>` | pressure outlet (gauge pressure from the boundary condition, aero 0) |
| `far`, `symmetry_<i>` | `MARKER_SYM` |
| `slip_wall_<i>` | `MARKER_EULER` |
| `ground` | fixed: no-slip wall **with prism layers**; moving: frictionless (approximation) |
| `wall` | no-slip wall |

**Laminar:** unchanged, the validated setting from phases 0–3 (FDS, MUSCL without limiter, CFL 1000, LU_SGS).

**Turbulent:** `INC_RANS` with SST. Free-stream turbulence 1 %, viscosity ratio 10. The CFL number is raised
adaptively from 20 to at most 500. Venkatakrishnan limiter with coefficient 20.

**Stop:**
- Aero: Cauchy criterion on c_D (10 iterations, 10⁻⁴).
- Internal flow: relative drop of the pressure residual, laminar 10⁻⁶, turbulent 10⁻⁴.
- At most *Iterations* (default 2000).

Measurement (`cfd_bench.py --base kugel_100_medium`, 340,000 nodes):

| Variant | Time | Iterations | c_D |
|---|---|---|---|
| rms[P] < 10⁻¹⁰ (before) | 95 s | 64 | 1.07137 |
| rms[P] < 10⁻⁹ | 75 s | 43 | 1.07158 |
| **Cauchy 10⁻⁴ (new, aero)** | **72 s** | 45 | 1.07155 (+0.02 %) |
| Cauchy 10⁻⁵ | 90 s | 61 | 1.07137 |
| 16 threads | 111 s | 88 | 1.07132 |
| CFL 10⁴ | 92 s | 64 | 1.07136 |

Since phase 1 the settings are already fast. Part of the time is fixed, independent of the stopping criterion
(reading the mesh, preprocessing).

## Problems found and solutions

1. **`\` in the mesh path:** SU2 reads `\` as a line continuation. Paths in the configuration with `/`.
2. **SST needs `SOLVER= INC_RANS`.** With `INC_NAVIER_STOKES` SU2 aborts.
3. **SST does not start from fluid at rest** (k, ω from |v| = 0 → NaN). Start with the inlet velocity.
4. **MUSCL without limiter diverges with SST** in iteration 2–3. The wall cells at y⁺ ≈ 1 are extremely flat (body
   30 m/s: 10.7 µm). Venkatakrishnan stabilises. With the default coefficient 0.05, however, it also limits in smooth
   regions, practically computes first order there, and the residual stalls at 10⁻⁴·³. With coefficient 20 it only
   limits at strong jumps.
5. **A fixed floor without wall layers clogs the wind tunnel.**
   - The first floor cell was ~50 mm high.
   - The SST wall value ω = 60 ν/(β₁ d²) thus becomes tiny (≈ 4/s). The eddy viscosity becomes huge, and the floor
     boundary layer is over 150 mm thick after 1 m.
   - Consequence: the core accelerates from 30 to 40 m/s, the pressure drops by 600 Pa, and the body saw +300 Pa on
     all faces (c_L = −1.0).
   - Solution: with a fixed floor the floor gets prism layers too (`mesh.py`, groups `wall` + `ground`). The
     refinement stays at the part.
   - SU2 wall functions (`MARKER_WALL_FUNCTIONS`) crash in the incompressible OpenMP build.
6. **Flow rate at the boundary:** on coarse meshes it is about 1 % inaccurate (nodal values, as in phase 3). The
   mass-balance check therefore uses the 2 % tolerance.

## Validation and tests

`cfd_run_test.py` goes through the same chain as the GUI (study → domain → mesh → `run.solve`):

| Case | Result | Target | |
|---|---|---|---|
| Sphere Re 100, laminar, mesh medium | c_D = 1.0732 (reference 1.087), 41 it., 3 min | < 2 % | ✓ 1.27 % |
| Pipe Re 50, laminar, 0.0236 l/min controlled | Δp in the core 1.13 % to Hagen-Poiseuille, flow rate 1.27 %, mass balance 1.20 % | < 2 % | ✓ |
| Body on fixed floor, 30 m/s, SST, mesh coarse | c_D = 0.316, c_L = 0.39; averaged over 200 iterations, end after 1050 iterations (15 min) | plausible 0.2–1.5 | ✓ |
| Pipe bend 10 l/min, SST, mesh coarse | **not converged**, mass balance violated → assessment "result unusable" | marking | ✓ (known limit) |

The checks `validate.py`, `gui_smoke.py`, `cfd_domain_test.py`, `cfd_mesh_test.py grob --su2` and `gui_flow_smoke.py`
passed. The GUI test checks the fluid computation (key figures, history), saving and loading as well as the stop for
the aero body: it ends after 15 iterations, and the intermediate state is evaluated.

### Outlet extension

In the pipe bend the outlet is only about 4 D behind the bend. Fluid flowed back at the pressure outlet, with peaks of
25–40 m/s, laminar and turbulent alike. Every outlet is therefore extended straight by 5 hydraulic diameters in the
flow domain (`domain._extend_outlets`, no-slip wall with layers). The outlet pressure is measured at the part opening
(`run._plane_pressure`), not at the end of the extension. So the friction of the extension does not count towards the
pressure loss. Pipe with extension: Δp in the core 1.13 % (before 1.26 %).

### Turbulent internal flow with deflection (solved in [phase 4b](PHASE4B.md))

The pipe bend with SST still does not converge on the coarse mesh. Tested with 300 iterations each:

| Variant | Result |
|---|---|
| adaptive CFL (chosen) | CFL stays at 10–16, field not steady after 2000 it. (pressure waves between inlet and outlet) |
| looser linear tolerance (CFL rises to 500–1000) | diverges, up to 376 m/s |
| fixed CFL 10 | peaks 41 m/s |
| restart from restart file | unremarkable, not the cause |

The reason has not been found yet. Candidates are the 21 layers that fill 68 % of the radius, the gradient method at
cells with aspect ratio up to 209, and the start from the homogeneous field.

Protection until then:
- The mass balance is checked. From 5 % deviation the assessment shows red "result unusable".
- After a non-converged run the flow-rate control computes no further round and does not correct implausible
  measurements (factor outside 0.7–1.4).
- Follow-up rounds of the control measure the residual absolutely (target = residual reached in round 1). Before,
  the relative criterion counted from every restart, and every round ran to the iteration limit.

### Turbulent convergence at a bluff body

Body 120 mm on fixed floor, 30 m/s, coarse mesh with 115,000 nodes, 500 iterations each:

| CFL | c_D after 500 it. | Residual |
|---|---|---|
| adaptive from 20 (chosen) | 0.336, calm | 10⁻²·²⁹ |
| fixed 100 | 2.8, jumps | 10⁻²·⁰ |
| fixed 500 | −7.0, nonsense | 10⁻²·⁰ |
| adaptive from 50, faster | 0.96, wanders | 10⁻²·⁰ |

- The adaptive CFL stays at the minimum (10) all the time: SST does not accept larger steps on this body.
- After 2000 iterations (817 s) c_D is 0.282 but still drifts by 1–4 % per 200 iterations.
- Separation at the blunt trailing edge is really unsteady; a steady computation oscillates there.

Therefore there is an additional end for aero: if the mean of c_D over two consecutive windows of 200 iterations
changes by less than 0.5 %, the computation ends. The forces are then averaged over the last window, and the
assessment states the fluctuation.

Without convergence a note appears in the assessment. Turbulent cases in `cfd_run_test.py` are therefore
plausibility checks (convergence is reported, not required).

## Open

- ~~Turbulent internal flow with deflection (pipe bend) does not converge~~ → solved in [phase 4b](PHASE4B.md)
  (two-stage SST start).
- Turbulent convergence of bluff bodies: a finer mesh in the wake, a start from the laminar solution or a transient
  computation (phase 10) could help.
- Result fields in the 3D view (velocity, pressure, sections, streamlines) → phase 5.
- Mesh study and assessment → phase 6; PDF → phase 8.
- Turbulent validation cases with reference (flat plate, NACA 0012 from NASA TMR) are still pending. The turbulent
  cases have so far only been checked for plausibility.
- ~~Moving floor as a real moving wall~~ → [phase 4b](PHASE4B.md).
