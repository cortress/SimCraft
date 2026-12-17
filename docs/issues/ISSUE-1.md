# Issue 1 – crash when opening larger STEP assemblies

https://github.com/cortress/SimCraft/issues/1

## Goal

A large assembly (≈ 10 MB STEP, ≈ 40–170 bodies, ≈ 2,000–8,000 faces) no longer crashes SimCraft:

1. **Opening:** the 3D preview appears. Faces that gmsh cannot triangulate are missing in the preview and are reported
   in the log (count and face numbers). SimCraft stays usable.
2. **Meshing:** if gmsh crashes while building the analysis mesh, SimCraft stays open and reports clearly what
   happened and what the user can do.
3. **Faster:** the preview of such an assembly is clearly coarser than today (≈ 470,000 triangles) and takes only a
   fraction of the time.
4. **Small models unchanged:** `validate.py`, `gui_smoke.py` and the EXE self-test pass as before.

Measurable: the assemblies used to reproduce the bug (local, confidential, not in the repo) open without a crash. A
new test forces a gmsh crash and checks that SimCraft keeps running.

## Cause (state of the investigation)

- The crash happens in `gmsh.model.mesh.generate(2)` (access violation in `gmsh-4.15.dll`). gmsh runs in the same
  process as the GUI, so it takes SimCraft down with it.
- It depends on individual faces (with every 2D algorithm 30–45 faces stay empty) and occurs more often with 16
  threads.
- Catching it in the same process is not enough: after a caught access violation gmsh is damaged.

## Plan

| # | Step | Result |
|---|---|---|
| 1 | Reproduce the crash with local assemblies | reproduction, list of the critical faces and their types |
| 2 | `gmsh_worker.py`: gmsh tasks in a separate process (source: `python -m`, EXE: `SimCraft.exe --gmsh-worker`), exchange via files, crash → Python exception with a clear message | basis for 3–5 |
| 3 | Preview in the helper process: first everything at once (fast, all cores); if that crashes, face by face in several helper processes, a crashing face is skipped and the process restarted | goal 1 |
| 4 | Coarser preview (adapt size and curvature resolution to model size and face count) | goal 3 |
| 5 | Analysis mesh (`generate_mesh`) in the helper process too; on a crash a message naming the affected faces and the remedy (compute the part alone, simplify faces in CAD) | goal 2 |
| 6 | Tests: forced crash in the helper process (test switch), preview and mesh via the helper process, EXE self-test | goal 4 |
| 7 | Docs: CHANGELOG, KNOWN_ISSUES, DEVELOPMENT, this document with results | |

Not part of this issue: repairing the critical faces themselves (gmsh bug). If the investigation shows a simple way
out (e.g. `Geometry.OCCFixDegenerated`, `OCCSewFaces`, another algorithm per face), it is taken along.

## Results

As of 2026-12-15 (local assemblies, confidential, not in the repo):

| Model | before (in the main process) | now |
|---|---|---|
| 37 bodies, 2746 BSpline faces | error "Identical points" or crash | preview 40,200 triangles, 27 s, all faces; surface mesh of the analysis mesh 10 s, volume mesh fails cleanly ("HXT 3D mesh failed", message instead of crash) |
| 342 bodies, 12,792 faces | error "Identical points"; overall preview with 1 thread hangs > 15 min | first single faces: 4.85 million triangles / 12 min; with groups and a coarser preview: 893,000 triangles, 5 min, 152 faces skipped (2 crashed/hanging), no crash |
| 73 bodies | merging > 15 min (KI-27) | unchanged |

Findings: gmsh's parallel 2D meshing is the main cause (1 thread error-free); the BREP detour renumbers faces (mapping
via content + centroid); individual faces hang without crashing (time limit 60 s).

Implemented in 0.10.1 (the EXE self-test checks the helper process). Open: volume mesh of large assemblies (Delaunay
fallback?), import/merging in the main process (KI-27), flow domain (KI-28).
