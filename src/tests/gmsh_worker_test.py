"""Test gmsh helper process (issue 1): preview and analysis mesh outside the main process, forced crashes.

Usage (from src):  ..\\_tools\\python\\python.exe tests\\gmsh_worker_test.py
The crash is triggered with SIMCRAFT_GMSH_CRASH in the helper process (real access violation 0xC0000005)."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np  # noqa: E402

from simcraft import geometry as g, gmsh_worker as w  # noqa: E402

SAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "samples")
fails = []


def check(name, cond, info=""):
    print(f"[{'OK' if cond else 'FEHLER'}] {name}" + (f": {info}" if info else ""))
    if not cond:
        fails.append(name)


def crash(v):
    os.environ[w.CRASH_TEST_ENV] = v


import glob  # noqa: E402
import tempfile  # noqa: E402
TMP = glob.glob(os.path.join(tempfile.gettempdir(), "simcraft_gmsh_*"))
geo = g.load_cad(os.path.join(SAMPLES, "winkel_verschraubt.step"))
nf = len(geo.faces)

# 1. preview in the helper process: all faces, valid indices
crash("")
t = time.perf_counter()
pts, ft = w.preview(geo)
ok = sorted(ft) == sorted(geo.faces) and all(v.max() < len(pts) and v.shape[1] == 3 for v in ft.values())
check("Vorschau im Hilfsprozess", ok, f"{nf} Flächen, {sum(len(v) for v in ft.values())} Dreiecke, "
      f"{time.perf_counter() - t:.1f} s")
check("Vorschau ohne Hinweis", not geo.preview_missing and not geo.note)

# 2. crash at two faces: the other faces are there, the two are reported, the main process keeps running
crash("3,7")
logs = []
pts, ft = w.preview(geo, log=logs.append)
check("Absturz an Flächen 3 und 7 -> ausgelassen", geo.preview_missing == [3, 7] and len(ft) == nf - 2,
      f"fehlend {geo.preview_missing}")
check("Absturz gemeldet", any("Absturz" in s for s in logs) and "3, 7" in geo.note)
# same geometry of the individually triangulated faces: points lie in the bounding box
lo, hi = np.array(geo.bbox[:3]), np.array(geo.bbox[3:])
used = pts[np.concatenate([v.ravel() for v in ft.values()])]
check("Punkte im Modell", bool(np.all(used >= lo - 1e-6) and np.all(used <= hi + 1e-6)))

# 2b. a face hangs (without crashing): ended after FACE_STALL, group retried face by face, face skipped
crash("")
geo.note, geo.preview_missing = "", []
os.environ[w.HANG_TEST_ENV] = "5"
w.FACE_STALL = 3.0
t = time.perf_counter()
pts, ft = w.preview(geo)
os.environ[w.HANG_TEST_ENV] = ""
check("Fläche 5 hängt -> ausgelassen", geo.preview_missing == [5] and len(ft) == nf - 1,
      f"fehlend {geo.preview_missing}, {time.perf_counter() - t:.1f} s")

# 3. crash everywhere: understandable error instead of a crash
geo.note, geo.preview_missing = "", []
crash("all")
try:
    w.preview(geo)
    check("Absturz überall -> Meldung", False, "keine Ausnahme")
except ValueError as ex:
    check("Absturz überall -> Meldung", "SimCraft läuft weiter" in str(ex), str(ex)[:80])

# 4. analysis mesh in the helper process as in the main process
crash("")
m = w.mesh(geo, 5.0)
m0 = g.generate_mesh(5.0)
check("Netz im Hilfsprozess", m.faces == m0.faces and sorted(m.face_tris) == sorted(m0.face_tris)
      and m.volumes == m0.volumes and abs(m.n_nodes / m0.n_nodes - 1) < 0.1,
      f"{m.n_nodes} Knoten (im Hauptprozess {m0.n_nodes})")
check("Netz-Indizes gültig", int(m.tets.max()) < m.n_nodes and m.tets.shape[1] == 10
      and all(int(t.max()) < m.n_nodes for t in m.face_tris.values()))
check("Kontaktflächen erhalten", m.face_vols == m0.face_vols)

# 5. crash while meshing: message, model stays usable
crash("all")
try:
    w.mesh(geo, 5.0)
    check("Netz-Absturz -> Meldung", False, "keine Ausnahme")
except ValueError as ex:
    check("Netz-Absturz -> Meldung", "abgestürzt" in str(ex) and "0xC0000005" in str(ex), str(ex)[:60])
crash("")
m = w.mesh(geo, 5.0)
check("danach wieder vernetzbar", m.n_elements > 0)

# 6. STL via the helper process
geo = g.load_cad(os.path.join(SAMPLES, "platte_bohrungen.stl"))
m = w.mesh(geo, 4.0)
check("STL-Netz im Hilfsprozess", m.n_elements > 0 and sorted(m.face_tris) == sorted(geo.faces),
      f"{m.n_elements} Elemente")

# 7. mapping after the BREP detour: swapped numbers, rounding noise, duplicate signature
rng = np.random.default_rng(1)
par = {t: [float(rng.uniform(1, 100)), *rng.uniform(-500, 500, 3)] for t in range(1, 301)}
perm = rng.permutation(list(par)) + 1000
chi = {int(n): [v[0] * (1 + 1e-9), *(np.array(v[1:]) + 1e-7)] for n, v in zip(perm, par.values())}
par[999] = list(par[1])                       # two identical faces: not unique -> do not map
chi[5000] = list(chi[int(perm[0])])
mp = w._match(par, chi, 1000.0)
ok = all(mp.get(t) == int(n) for t, n in zip(range(2, 301), perm[1:])) and 1 not in mp and 999 not in mp
check("Zuordnung vertauschter Flächennummern", ok, f"{len(mp)} von {len(par)} zugeordnet")

# 8. preview size: small models as before, large assemblies coarser, single large parts fine
class G:
    diagonal = 600.0
    faces = list(range(2400))
    volumes = list(range(37))
s, c, mn, ext = w.preview_size(G)
G.volumes = [1]
fine = w.preview_size(G)
check("Vorschau großer Einzelteile fein", fine[0] == 10 and fine[1] >= 16 and fine[2] < 1)
check("Vorschau großer Baugruppen gröber", s > 600 / 60 * 2 and c < 12 and 0 < mn < s / 10 and not ext,
      f"Größe {s:.1f}, Krümmung {c}, Mindestgröße {mn:.2f}")

left = set(glob.glob(os.path.join(tempfile.gettempdir(), "simcraft_gmsh_*"))) - set(TMP)
check("Arbeitsordner aufgeräumt", not left, ", ".join(sorted(left))[:120])

print("GMSH-HILFSPROZESS: ALLE TESTS BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}")
sys.exit(1 if fails else 0)
