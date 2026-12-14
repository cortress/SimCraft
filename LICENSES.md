# Licenses and credits

SimCraft itself is free software under the **GNU General Public License v3.0 or later**
([LICENSE](LICENSE)). Copyright © 2026 cortress and the SimCraft contributors.

SimCraft stands on the shoulders of many open-source projects. This file lists every third-party
component that is used by the source code or shipped inside the portable Windows build
(`SimCraft-x.y.z-win64.zip`), with its license and what SimCraft uses it for. Version numbers are those of
`requirements.txt` / `build/setup.ps1` at the time of the release.

> **Note for redistributors:** the Windows build bundles **gmsh (GPL-2.0-or-later)**. The build as a whole
> is therefore distributed under the GPL (v3, which gmsh's "or later" permits). The complete source of
> SimCraft is this repository; the unmodified sources of all bundled components are available at the links
> below (exact versions as listed). Qt/PySide6 (LGPL-3.0) are linked dynamically: their DLLs/PYDs lie as
> separate files in `SimCraft\_internal` and can be replaced by the user.

## Bundled in the Windows build

| Component | Version | License | Used for | Source |
|---|---|---|---|---|
| Python | 3.12.8 | PSF-2.0 | runtime | https://www.python.org |
| PySide6 / Shiboken6 (Qt for Python) | 6.12.1 | LGPL-3.0 (option chosen) | user interface | https://code.qt.io/cgit/pyside/pyside-setup.git |
| Qt (inside PySide6) | 6.12 | LGPL-3.0 | user interface | https://download.qt.io/official_releases/qt/ |
| VTK | 9.7.2 | BSD-3-Clause | 3D view, offscreen rendering for the PDF report | https://vtk.org |
| PyVista | 0.49.3 | MIT | 3D view (VTK wrapper) | https://github.com/pyvista/pyvista |
| pyvistaqt | 0.14.1 | MIT | VTK widget in Qt | https://github.com/pyvista/pyvistaqt |
| QtPy | 2.4.3 | MIT | Qt binding layer used by pyvistaqt | https://github.com/spyder-ide/qtpy |
| scooby, pooch, platformdirs | 0.12 / 1.9 / 4.14 | MIT / BSD-3 / MIT | PyVista dependencies | PyPI |
| gmsh | 4.15.2 | GPL-2.0-or-later (with linking exception) | CAD import (OpenCASCADE kernel), meshing | https://gmsh.info · https://gitlab.onelab.info/gmsh/gmsh |
| Open CASCADE Technology (inside gmsh) | 7.x | LGPL-2.1 with OCCT exception | STEP/IGES/BREP geometry | https://dev.opencascade.org |
| NumPy | 2.5.5 | BSD-3-Clause (bundled OpenBLAS: BSD-3; GCC runtime: GPL-3 with runtime exception) | arrays, linear algebra | https://numpy.org |
| SciPy | 1.18.1 | BSD-3-Clause (bundled OpenBLAS: BSD-3) | sparse matrices, eigenvalue solver, KD-trees | https://scipy.org |
| Numba | 0.68.1 | BSD-2-Clause | JIT-compiled element kernels | https://numba.pydata.org |
| llvmlite | 0.50.0 | BSD-2-Clause; LLVM: Apache-2.0 WITH LLVM-exception | Numba backend | https://github.com/numba/llvmlite |
| pypardiso | 0.4.7 | BSD-3-Clause | Python interface to PARDISO | https://github.com/haasad/PyPardisoProject |
| Intel oneAPI MKL (PARDISO) | 2026.2 | Intel Simplified Software License (redistributable) | sparse direct solver | https://www.intel.com/content/www/us/en/developer/tools/oneapi/onemkl.html |
| Intel OpenMP runtime, oneTBB, tcm, UMF | 2026.2 / 2023.2 / 1.6 / 1.2 | Intel EULA for Developer Tools (redistributable runtime) / Intel Simplified Software License / Apache-2.0 WITH LLVM-exception | threading for MKL | https://www.intel.com/content/www/us/en/developer/tools/oneapi/ |
| hwloc | 2.x | BSD-3-Clause | CPU topology (Intel runtime) | https://www.open-mpi.org/projects/hwloc/ |
| meshio | 5.3.5 | MIT | mesh export (VTU) | https://github.com/nschloe/meshio |
| matplotlib | 3.11.2 | Matplotlib License (PSF-based) | colour maps | https://matplotlib.org |
| contourpy, kiwisolver, cycler, fonttools, pyparsing, python-dateutil | see requirements | BSD-3 / BSD-3 / BSD-3 / MIT / MIT / Apache-2.0 or BSD-3 | matplotlib dependencies | PyPI |
| Pillow | 13.0.0 | MIT-CMU (HPND) | image handling | https://python-pillow.org |
| certifi | 2026.11 | MPL-2.0 | CA certificates for the update check | https://github.com/certifi/python-certifi |
| charset-normalizer, attrs, setuptools (pkg_resources) | – | MIT | dependencies | PyPI |
| tzdata | 2026.6 | Apache-2.0 | time-zone data (dependency) | https://github.com/python/tzdata |
| OpenSSL | 3.x | Apache-2.0 | HTTPS (update check) | https://www.openssl.org |
| libffi | 3.4 | MIT | Python ctypes | https://sourceware.org/libffi/ |
| Microsoft Visual C++ runtime (VCRUNTIME140) | 14.x | Microsoft redistributable license | runtime of Python/extensions | https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist |
| SU2 (`su2\SU2_CFD.exe`) | 8.6.0 | LGPL-2.1 (license copied to `su2\LICENSE.md`) | flow solver (CFD), run as separate program | https://su2code.github.io · https://github.com/su2code/SU2 |

## Build tools (not part of the program)

| Component | License | Note |
|---|---|---|
| PyInstaller 6.22 | GPL-2.0-or-later with bootloader exception | packs the EXE; the exception allows any license for the packed program |
| pyinstaller-hooks-contrib, altgraph, pefile, pywin32-ctypes | Apache-2.0 / GPL-2 (hooks), MIT, MIT, BSD-3 | PyInstaller dependencies |
| PortableGit (optional, `_tools\git`) | GPL-2.0 | only for development |

## Own work

Icons (`src/simcraft/gui/icons.py`), the user interface design, sample models in `samples/` and all code in
`src/` are part of SimCraft and covered by the GPL-3.0-or-later.

## Material data

Material values in `src/simcraft/materials.py` are typical guide values compiled from public data sheets and
standards (e.g. EN 10025, EN 573/485, manufacturer data sheets for 3D-printing filaments). They are not a
substitute for certified data.

---

Something missing or wrong? Please open an issue — correct attribution matters to us.
