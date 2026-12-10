"""STL-Import: gleiche Bauteile als STEP und als STL rechnen und vergleichen.

Aufruf: python tests\\stl_test.py
"""
import math
import os
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import gmsh  # noqa: E402

from simcraft import geometry as g                        # noqa: E402
from simcraft.model import Study, BC, STATIC               # noqa: E402
from simcraft.solver import FEModel, solve                 # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TMP = tempfile.mkdtemp(prefix="simcraft_stl_")
ok_all = True


def check(name, ok, info=""):
    global ok_all
    ok_all &= bool(ok)
    print(f"  [{'OK ' if ok else 'XX '}] {name} {info}")


def near(name, got, ref, tol):
    err = abs(got - ref) / abs(ref)
    check(name, err <= tol, f"{got:.6g} (Soll {ref:.6g}, Abw. {100 * err:.2f} %)")


def to_stl(step_or_box, out, binary=True, curv=24, size=None):
    """Erzeugt eine STL wie ein CAD-Programm (Oberflächennetz der CAD-Geometrie)."""
    if isinstance(step_or_box, str):
        g.load_cad(step_or_box)
    else:
        g.make_box(*step_or_box)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curv)
    gmsh.option.setNumber("Mesh.MeshSizeMax", size or 1e22)
    gmsh.option.setNumber("Mesh.MeshSizeMin", 0)
    gmsh.option.setNumber("Mesh.ElementOrder", 1)
    gmsh.model.mesh.generate(2)
    gmsh.option.setNumber("Mesh.Binary", 1 if binary else 0)
    gmsh.write(out)
    gmsh.option.setNumber("Mesh.Binary", 0)


def faces_at(mesh, axis, value):
    return [f for f, tri in mesh.face_tris.items() if np.allclose(mesh.nodes[tri.ravel(), axis], value, atol=1e-6)]


def cantilever(mesh, L, fz=-100.0):
    fe = FEModel(mesh, log=lambda s: None)
    st = Study(STATIC)
    st.bcs = [BC("fixed", faces=faces_at(mesh, 0, 0.0)), BC("force", faces=faces_at(mesh, 0, L), fz=fz)]
    r = solve(fe, st)
    tip = r.fields["Verschiebung Z"][np.isclose(mesh.nodes[:, 0], L)].mean()
    return r, tip


# 1) Kragbalken als STL (binär): grobe CAD-Triangulierung mit langen Splitterdreiecken
print("1) Kragbalken 100 × 10 × 20 mm als STL (binär, 12 Dreiecke)")
L, B, H, E, NU = 100.0, 10.0, 20.0, 210000.0, 0.30
stl = os.path.join(TMP, "balken.stl")
to_stl((L, B, H), stl, curv=0)
t = time.perf_counter()
geo = g.load_cad(stl)
check("6 Flächen, 1 Körper", len(geo.faces) == 6 and len(geo.volumes) == 1, f"({len(geo.faces)} / {len(geo.volumes)})")
near("Volumen [mm³]", sum(geo.volume_size.values()), L * B * H, 1e-9)
near("Fläche Stirnseite [mm²]", min(geo.face_area.values()), B * H, 1e-9)
mesh = g.generate_mesh(3.0)
print(f"       Netz: {mesh.n_nodes} Knoten, {mesh.n_elements} Tet10 ({time.perf_counter() - t:.2f} s)")
r, tip = cantilever(mesh, L)
I, G = B * H ** 3 / 12, E / (2 * (1 + NU))
near("Durchbiegung Spitze [mm] (Timoshenko)", -tip, 100 * L ** 3 / (3 * E * I) + 100 * L / (5 / 6 * G * B * H), 0.02)
near("Reaktionskraft Z [N]", list(r.reactions.values())[0][2], 100.0, 1e-6)
check("Vorschau = Dreiecke der Datei", sum(len(t) for t in g.face_triangulation()[1].values()) == len(g._stl[1]))

# 2) Platte mit Bohrungen: STEP und STL (ASCII) mit gleicher Last vergleichen
print("2) Platte mit Bohrungen: STEP gegen STL (ASCII)")
step = os.path.join(ROOT, "samples", "platte_bohrungen.step")
res = {}
for kind in ("step", "stl"):
    path = step
    if kind == "stl":
        path = os.path.join(TMP, "platte.stl")
        to_stl(step, path, binary=False, curv=36)
    geo = g.load_cad(path)
    mesh = g.generate_mesh(4.0)
    x1 = geo.bbox[3]
    fe = FEModel(mesh, log=lambda s: None)
    st = Study(STATIC)
    st.bcs = [BC("fixed", faces=faces_at(mesh, 0, 0.0)), BC("force", faces=faces_at(mesh, 0, x1), fz=-500.0)]
    r = solve(fe, st)
    top = np.isclose(mesh.nodes[:, 2], geo.bbox[5])
    res[kind] = (len(geo.faces), sum(geo.volume_size.values()), r.fields["Verschiebung Z"].min(),
                 (mesh.nodes[top], r.fields["Von-Mises-Spannung"][top]), mesh.n_elements)
    print(f"       {kind.upper()}: {res[kind][0]} Flächen, V = {res[kind][1]:.0f} mm³, "
          f"u_z min = {res[kind][2]:.5f} mm, {res[kind][4]} Tet10")
check("gleiche Flächenzahl", res["step"][0] == res["stl"][0], f"({res['step'][0]} / {res['stl'][0]})")
near("Volumen STL (facettierte Bohrungen)", res["stl"][1], res["step"][1], 0.01)
near("Durchbiegung STL gegen STEP", res["stl"][2], res["step"][2], 0.02)
# Von-Mises an denselben Punkten der Oberseite (Raster, nächster Knoten), Abstand > 3 mm zu Rändern/Bohrungen
from scipy.spatial import cKDTree   # noqa: E402
(pa, sa), (pb, sb) = res["step"][3], res["stl"][3]
xs, ys = np.meshgrid(np.linspace(0.3, 0.7, 9) * x1, np.linspace(0.15, 0.85, 8) * geo.bbox[4])
probe = np.c_[xs.ravel(), ys.ravel(), np.full(xs.size, geo.bbox[5])]
da, ia = cKDTree(pa).query(probe)
db, ib = cKDTree(pb).query(probe)
edge = cKDTree(np.vstack([mesh.nodes[tri.ravel()] for f, tri in mesh.face_tris.items()
                          if not np.allclose(mesh.nodes[tri.ravel(), 2], geo.bbox[5])
                          and not np.allclose(mesh.nodes[tri.ravel(), 2], geo.bbox[2])]))
far = edge.query(probe)[0] > 3.0
near("Von-Mises Oberseite STL gegen STEP (Mittel über %d Punkte)" % far.sum(), sb[ib[far]].mean(), sa[ia[far]].mean(),
     0.02)

# 2b) sehr feine STL (≈ 270 000 Dreiecke): Oberfläche wird neu vernetzt, rechnet wie STEP
print("2b) Feine STL (Kante 0,6 mm): Oberfläche neu vernetzt")
fine = os.path.join(TMP, "platte_fein.stl")
to_stl(step, fine, size=0.6)
t = time.perf_counter()
geo = g.load_cad(fine)
check("als fein erkannt", bool(geo.note), f"({geo.note}, {time.perf_counter() - t:.1f} s)")
check("gleiche Flächenzahl", len(geo.faces) == res["step"][0], f"({len(geo.faces)})")
near("Volumen", sum(geo.volume_size.values()), res["step"][1], 0.005)
mesh = g.generate_mesh(4.0)
check("Netz-Flächen = Geometrie-Flächen", sorted(mesh.face_tris) == sorted(geo.faces), f"({len(mesh.face_tris)})")
for f in geo.faces:                                   # Flächenstücke richtig zugeordnet: Fläche wie in der Geometrie
    tri = mesh.face_tris[f][:, :3]
    a = 0.5 * np.linalg.norm(np.cross(mesh.nodes[tri[:, 1]] - mesh.nodes[tri[:, 0]],
                                      mesh.nodes[tri[:, 2]] - mesh.nodes[tri[:, 0]]), axis=1).sum()
    if abs(a - geo.face_area[f]) > 0.01 * geo.face_area[f] + 1.0:
        check(f"Fläche {f} zugeordnet", False, f"{a:.1f} statt {geo.face_area[f]:.1f} mm²")
        break
else:
    check("Flächenstücke den Flächen zugeordnet (Flächeninhalt ±1 %)", True)
fe = FEModel(mesh, log=lambda s: None)
st = Study(STATIC)
st.bcs = [BC("fixed", faces=faces_at(mesh, 0, 0.0)), BC("force", faces=faces_at(mesh, 0, geo.bbox[3]), fz=-500.0)]
r = solve(fe, st)
print(f"       {mesh.n_elements} Tet10 ({time.perf_counter() - t:.1f} s mit Laden)")
near("Durchbiegung feine STL gegen STEP", r.fields["Verschiebung Z"].min(), res["step"][2], 0.02)

# 2c) Zylinder wie aus einem CAD-Export: Deckel als Fächer aus Splitterdreiecken, Mantel als lange Streifen
print("2c) Zylinder Ø40 × 100 mit Splitterdreiecken (Fächer, 400 Segmente)")
import pyvista as pv   # noqa: E402
cyl = os.path.join(TMP, "zylinder.stl")
pv.Cylinder(center=(0, 0, 50), direction=(0, 0, 1), radius=20, height=100, resolution=400).triangulate().save(cyl)
t = time.perf_counter()
geo = g.load_cad(cyl)
check("3 Flächen (Mantel, 2 Deckel)", len(geo.faces) == 3, f"({len(geo.faces)})")
mesh = g.generate_mesh(5.0)
print(f"       {mesh.n_elements} Tet10 ({time.perf_counter() - t:.1f} s)")
fe = FEModel(mesh, log=lambda s: None)
st = Study(STATIC)
st.bcs = [BC("fixed", faces=faces_at(mesh, 2, 0.0)), BC("force", faces=faces_at(mesh, 2, 100.0), fz=-1000.0)]
r = solve(fe, st)
uz = r.fields["Verschiebung Z"][np.isclose(mesh.nodes[:, 2], 100.0)].mean()
near("Stauchung Zylinder F·L/(E·A) [mm]", -uz, 1000 * 100 / (210000 * math.pi * 20 ** 2), 0.02)

# 3) Fehlerfälle
print("3) Fehlerfälle")
bad = os.path.join(TMP, "offen.stl")
with open(bad, "w") as f:
    f.write("solid x\n")
    for tri in ([0, 0, 0], [1, 0, 0], [0, 1, 0]), ([0, 0, 0], [0, 1, 0], [0, 0, 1]):
        f.write(" facet normal 0 0 0\n  outer loop\n")
        for p in tri:
            f.write(f"   vertex {p[0]} {p[1]} {p[2]}\n")
        f.write("  endloop\n endfacet\n")
    f.write("endsolid x\n")
try:
    g.load_cad(bad)
    check("offene STL wird abgelehnt", False)
except ValueError as ex:
    check("offene STL wird abgelehnt", "geschlossen" in str(ex), f"({str(ex).splitlines()[0][:70]}…)")
from simcraft.cfd import domain   # noqa: E402
try:
    domain._import_cad(stl)
    check("Strömung mit STL wird abgelehnt", False)
except ValueError:
    check("Strömung mit STL wird abgelehnt", True)

print("ALLE STL-TESTS BESTANDEN" if ok_all else "STL-TESTS FEHLGESCHLAGEN")
sys.exit(0 if ok_all else 1)
