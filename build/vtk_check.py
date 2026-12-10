"""Prüft die VTK-Modulliste der portablen Version: führt ein Testskript aus dem Quellcode aus und sperrt dabei jedes
vtkmodules-Modul, das nicht in build/vtk_modules.txt steht (wie in der EXE). Fehlt eines, bricht der Test mit
ModuleNotFoundError ab.

Aufruf (aus src):  ..\\_tools\\python\\python.exe ..\\build\\vtk_check.py tests\\gui_smoke.py ..\\samples\\platte_bohrungen.stl
"""
import importlib.abc
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ALLOWED = {ln.strip() for ln in open(os.path.join(HERE, "vtk_modules.txt"), encoding="utf-8")
           if ln.strip() and not ln.startswith("#")}
blocked = set()


class _Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name == "vtk" or name == "vtkmodules.all":
            blocked.add(name)
            raise ModuleNotFoundError(f"{name} ist in der portablen Version gesperrt", name=name)
        if name.startswith("vtkmodules.vtk"):
            mod = name.split(".")[1]
            if mod not in ALLOWED:
                blocked.add(mod)
                print(f"!!! VTK-Modul fehlt in build/vtk_modules.txt: {mod}", flush=True)
                raise ModuleNotFoundError(f"No module named '{name}' (gesperrt)", name=name)
        return None


sys.meta_path.insert(0, _Block())
script = sys.argv[1]
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(script)), ".."))
try:
    runpy.run_path(script, run_name="__main__")
finally:
    if blocked:
        print("GESPERRT ANGEFRAGT:", " ".join(sorted(blocked)), flush=True)
