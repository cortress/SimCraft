# Nozzles, sprinklers and recommendations (2026-12-10)

Goal: compute nozzles and sprinklers whose jet discharges into open space, and propose concrete settings from
geometry, study and result. Example: a stable sprinkler (3 bodies: nozzle insert, angle body with a 60° fan slot,
union nut with thread), water 2 l/min.

## Discharge into open space

The sprinkler's fan slot ends on curved faces. No planar cap can be placed there as an outlet.

- Switch "Discharge into open space (nozzle, sprinkler)" in the Flow card (only for fluid region "cavity in the part").
- Only the inlet gets a cap. SimCraft places an ambient region around the part (box, margin 0.25 × diagonal). Fluid
  domain = box − parts − plug.
- The plug is a cylinder with 3 times the inlet radius, lying upstream of the cap. It cuts away the supply (hose,
  thread) so that the ambient does not flow into the part from behind.
- Enclosed pockets between the parts are discarded, with a warning (sprinkler: 2 pockets, 766 mm³, the annular space
  of the nut).
- The outer faces of the box form the boundary `outlet_free`.
- **Boundary in SU2: far field (`MARKER_FAR`) with an almost quiescent ambient** (1 % of the inlet velocity,
  `run.FREE_AMBIENT`, 0 Pa). Does not diverge, but does not converge for the sprinkler (see below).
  - A pressure outlet diverged: the jet entrains over the whole boundary, and the backflow built up within ~150
    iterations (10⁸ m/s at the box corners).
  - A smaller CFL (max. 50) did not help.
- Key figures for a jet into open space (value table, assessment):
  - K-factor = Q [l/min] / √(p_inlet [bar])
  - jet velocity v = √(2 Δp_tot / ρ)
  - effective cross-section A_eff = Q / v

## Constrictions and mesh

A uniformly fine mesh cost 16.5 million cells. Therefore refinement is now per face according to the gap.

- **Gap analysis** (`mesh.face_gaps`):
  - Rays from the triangles of a coarse surface mesh into the fluid.
  - The opposite face hit is found via VTK `vtkStaticCellLocator` (16 s instead of 483 s with numpy).
  - The 20 % quantile of the distance per face.
  - Hits on openings do not count (otherwise a "gap" of 0.13 mm at the inlet fillet).
- **Flowed-through or quiet face:** thread and knurl of the nut are narrow gaps but hardly flowed through.
  - A coarse Darcy computation (Hele-Shaw, ∇·(d² ∇φ) = 0, d = wall distance, φ = 1 at the inlet, 0 at the outlet)
    gives a velocity per face relative to the inlet.
  - Faces below 0.1 are "quiet": no gap refinement, no wall layers.
  - For the sprinkler 506 of 580 faces are quiet; the slot faces are at 230–420 × inlet.
  - Simple potential flow (without d²) was not enough: it sent the flow through the fit gaps.
- **Fit gap:** a gap between two CAD bodies (sprinkler: 0.09 mm between insert and angle body) is reported and gets no
  layers. Flow through it is negligible.
- **Size classes:** h_k = h_wall / 2^k (k = 0…4) from gap / 8 cells, one Distance/Threshold field per class.
  - Curvature refinement is off for internal flow with gaps.
  - Sprinkler coarse: 786 k cells without layers.

## Wall layers

- Reference velocity for the first cell height = highest opening velocity (Q/A), no longer only that of the inlet.
  It can be set with `FlowSettings.v_wall` (recommendation by y⁺).
- The layer stack scales per node with the size class.
- At walls without layers the layers fade to zero.
- Invalid cells in an intermediate layer are thinned locally (up to 12 attempts) instead of aborting.
- In the narrowest gaps the layer surfaces intersect at small fillets (sprinkler: slot ends, r = 0.2 mm). Fallback
  levels:
  1. Layers everywhere.
  2. No layers on the faces of classes ≥ 2, with a warning.
  3. No layers at all.
- Sprinkler coarse: level 2, 917 k cells, 14 layers.
- **gmsh trap:** the Python API runs with `General.AbortOnError=2`. If HXT fails with an exception, gmsh meshes
  nothing more in the same process afterwards (not even a cube). Therefore `AbortOnError=1` applies around
  `generate(3)`.

## Recommendations (`cfd/advice.py`)

Rules from study, domain, mesh and result. Shown in the Flow card, sorted warning → tip → info → ok. "Apply
recommendations (n)" sets all proposals with a value at once. In addition there are expandable "General notes".

| Rule | Proposal |
|---|---|
| no inlet | warning |
| no outlet | discharge into open space |
| discharge into open space with fluid region = fluid body | cavity in the part |
| laminar at Re > 2300 (inlet or narrowest opening) | automatic or SST |
| constriction towards the outlet (A_in/A_out) | note ζ at the narrowest opening, from 10:1 jet into open space |
| turbulent without wall layers | layers on |
| iterations | laminar 800, SST 2000, jet into open space 3000 |
| narrowest flowed-through gap | cells across the gap, below 5 → next mesh level |
| assembly, fit gap | info |
| Mach > 0.3 for gas | warning |
| after solving: not converged | iterations × 1.5 |
| y⁺ > 5 | layers for v_max (`v_wall`) |
| mass balance > 2 % | finer mesh |
| otherwise | "plausible" |

## Loss coefficient at the narrowest opening

- ζ used to refer only to the inlet velocity.
- For nozzles there is additionally ζ_narrow = Δp_tot / (½ ρ v_narrow²) when the fastest opening is faster than
  1.05 × inlet. The ambient boundary does not count.

## Tests

- `cfd_advice_test.py` (new, without solving): all rules, apply, ζ_narrow, K-factor, jet.
- `cfd_run_test.py duese` (domain and mesh Ø20 → Ø8) and `duese_frei` (jet into open space, SST): mass balance,
  A_eff / A_mouth, K-factor.

## Example sprinkler (status: does not compute reliably)

Coarse mesh, 917 k cells, 14 layers (without layers in the 51 narrowest slot faces). Water 2 l/min, SST.

| Variant | Iterations | v_max | Flow rate in the insert (target 2 l/min) | Residual |
|---|---|---|---|---|
| pressure outlet at the ambient boundary | ~150 | 10⁸ m/s | – | diverges |
| pressure outlet, CFL max. 50 | ~300 | – | – | diverges |
| far field, two-stage (Venkatakrishnan) | 3000 (31 min) | 14.7 m/s | 3.2–3.5 l/min | stalls from ~900 at 10⁻⁵·³⁵ |
| far field, Barth-Jespersen only | 1500 | 2.0 m/s | 2.44–2.54 l/min | stalls from ~250 |
| far field, 1st order | 1500 | 0.9 m/s | 1.52–1.84 l/min | stalls from ~250 |
| far field, Barth-Jespersen + ILU, 40 linear it. | 800 | 2.0 m/s | 2.44–2.54 l/min | stalls from ~200 |

Flow rate measured on sections 1 and 6 mm behind the inlet (VTK section, integration of the normal velocity). At the
inlet itself the nodal values say little: SU2 sets the velocity there only weakly via the flux.

Conclusion: it is not the scheme or the linear solver. The large ambient region (114 mm around a 0.5 mm slot, cell
sizes 0.09 → 6.8 mm, entrainment over the whole boundary) is the problem. SimCraft itself marks the result as
"unusable" (mass balance 66 %); the recommendations propose more iterations, a finer mesh and wall layers for
14.7 m/s.

Next approaches:
1. Bernoulli estimate Δp = ½ρ (Q / (C_d · A_slot))² as a quick K-factor and check value.
2. A small ambient region only a few millimetres around the outlet.

*Since 0.10.0 the OpenFOAM add-on handles these cases – see [OPENFOAM.md](OPENFOAM.md).*
