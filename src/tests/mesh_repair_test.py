"""Repair of faulty faces and flat elements (castings). Usage: python tests\\mesh_repair_test.py"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import gmsh                                               # noqa: E402
from simcraft import geometry as g, mesh_repair as r      # noqa: E402
from simcraft.model import BC, STATIC, Study              # noqa: E402
from simcraft.solver import FEModel, solve                # noqa: E402

ok_all = True


def check(name, ok, info=""):
    global ok_all
    ok_all &= bool(ok)
    print(f"  [{'OK ' if ok else 'XX '}] {name} {info}")


def volume(m):
    X = m.nodes[m.tets[:, :4]]
    return np.linalg.det(X[:, 1:] - X[:, :1]).sum() / 6


# 1) fill a polygon and a ring
sq = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [2, 1, 0], [0, 1, 0]], float)
area, tris = r.fill_polygon(sq)
check("Vieleck füllen", abs(area - 2) < 1e-12 and len(tris) == 3)
w = np.linspace(0, 2 * np.pi, 24, endpoint=False)
xyz = {i: np.array([np.cos(a), np.sin(a), 0.0]) for i, a in enumerate(w)}
xyz |= {100 + i: np.array([np.cos(a), np.sin(a), 0.5]) for i, a in enumerate(w)}
area, tris = r.fill_loops([list(range(24)), list(range(100, 124))], xyz)
check("Zylindermantel füllen", abs(area / (np.pi) - 1) < 0.02 and len(tris) == 48, f"({area:.4f})")

# 2) treat two faces of a box as "not meshable", mesh one wrongly (twice)
g.make_box(40, 20, 10)
orig, fails = gmsh.model.mesh.generate, {2, 5}


def flaky(dim=3):
    if dim == 2 and fails:
        f = min(fails)
        fails.discard(f)
        orig(2)
        gmsh.model.mesh.clear([(2, f)])
        gmsh.logger.write(f"Meshing surface {f} (Plane, Test)", "info")
        raise Exception("Impossible to mesh periodic surface")
    return orig(dim)


gmsh.model.mesh.generate = flaky
log = []
try:
    m = g.generate_mesh(5.0, progress=log.append)
finally:
    gmsh.model.mesh.generate = orig
check("Quader mit 2 geschlossenen Flächen: Volumen", abs(volume(m) / 8000 - 1) < 1e-3, f"({volume(m):.3f})")
check("alle 6 Flächen vorhanden", len(m.face_tris) == 6)
check("Meldung im Protokoll", any("2 fehlerhafte Flächen" in s for s in log), log)
check("MeshOnlyEmpty zurückgesetzt", gmsh.option.getNumber("Mesh.MeshOnlyEmpty") == 0)

# 3) unchanged: a healthy model needs no repair
log = []
g.make_box(100, 10, 20)
m = g.generate_mesh(4.0, progress=log.append)
check("gesundes Modell ohne Reparatur", not any("Netz:" in s for s in log), log)

# 4) flatten an element: put the inner node into the opposite face -> raise -> cantilever computes correctly
ref = m.nodes.copy()
surf = np.zeros(m.n_nodes, bool)
surf[np.concatenate([t.ravel() for t in m.face_tris.values()])] = True
inner = ~surf[m.tets[:, :4]] & (np.abs(m.nodes[m.tets[:, :4], 0] - 50) < 20)   # away from the loaded/fixed ends
e, k = np.argwhere(inner)[0]
v = m.tets[e, k]
a, b, c = m.nodes[m.tets[e, r._FACE_OF[k]]]
n = np.cross(b - a, c - a)
n /= np.linalg.norm(n)
d = -np.dot(m.nodes[v] - a, n) * n
m.nodes[v] += d
for mi, i, j in r.TET10_EDGES:
    mids = np.unique(m.tets[(m.tets[:, i] == v) | (m.tets[:, j] == v), mi])
    m.nodes[mids] += d / 2
n_flat, left = r.lift_slivers(m.nodes, m.tets)
r.straighten(m.nodes, m.tets)
check("flaches Element aufgerichtet", n_flat >= 1 and left == 0, f"({n_flat})")
check("keine umgestülpten Elemente", r._jacobians(m.nodes[m.tets]).min() > 0)
fix = [f for f, t in m.face_tris.items() if np.allclose(m.nodes[t.ravel(), 0], 0)]
end = [f for f, t in m.face_tris.items() if np.allclose(m.nodes[t.ravel(), 0], 100)]
st = Study(STATIC)
st.bcs = [BC("fixed", faces=fix), BC("force", faces=end, fz=-100.0)]
u = solve(FEModel(m, log=lambda s: None), st).fields["Verschiebung Z"][np.isclose(m.nodes[:, 0], 100)].mean()
E, G, I = 210000.0, 210000.0 / 2.6, 10 * 20 ** 3 / 12
want = 100 * 100 ** 3 / (3 * E * I) + 100 * 100 / (5 / 6 * G * 200)
check("Durchbiegung nach Reparatur (≤ 2 %)", abs(-u / want - 1) < 0.02, f"({100 * abs(-u / want - 1):.2f} %)")

# 5) intersection: push a corner of a box through the opposite side -> detect, close, shell stays watertight
g.make_box(40, 20, 10)
g.generate_mesh(5.0)
gmsh.model.mesh.clear()
gmsh.option.setNumber("Mesh.ElementOrder", 1)
gmsh.model.mesh.generate(2)
A, own = r._surface_triangles()
tags, X, _ = gmsh.model.mesh.getNodes()
X = np.array(X).reshape(-1, 3)
T = g._lookup(tags)[A[:, 1:]]
check("gesunde Hülle ohne Befund", len(r.intersecting(X, T)) == 0)
top = np.where(np.isclose(X[:, 2], 10) & (np.abs(X[:, 0] - 20) < 8) & (np.abs(X[:, 1] - 10) < 5))[0]
X[top[0], 2] = -2.0
check("Durchdringung erkannt", len(r.intersecting(X, T)) > 0)
T2, own2, n, left = r.untangle(X, T, own)
cnt = r._edges(T2)[1]
check("Durchdringung beseitigt, Hülle dicht", n > 0 and left == 0 and (cnt % 2 == 0).all(), f"({n} ersetzt)")

# 6) shell model: same numbers, curved face round again, volume matches
g._init()
gmsh.model.occ.addCylinder(0, 0, 0, 0, 0, 30, 10)
gmsh.model.occ.synchronize()
orig_untangle = r.untangle
r.untangle = lambda X, T, own, key: (T, own, 1, 0)           # fake a repair
try:
    m = g.generate_mesh(4.0)
finally:
    r.untangle = orig_untangle
X = m.nodes[m.tets]
wq = np.zeros(10)
wq[:4], wq[4:] = -1 / 20, 1 / 5                              # nodal integration Tet10 (exact up to degree 2)
vol = (r._jacobians(X) * wq[:, None]).sum() / 6
check("Zylinder über Hüllenmodell: Volumen", abs(vol / (np.pi * 3000) - 1) < 2e-3, f"({100 * (vol / (np.pi * 3000) - 1):.3f} %)")
check("Flächennummern und CAD-Modell erhalten", sorted(m.face_tris) == [1, 2, 3] and r.HULL not in gmsh.model.list())

print("ALLE TESTS BESTANDEN" if ok_all else "FEHLER")
sys.exit(0 if ok_all else 1)
