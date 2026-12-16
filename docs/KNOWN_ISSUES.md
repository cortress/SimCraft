# Known issues and limitations

Bugs and limitations that are known but not fixed yet. Each item has an ID so issues and commits can refer to it
(e.g. "fixes KI-07"). When you fix one, move it to the "Fixed" section with the version.
Planned features are in [TODO.md](../TODO.md); the German decision log is in [ENTWICKLUNG.md](ENTWICKLUNG.md).

Severity: **bug** = wrong behaviour · **accuracy** = result may be off · **limit** = not supported (by design for now)

## FEM

| ID | Type | Description |
|---|---|---|
| KI-01 | bug | A user STL (Bambu Studio part) cannot be meshed at element size 2.5 mm (gmsh "unable to find"); 2.0 mm works. Root cause in gmsh's surface reconstruction not investigated. |
| KI-02 | limit | Linear material only: no plasticity, no contact or friction between parts (touching bodies are bonded), no buckling check. |
| KI-03 | limit | Large deformation: material stays elastic (St. Venant–Kirchhoff), no follower loads (pressure does not rotate), no arc-length method (computation stops at snap-through), 5–20× slower than linear. |
| KI-04 | limit | Supports act in global X/Y/Z only (no inclined sliding supports). |
| KI-05 | accuracy | Assessment thresholds are rules of thumb for static load; fatigue is not checked. |
| KI-06 | accuracy | Stress peaks at fixture edges and point loads are singularities (mesh-dependent); the assessment warns, but the value itself is not meaningful. |

## 3D printing / G-code

| ID | Type | Description |
|---|---|---|
| KI-07 | accuracy | Infill stiffness per pattern uses literature guide values, not measurements. Layer height only affects top/bottom layer thickness, not strength. |
| KI-08 | accuracy | Material values at room temperature; no temperature-dependent Young's modulus (only a warning above service temperature). Conduction and expansion isotropic. |
| KI-09 | limit | G-code: path direction (anisotropy of walls/layers) is not used; over-extrusion > 100 % ignored; several parts on one plate are aligned via the bounding box of all paths (warning above 0.6 mm); scaling in the slicer is not detected. |
| KI-10 | accuracy | G-code import tested with Cura and Bambu Studio files; PrusaSlicer/OrcaSlicer only with synthetic G-code. |
| KI-11 | limit | Rotationally symmetric parts: all rotations fit equally well, only the build direction is determined. |
| KI-12 | perf | With G-code almost all shell elements need per-integration-point material → about 1.7× longer computation. |

## Flow (CFD)

| ID | Type | Description |
|---|---|---|
| KI-13 | bug | With **SU2**, sprinklers/nozzles discharging into open air do not converge reliably (residual stalls, mass balance open). Workaround since 0.10.0: install the OpenFOAM add-on (Settings › Add-ons); the solver "automatic" then uses OpenFOAM for these cases. See [cfd/DUESEN.md](cfd/DUESEN.md), [cfd/OPENFOAM.md](cfd/OPENFOAM.md). |
| KI-14 | bug | Boundary layers are dropped in the narrowest gaps at small fillets (layer surfaces intersect; gmsh reports the location only on stdout). |
| KI-15 | accuracy | Flow rate from nodal values on coarse boundary meshes is ~1 % off (mass balance check uses 2 %). |
| KI-16 | accuracy | Turbulent cases validated only against Blasius (pipe, 8 %) and mass balance; reference cases with exact solutions (flat plate, NACA 0012) are missing. Behind bluff bodies the steady solution oscillates; forces are averaged. |
| KI-17 | bug | SU2's `Avg_Massflow` in pipes is implausible – cause unknown (SimCraft integrates the flow rate itself). |
| KI-18 | accuracy | Bodies resting exactly on the ground give acute angles where boundary layers end. |
| KI-19 | limit | Incompressible only (inaccurate above Mach 0.3); steady only; no heat transfer in fluids. |

## Application

| ID | Type | Description |
|---|---|---|
| KI-20 | limit | File association for `.simcraft` works only from the EXE, not when started from source. |
| KI-21 | limit | Language and thread count changes need a restart. |
| KI-22 | limit | Auto-update needs a writable program folder (not `C:\Program Files`) and ~1.2 GB free space. Versions before 0.8.0 have no updater. |
| KI-23 | test | View cube tested by script and screenshot only, not with a real mouse. |
| KI-25 | limit | OpenFOAM add-on runs on **one CPU core** (MS-MPI would need an admin install) – large meshes take long (sprinkler 917 k cells: ~3.7 s per iteration). |
| KI-26 | accuracy | OpenFOAM needs the medium mesh for ≤ 2 % (pipe: coarse 3.8 %, medium 1.85 %); SU2 is more accurate on SimCraft meshes. Where squeezed wall layers break the polyhedral (dual) mesh, OpenFOAM falls back to the tetrahedral mesh (wall friction up to ~18 % high). Test nozzle: discharge coefficient 0.82 (coarse) / 0.87 (medium) where ~0.9 is expected – use at least the medium mesh and treat K-factors as estimates. |
| KI-27 | perf | Large assemblies: STEP import and merging of touching bodies (`occ.fragment`) run single-threaded in the main process without progress or cancel (37 bodies ~140 s; one 73-body assembly took over 15 min). See [issues/ISSUE-1.md](issues/ISSUE-1.md). |
| KI-28 | bug | The flow domain (`cfd/domain.py`) still meshes in the main process, so a gmsh crash there would close SimCraft (preview and FEM meshing run in a helper process since 0.10.1). |
| KI-29 | bug | Castings: a few tiny faces (<1e-4 of the surface) can vanish when self-intersections are repaired (such faces have no mesh; a load placed only on them is rejected). Faces whose mesh still deviates from the CAD area are named in the log. |
| KI-24 | i18n | English translation covers the texts found by `build/i18n_check.py` and the GUI tests; rarely shown messages may still appear in German. Please report them. |

## Fixed

| ID | Fixed in | Description |
|---|---|---|
| [#1](https://github.com/cortress/SimCraft/issues/1) | 0.10.1 | Opening larger STEP assemblies crashed SimCraft (gmsh access violation while building the 3D preview). gmsh now runs in a helper process, 2D meshing is single-threaded, faces that still fail are skipped and reported. |
