# PyInstaller-Spezifikation: portabler Ordner dist\SimCraft\SimCraft.exe
import glob
import os

PY = os.path.abspath(os.path.join(SPECPATH, "..", "_tools", "python"))
SRC = os.path.abspath(os.path.join(SPECPATH, "..", "src"))
LIBBIN = os.path.join(PY, "Library", "bin")

# MKL nur mit AVX2-Kernen (simcraft_app.py setzt MKL_ENABLE_INSTRUCTIONS=AVX2): die AVX-512/AVX10-Kerne kosten
# ~170 MB und bringen in PARDISO wenig, mc3 (SSE4, CPUs vor 2013) weitere 60 MB. mkl_def braucht MKL immer
# (getestet: ohne mkl_def stürzt PARDISO ab). Voraussetzung daher: CPU mit AVX2 (alle Windows-11-CPUs).
# VML (Vektor-Mathematik, 32 MB) nutzt PARDISO nicht (Selbsttest ohne VML bestanden).
mkl_keep = ["mkl_rt.3.dll", "mkl_core.3.dll", "mkl_intel_thread.3.dll", "mkl_def.3.dll", "mkl_avx2.3.dll",
            "libiomp5md.dll", "libhwloc-15.dll", "tbb12.dll", "tcm.dll", "umf.dll"]
binaries = [(os.path.join(LIBBIN, n), ".") for n in mkl_keep if os.path.isfile(os.path.join(LIBBIN, n))]
binaries += [(p, ".") for p in glob.glob(os.path.join(PY, "Lib", "gmsh-*.dll"))]

datas = [(os.path.join(SPECPATH, "simcraft.ico"), "."),
         (os.path.join(SRC, "simcraft", "locale"), os.path.join("simcraft", "locale"))]   # Übersetzungen   # Fenster-/Taskleisten-Icon zur Laufzeit
fonts = os.path.join(SPECPATH, "..", "fonts")
if glob.glob(os.path.join(fonts, "*.ttf")):
    datas.append((fonts, "fonts"))

excl = ["tkinter", "IPython", "jupyter", "notebook", "trame", "trame_client", "trame_server",
        "trame_vtk", "trame_vuetify", "pytest", "sphinx",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
        "PySide6.QtWebChannel", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.Qt3DCore",
        "PySide6.Qt3DRender", "PySide6.QtMultimedia", "PySide6.QtQuick", "PySide6.QtQml",
        "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtBluetooth", "PySide6.QtLocation",
        "PySide6.QtPositioning", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
        "PySide6.QtNetwork", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
        "PyQt5", "PyQt6",
        # „vtk“/„vtkmodules.all“ laden alle ~170 VTK-Module (240 MB); SimCraft importiert gezielt
        "vtk", "vtkmodules.all", "vtkmodules.web", "vtkmodules.test",
        # SciPy: zur Laufzeit nur sparse, linalg, spatial, special (gemessen mit gui_smoke/gui_flow_smoke)
        "scipy.stats", "scipy.optimize", "scipy.interpolate", "scipy.integrate", "scipy.signal",
        "scipy.ndimage", "scipy.io", "scipy.odr", "scipy.cluster", "scipy.datasets", "scipy.misc",
        "scipy.differentiate", "scipy.fft", "scipy.fftpack"]

# VTK-Module: Liste in vtk_modules.txt (pyvista lädt viele erst beim Benutzen nach; geprüft mit vtk_check.py)
with open(os.path.join(SPECPATH, "vtk_modules.txt"), encoding="utf-8") as fh:
    vtk_used = [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
excl += sorted({os.path.splitext(os.path.basename(p))[0].split(".")[0]
                for p in glob.glob(os.path.join(PY, "Lib", "site-packages", "vtkmodules", "vtk*.pyd"))}
               - set(vtk_used))
excl = [e if not e.startswith("vtk") or e in ("vtk",) or "." in e else "vtkmodules." + e for e in excl]

a = Analysis(
    [os.path.join(SRC, "simcraft_app.py")],
    pathex=[SRC],
    binaries=binaries,
    datas=datas,
    hiddenimports=["pyvistaqt", "qtpy", "vtkmodules.qt.QVTKRenderWindowInteractor",
                   "scipy.sparse.linalg", "pypardiso", "meshio",
                   "simcraft.gui.main_window", "simcraft.solver", "simcraft.elements", "simcraft.assembly",
                   "simcraft.updater"]
                  + ["vtkmodules." + m for m in vtk_used],
    excludes=excl,
    module_collection_mode={"simcraft": "py"},   # Quelltext mitliefern -> Numba-Cache funktioniert
    noarchive=False,
)


def _drop(dest: str) -> bool:
    """Dateien, die SimCraft nicht braucht (Qt Quick/QML/PDF/Netz, Software-OpenGL, Übersetzungen …)."""
    d = dest.replace("\\", "/").lower()
    n = d.rsplit("/", 1)[-1]
    if n in ("opengl32sw.dll", "qt6pdf.dll", "qt6network.dll", "qt6virtualkeyboard.dll") \
            or n.startswith(("qt6qml", "qt6quick")):
        return True
    if "/plugins/" in d:
        keep = ("platforms/qwindows.dll", "styles/", "imageformats/qico.dll", "imageformats/qsvg.dll",
                "imageformats/qjpeg.dll", "iconengines/")
        return not any(k in d for k in keep)
    if "/translations/" in d:
        return not (n.endswith("_de.qm") or n.endswith("_en.qm"))
    if d.startswith("pil/") and n.startswith(("_avif", "_webp", "_imagingtk")):   # Bildformate, die keiner nutzt
        return True
    if "matplotlib/mpl-data/" in d:            # nur Farbskalen werden gebraucht, keine Schriften/Beispieldaten
        return ("/fonts/" in d and n not in ("dejavusans.ttf", "dejavusans-bold.ttf")) or "/sample_data/" in d
    return False


a.binaries = [b for b in a.binaries if not _drop(b[0])]
a.datas = [b for b in a.datas if not _drop(b[0])]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="SimCraft", console=False,
          icon=os.path.join(SPECPATH, "simcraft.ico"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="SimCraft", upx=False)
