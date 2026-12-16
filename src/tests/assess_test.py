"""Bewertung: einzelne Spannungsspitzen (Ausreißer) erkennen, verzerrte Elemente gerade ziehen.

Aufruf aus src: ..\\_tools\\python\\python.exe tests\\assess_test.py"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from simcraft import geometry as g, interpret, mesh_repair            # noqa: E402
from simcraft.model import Study, BC, STATIC                          # noqa: E402
from simcraft.solver import FEModel, solve                            # noqa: E402

ok_all = True


def check(name, ok, info=""):
    global ok_all
    ok_all &= bool(ok)
    print(f"  [{'OK ' if ok else 'XX '}] {name} {info}")


def faces_at(mesh, axis, value):
    return [f for f, t in mesh.face_tris.items() if np.allclose(mesh.nodes[t.ravel(), axis], value, atol=1e-6)]


# Kragbalken 100 x 10 x 10 mm, Baustahl, 2 kN: glattes Spannungsfeld, SF um 1
g.make_box(100, 10, 10)
mesh = g.generate_mesh(2.5)
st = Study(STATIC)
st.bcs = [BC("fixed", faces=faces_at(mesh, 0, 0.0)), BC("force", faces=faces_at(mesh, 0, 100.0), fz=-2000.0)]
r = solve(FEModel(mesh, log=lambda s: None), st)
sf = r.fields["Sicherheitsfaktor"].copy()
a0 = interpret.assess(r, st, 100.0)
check("glattes Feld: keine Ausreißer", len(interpret.peak_outliers(mesh, sf)) == 0)
check("glattes Feld: kein Hinweis Spannungsspitze",
      not any(f.title == "Einzelne Spannungsspitze" for f in a0.findings))

# Mitten im Balken ein einzelner Knoten mit 5-facher Spannung (wie ein verzerrtes Element)
X = mesh.nodes
k = int(np.argmin(np.linalg.norm(X - [50, 5, 10], axis=1)))
r.fields["Von-Mises-Spannung"][k] *= 5
r.fields["Sicherheitsfaktor"][k] = sf.min() / 5
out = interpret.peak_outliers(mesh, r.fields["Sicherheitsfaktor"])
check("Einzelspitze erkannt", list(out) == [k], str(out))
a1 = interpret.assess(r, st, 100.0)
check("Hinweis Spannungsspitze", any(f.title == "Einzelne Spannungsspitze" for f in a1.findings))
check("Urteil unverändert", a1.level == a0.level and abs(a1.load_factor - a0.load_factor) < 1e-9,
      f"{a0.level}/{a1.level} {a0.load_factor:.3f}/{a1.load_factor:.3f}")

# Echte Kerbe: mehrere benachbarte Knoten steigen gemeinsam an -> kein Ausreißer
r.fields["Sicherheitsfaktor"][:] = sf
nb = np.unique(mesh.tets[(mesh.tets == k).any(axis=1)])
r.fields["Sicherheitsfaktor"][nb] = sf.min() / 3
r.fields["Sicherheitsfaktor"][k] = sf.min() / 4
check("Kerbe mit Anstieg kein Ausreißer", len(interpret.peak_outliers(mesh, r.fields["Sicherheitsfaktor"])) == 0)

# Verzerrtes quadratisches Element: Mittelknoten weit aus der Kante -> wird gerade gezogen
P = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
E10 = [(4, 0, 1), (5, 1, 2), (6, 0, 2), (7, 0, 3), (8, 2, 3), (9, 1, 3)]
C = np.vstack([P, [(P[a] + P[b]) / 2 for _, a, b in E10]])
C[4] += [0, 0.22, 0.0]                         # stark gebogen, aber nicht umgestülpt
T = np.arange(10)[None]
J = mesh_repair._jacobians(C[T])
check("Testelement verzerrt, nicht umgestülpt", J.min() > 0 and J.min() / J.max() < 0.2,
      f"{J.min() / J.max():.3f}")
n = mesh_repair.straighten(C, T)
check("verzerrtes Element gerade gezogen", n == 1 and np.allclose(C[4], [0.5, 0, 0]))

print("ALLE TESTS BESTANDEN" if ok_all else "FEHLER")
sys.exit(0 if ok_all else 1)
