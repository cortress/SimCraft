# Flow – phase 3 (meshing)

As of: 2026-12-09 · Roadmap: [../ROADMAP-CFD.md](../ROADMAP-CFD.md) · before: [PHASE1_2.md](PHASE1_2.md)

## Result

The flow domain from phase 2 is meshed automatically. The core holds tetrahedra, all no-slip walls get prism layers
with a first cell height for y⁺ ≈ 1. There are three mesh levels. The mesh goes to SU2 as `.su2` without rework.

- Module `src/simcraft/cfd/mesh.py`, call `mesh.build(dom, study, out_dir, level, layers=True)` → `FlowMesh`
  (saved as `mesh.json`, mesh `mesh.su2`, display `mesh_view.npz`).
- GUI: in flow studies *Mesh* creates the flow mesh (the domain first, if needed). *Solve* creates domain and mesh;
  the solving itself follows in phase 4. The *Flow* card now has:
  - the choice *Mesh* (coarse/medium/fine);
  - *Wall layers (prisms)*;
  - *Show mesh (section)*;
  - a mesh summary (nodes, cells, layers, first cell height, y⁺). After changed settings "remesh" appears there.
- The 3D view shows a section through the middle of the part:
  - prisms green, fading-out layers (pyramids) orange, tetrahedra grey;
  - the wall semi-transparent.
- Tests:
  - `src/tests/cfd_mesh_test.py [grob|mittel|fein] [--su2]`: y⁺ calculator, pipe bend, body with floor;
  - `cfd_validate.py rohr_netz=… kugel_netz=…`: validation over the whole product chain;
  - `gui_flow_smoke.py`: meshing in the GUI.

## Method

**Sizes** (`mesh_sizes`). L is the reference length of the domain, f the factor of the mesh level
(coarse 1.6 · medium 1.0 · fine 0.65).

| | Wall | Outside | Wake |
|---|---|---|---|
| Aero | L/50 · f | L/3 · f | L/15 · f (box: body ±0.25 L, 2 L downstream) |
| Fluid | min(D_h/12, L/30) · f | 3 × wall | – |

- The sizes go through gmsh fields (Distance/Threshold, Box, Min) and curvature refinement (20 elements per 2π).
- **Fluid:** up to 0.5 D_h wall distance the wall size is kept, so the pipe centre is fine too. Before, the mesh got
  coarser towards the centre and "fine" was not finer there than "coarse"; Δp therefore got worse with a finer mesh
  (−2.6 %).

**Wall layers** (own generation; gmsh `extrudeBoundaryLayer` fails at cylinder seams).

- **Total thickness and number of layers** (`layer_spec`):
  - The top layer is ≈ 0.4 × wall size so that the transition to the tetrahedra fits.
  - Turbulent: first cell height from y⁺ = 1 with c_f = 0.026 Re^−1/7 (plate, aero) or 0.079 Re^−1/4
    (Blasius, pipe); growth 1.2; at most 30 layers.
  - Laminar: 6 layers, growth 1.25.
- **Direction:** angle-weighted node normals. At edges to openings and to the floor the normal is projected into their
  plane. The neighbouring faces are dragged along in their plane (band morph) so that inlet, outlet and floor stay
  planar.
- **Space:** an exact ray test against all boundary triangles gives the free distance per node.
  - The thickness is at most 0.2 × distance; the thickness is smoothed (slope ≤ 0.5).
  - Where there is no space (gaps, contact points such as a body on the floor), **the layers fade out** (thickness 0).
    Pyramids and tetrahedra are created there instead of prisms.
  - There is no abort as long as at least half of the wall has layers; otherwise the mesh falls back to pure
    tetrahedra with a warning.
- **Core:** the top of the layers is a discrete surface. Together with the other boundaries it gives the core volume,
  which HXT fills with tetrahedra.
- **Check:** all sub-tetrahedra positive, mesh volume = domain volume (warning from 2 %).
- **SU2 boundary markers:** the normals point into the fluid; SU2 reports no reorientation.

## Validation over the product chain

STEP → domain (phase 2) → mesh (phase 3) → SU2. Convergence: relative residual drop 10⁻⁶.

**Pipe laminar** (Ø 10 mm, L = 100 mm, Re 50, flow rate controlled):

| Mesh | Nodes | Δp | u_max | Δp from u_max |
|---|---|---|---|---|
| coarse | 15,000 | 1.26 % | 0.82 % | 0.43 % |
| medium | 41,000 | 0.99 % | 0.31 % | 0.68 % |
| fine | 105,700 | 0.51 % | 0.07 % | 0.44 % |

All values are below 2 % and get smaller with a finer mesh. For comparison: in phase 0 the pure tetrahedral mesh
needed 131,800 nodes for < 2 %.

**Sphere Re 100** (D = 100 mm, full model, far field as symmetry, reference c_D = 1.087):

| Mesh | Nodes | Cells | c_D | Dev. | SU2 |
|---|---|---|---|---|---|
| coarse | 96,700 | 451,000 | 1.0612 | 2.37 % ✗ | 24 s |
| medium | 340,400 | 1,744,000 | 1.0714 | 1.44 % ✓ | 102 s |
| fine | 1,121,900 | 6,122,000 | 1.0825 | 0.41 % ✓ | 361 s |

- The frontal area from the domain is right to 0.05 %.
- "Coarse" is the level for trying out and may be above 2 %. The < 2 % proof applies from "medium"; phase 6 adds the
  mesh study (Richardson) in every computation.

**Mesh tests** (`cfd_mesh_test.py grob --su2`):

| Case | Nodes | Layers | Volume |
|---|---|---|---|
| Pipe bend 10 l/min water | 43,300 | 21 from 30 µm (Re 10,570, detected as turbulent) | 0.88 % |
| Body 120 mm on fixed floor, 30 m/s | 81,400 | 29 from 10.7 µm | 0.00 % |

- For the body the layers fade out at the floor contact (wedge-shaped gap, ≈ 15 % of the wall nodes).
- SU2 reads both meshes and solves.

Meshing time: 1–10 s up to 340,000 nodes.

## Decisions

- **Own prism layers instead of gmsh extrusion or snappyHexMesh.** They are robust at seams, openings and contact
  points, and no third-party program is added.
- **Fading layers instead of aborting.** Gaps and contact points occur all the time in real parts. With fading the
  mesh is slightly coarser there, and everything else keeps its layers.
- **The floor gets no layers** (only "wall" = part). With a fixed floor the boundary layer on the floor is usually
  secondary for c_D. For the moving floor it is unnecessary.
  *Corrected in phase 4:* with SST this is wrong. Without layers the floor boundary layer clogs the channel. A fixed
  floor therefore gets layers now ([PHASE4.md](PHASE4.md)).

## Open

- ~~Floor layers for "fixed floor"~~ (phase 4). Layers on frictionless walls are not needed.
- Phase 2 puts the floor exactly at the underside of the body. This creates an acute angle; with a small gap (e.g. 1 %
  L) the layers could run through there.
- Mesh size for large aero models: show cell count and computing time before the start (phase 4).
- Still not measured: Cauchy stop on c_D and multigrid (see [PHASE1_2.md](PHASE1_2.md#1-computing-time-su2)).
  This matters for phase 4 because the medium sphere mesh needs 102 s.
