# Flow – phase 5 (results in the 3D view)

As of: 2026-12-09 · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md) · before: [PHASE4.md](PHASE4.md)

## Result

After *Solve* the 3D view shows the flow field. It is controlled in the ribbon *Results*: the field is chosen under
*Result*, the display in the new group *Flow*.

| Field | Where | Note |
|---|---|---|
| Velocity [m/s] | section, streamlines | default for internal flow |
| Pressure [Pa] | wall, section, streamlines | gauge pressure against the outlet |
| Pressure coefficient c_p | wall, section, streamlines | aero only, default; scale symmetric about 0 |
| Total pressure [Pa] | wall, section, streamlines | p + ½ρv² |
| Wall shear stress [Pa] | part wall | from the first prism layer, 2nd order |
| y⁺ | part wall | check of the wall layers (SST needs ≈ 1) |
| Turbulent energy k [m²/s²] | section, streamlines | turbulent only |

Display:
- **Section** ⊥ X, Y or Z, with a slider for the position; the position in mm is shown next to it.
  - Default aero: side section through the middle of the part.
  - Default internal flow: section normal to the smallest extent, i.e. through the pipe axis.
  - For aero, section and streamlines are limited to a window around the part: 1 L in front, 2.5 L wake, 0.75 L to
    the side. Otherwise the part would be a dot in the 1.4 m channel.
- **Streamlines:**
  - Aero: seed points on a rake 0.3 L in front of the part across the frontal area (+10–20 %).
  - Internal flow: random on the inlets, weighted by area.
  - Coloured with the chosen field; light grey for wall fields.
- **Part wall:**
  - Coloured for wall fields.
  - Otherwise transparent (20 %) for internal flow so that section and streamlines are visible in the pipe.
  - Otherwise grey for aero.
- **Mesh:** mesh lines on wall and section. **Bands** from the FEM display apply here too (12 colour bands).
- **View at first display:** normal to the section (aero from the side, pipe bend from the top).
- Key figures and assessment now state y⁺ at the wall (mean and max). For a turbulent computation with y⁺ > 5 a note
  appears.
- For flow, *PDF report* (phase 8) and *CSV* are disabled, *Image* and *VTU* remain.

Code:
- `src/simcraft/cfd/fields.py`: `load` (restart.csv + mesh_view.npz → `FlowField`), `wall_shear`, `slice_plane`,
  `streamlines`, `seeds`, `cut_default`, `cut_range`, `view_box`.
- `main_window.py`: `_fill_flow_result_ui`, `_show_flow_field`; the fields are loaded in the background after the
  computation (`run_flow`).

## Wall shear stress and y⁺

SU2 writes no wall quantities with `RESTART_ASCII`. SimCraft computes them itself from the node stack of the prism
layers:
- Every wall node w has, via the normal prism edges, a neighbour in layer 1 (distance d₁) and one in layer 2 (d₂).
- With u(0) = 0 and u_t(y) ≈ a y + b y²:
  τ_w = μ · |u₁ d₂² − u₂ d₁²| / (d₁ d₂ (d₂ − d₁)),  y⁺ = d₁ √(τ_w/ρ) / ν.
- Only 1st order (u₁/d₁) is 1.75 % too low in the laminar pipe (parabolic profile); 2nd order is exact in the profile.
- Wall nodes without layers (layers faded out, e.g. floor contact) get no value and appear grey.

## Bug found

`mesh_view.npz` stores the nodes in **mm**. The mesh display from phase 3 additionally multiplied by 1000. The mesh
was thus drawn 1000 times too large. It went unnoticed because the camera fits it and the part is hidden then. Fixed
in `_flow_mesh_view`.

## Validation (`src/tests/cfd_fields_test.py`)

Uses the computations from `cfd_run_test.py rohr kugel`:

| Check | Result | Target |
|---|---|---|
| Pipe Re 50: τ_w = 8 μ ū / D (Hagen-Poiseuille) in the core | 1.32 % | < 2 % ✓ |
| Pipe: maximum velocity in the section = 2 ū | 1.20 % | < 5 % ✓ |
| Pipe: streamlines from inlet to outlet | up to x = 149.6 mm (end of the extension) | ✓ |
| Sphere Re 100: c_p at the stagnation point | 1.107 (Re 100: slightly above 1 due to viscosity) | 1.0–1.15 ✓ |
| Sphere: c_p minimum at the flank | −0.57 | < −0.3 ✓ |

`gui_flow_smoke.py` additionally checks:
- Fields in the selection; section, streamlines and wall are drawn; slider and axis work; wall field without section.
- Aero stop after 110 iterations: the intermediate state of iteration 100 is shown.

Screenshots: `cache/shots/fluid_rohrbogen_geschwindigkeit.png`, `fluid_rohrbogen_yplus.png`, `aero_koerper_cp.png`,
`aero_koerper_geschwindigkeit.png`.

## Addendum 2026-12-10 (points open until then)

- **Particles in the timeline:** on every streamline 6 particles move with the real velocity (`Viewer.set_particles`,
  time from `IntegrationTime` of the streamlines, mm / (m/s) = ms).
  - One pass of the timeline corresponds to the time in which three quarters of the lines have been traversed.
  - The display on the right shows "Particles t = … s". Playback runs continuously (not back and forth as for FEM).
- **Probing values:** a click on the section plane shows the interpolated value, a click on the wall the value at the
  nearest wall node, with unit and position in the status bar.
- **Loss coefficient ζ** = total pressure loss / (½ ρ v²) with v at the (first) inlet, in the value table.
- **Flow results in the project:** domain, mesh and result of every flow study are packed into the `.simcraft` file
  under `flow/<study>/` and loaded on opening. Recomputing is not needed. Only current results are saved; the mesh
  signature must match the study.
- `gui_flow_smoke.py` checks all of this. Image: `cache/shots/fluid_rohrbogen_teilchen.png`.

## Open

- Forces and moments per part face → with phase 6 (assessment).
