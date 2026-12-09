# PyInstaller-Spezifikation: portabler Ordner dist\SimCraft\SimCraft.exe
import glob
import os

PY = os.path.abspath(os.path.join(SPECPATH, "..", "_tools", "python"))
SRC = os.path.abspath(os.path.join(SPECPATH, "..", "src"))
LIBBIN = os.path.join(PY, "Library", "bin")

mkl_keep = ["mkl_rt.3.dll", "mkl_core.3.dll", "mkl_intel_thread.3.dll", "mkl_sequential.3.dll",
            "mkl_def.3.dll", "mkl_mc3.3.dll", "mkl_avx2.3.dll", "mkl_avx512.3.dll", "mkl_avx10.3.dll",
            "mkl_vml_def.3.dll", "mkl_vml_mc3.3.dll", "mkl_vml_avx2.3.dll", "mkl_vml_avx512.3.dll",
            "mkl_vml_avx10.3.dll", "mkl_vml_cmpt.3.dll", "libiomp5md.dll", "libhwloc-15.dll",
            "tbb12.dll", "tcm.dll", "umf.dll"]
binaries = [(os.path.join(LIBBIN, n), ".") for n in mkl_keep if os.path.isfile(os.path.join(LIBBIN, n))]
binaries += [(p, ".") for p in glob.glob(os.path.join(PY, "Lib", "gmsh-*.dll"))]

datas = [(os.path.join(SPECPATH, "simcraft.ico"), ".")]   # Fenster-/Taskleisten-Icon zur Laufzeit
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
        "PyQt5", "PyQt6"]

a = Analysis(
    [os.path.join(SRC, "simcraft_app.py")],
    pathex=[SRC],
    binaries=binaries,
    datas=datas,
    hiddenimports=["pyvistaqt", "qtpy", "vtkmodules.all", "vtkmodules.qt.QVTKRenderWindowInteractor",
                   "scipy.sparse.linalg", "pypardiso", "meshio",
                   "simcraft.gui.main_window", "simcraft.solver", "simcraft.elements", "simcraft.assembly"],
    excludes=excl,
    module_collection_mode={"simcraft": "py"},   # Quelltext mitliefern -> Numba-Cache funktioniert
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="SimCraft", console=False,
          icon=os.path.join(SPECPATH, "simcraft.ico"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="SimCraft", upx=False)
