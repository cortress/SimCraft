# TODO / roadmap

Planned work, roughly in priority order. Want to take something? Comment on (or open) the matching GitHub issue
first so work is not duplicated. Known bugs and limitations: [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md).
CFD details: [docs/ROADMAP-CFD.md](docs/ROADMAP-CFD.md) (German).

## Next

- [ ] **CFD phase 6 – assessment:** mesh study (3 levels, Richardson extrapolation), validity checks (Re, y⁺,
      convergence), separation detection, forces per part face (`cfd/fields.py`, `cfd/run.py`).
- [ ] **Turbulent reference cases** with exact/benchmark solutions: flat plate, NACA 0012 (NASA TMR) →
      `tests/cfd_validate.py` (≤ 2 %).
- [ ] **Nozzles/sprinklers** (KI-13): OpenFOAM add-on works; validate it against a nozzle with measured C_d and
      tune the SU2 path (small ambient region only around the outlet).
- [ ] **OpenFOAM add-on:** multi-core runs without MS-MPI install (KI-25); better polyhedral mesh where wall layers
      are squeezed (KI-26); host the matching OpenFOAM source archive next to the add-on release.
- [ ] Investigate STL meshing failure at 2.5 mm (KI-01).

## FEM features

- [ ] Fatigue assessment (S-N curves, mean stress correction) for alternating loads.
- [ ] Linear buckling (eigenvalue buckling) – needs geometric stiffness matrix.
- [ ] Contact between parts (frictionless first) instead of bonding.
- [ ] Plasticity (bilinear isotropic hardening) on top of the large-deformation solver.
- [ ] Inclined supports / local coordinate systems for boundary conditions.
- [ ] Follower pressure and arc-length method for snap-through (KI-03).
- [ ] Transient thermal analysis.

## 3D printing

- [ ] Use G-code path directions for orthotropic wall/layer stiffness (KI-09).
- [ ] Measured infill properties per pattern (test specimens) instead of literature values (KI-07).
- [ ] Temperature-dependent material properties (KI-08).
- [ ] Detect slicer scaling; multiple parts per plate.

## Application

- [ ] More languages (copy `src/simcraft/locale/en.json`).
- [ ] Translate remaining rare messages (KI-24) – report what you find.
- [ ] Unit system choice (mm/N/MPa vs. inch/lbf/psi).
- [ ] Linux build (everything except MKL PARDISO packaging is cross-platform in principle).
- [ ] Signed releases (code signing for the EXE).

## Contributor experience

- [ ] English version of `docs/ENTWICKLUNG.md`.
- [ ] Faster CI (cache the pip packages; GUI tests on CI with software OpenGL).
