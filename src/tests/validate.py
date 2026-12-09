"""Validierung gegen Handrechnungen. Aufruf: python tests\\validate.py"""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from femsim import geometry as g                       # noqa: E402
from femsim.model import Study, BC, STATIC, MODAL, THERMAL  # noqa: E402
from femsim.solver import FEModel, solve                # noqa: E402

L, B, H = 100.0, 10.0, 20.0     # x, y, z
E, NU, RHO = 210000.0, 0.30, 7.85e-9
ok_all = True


def check(name, got, ref, tol):
    global ok_all
    err = abs(got - ref) / abs(ref)
    ok = err <= tol
    ok_all &= ok
    print(f"  [{'OK ' if ok else 'XX '}] {name}: {got:.6g} (Referenz {ref:.6g}, Abw. {100 * err:.2f} %)")


def faces_at(mesh, axis, value):
    out = []
    for f, tri in mesh.face_tris.items():
        if np.allclose(mesh.nodes[tri.ravel(), axis], value, atol=1e-6):
            out.append(f)
    return out


g.make_box(L, B, H)
t = time.perf_counter()
mesh = g.generate_mesh(3.0)
fe = FEModel(mesh, log=lambda s: None)
print(f"Netz: {mesh.n_nodes} Knoten, {mesh.n_elements} Elemente ({time.perf_counter() - t:.2f} s)")
x0, x1 = faces_at(mesh, 0, 0.0), faces_at(mesh, 0, L)
y0, z0, z1 = faces_at(mesh, 1, 0.0), faces_at(mesh, 2, 0.0), faces_at(mesh, 2, H)

# 1) Kragbalken, Endkraft -------------------------------------------------
print("1) Kragbalken mit Endkraft Fz = -100 N")
st = Study(STATIC)
st.bcs = [BC("fixed", faces=x0), BC("force", faces=x1, fz=-100.0)]
r = solve(fe, st)
tip = r.fields["Verschiebung Z"][np.isclose(mesh.nodes[:, 0], L)].mean()
I = B * H ** 3 / 12
G = E / (2 * (1 + NU))
d_ref = 100 * L ** 3 / (3 * E * I) + 100 * L / (5 / 6 * G * B * H)
check("Durchbiegung Spitze [mm] (Timoshenko)", -tip, d_ref, 0.03)
sel = np.isclose(mesh.nodes[:, 0], L / 2) & np.isclose(mesh.nodes[:, 2], H)
check("Biegespannung sigma_xx bei L/2 oben [MPa]", r.fields["σxx"][sel].mean(), 100 * (L / 2) * (H / 2) / I, 0.03)
check("Reaktionskraft Z [N]", list(r.reactions.values())[0][2], 100.0, 1e-6)

# 2) Druck -----------------------------------------------------------------
print("2) Druck 1 MPa auf Oberseite -> Summe Lasten")
st = Study(STATIC)
st.bcs = [BC("fixed", faces=z0), BC("pressure", faces=z1, value=1.0)]
r = solve(fe, st)
check("Reaktion Z = p*A [N]", list(r.reactions.values())[0][2], 1.0 * L * B, 1e-6)

# 3) Waermedehnung, frei gelagert (Symmetrie-Lager) -------------------------
print("3) Freie Waermedehnung dT = 100 K")
st = Study(STATIC)
st.bcs = [BC("displacement", faces=x0, ux=0.0, uy=None, uz=None),
          BC("displacement", faces=y0, ux=None, uy=0.0, uz=None),
          BC("displacement", faces=z0, ux=None, uy=None, uz=0.0),
          BC("thermal_strain", value=120.0, value2=20.0)]
r = solve(fe, st)
ux = r.fields["Verschiebung X"][np.isclose(mesh.nodes[:, 0], L)].mean()
check("Laengung [mm] = alpha*dT*L", ux, 12e-6 * 100 * L, 1e-4)
print(f"       max. Von-Mises (soll ~0): {r.fields['Von-Mises-Spannung'].max():.3e} MPa")

# 4) Modal ------------------------------------------------------------------
print("4) Eigenfrequenz Kragbalken")
st = Study(MODAL, n_modes=4)
st.bcs = [BC("fixed", faces=x0)]
r = solve(fe, st)
Iy = H * B ** 3 / 12
f_ref = 1.875104 ** 2 / (2 * np.pi) * np.sqrt(E * Iy / (RHO * B * H * L ** 4))
print("       Frequenzen:", np.round(r.frequencies, 1))
check("1. Biegeeigenfrequenz [Hz] (Euler-Bernoulli)", r.frequencies[0], f_ref, 0.03)
check("Gesamtmasse [kg]", float(r.summary["Gesamtmasse"].split()[0]), 7850 * L * B * H * 1e-9, 1e-3)

print("4b) Frei-frei: 6 Starrkoerpermoden ~0 Hz")
st = Study(MODAL, n_modes=8)
r = solve(fe, st)
print("       Frequenzen:", np.round(r.frequencies, 2))
ok_all &= bool(np.all(r.frequencies[:6] < 1.0) and r.frequencies[6] > 100)

# 5) Thermisch ----------------------------------------------------------------
print("5) Waermeleitung Stab 100 -> 0 degC")
st = Study(THERMAL)
st.bcs = [BC("temperature", faces=x0, value=100.0), BC("temperature", faces=x1, value=0.0)]
r = solve(fe, st)
mid = np.isclose(mesh.nodes[:, 0], L / 2)
check("T bei L/2 [degC]", r.fields["Temperatur"][mid].mean(), 50.0, 1e-6)
check("Waermestromdichte [W/m^2]", r.fields["Wärmestromdichte |q|"].mean(), 50 * 100 / (L / 1000), 1e-6)

print("5b) Waermeleistung 10 W + Konvektion h=1000 W/m2K, T_inf=20")
st = Study(THERMAL)
st.bcs = [BC("heat_power", faces=x0, value=10.0), BC("convection", faces=x1, value=1000.0, value2=20.0)]
r = solve(fe, st)
# Energiebilanz: T(L) = 20 + P/(h A); T(0) = T(L) + P L/(k A)
A = B * H * 1e-6
TL = 20 + 10 / (1000 * A)
T0 = TL + 10 * (L / 1000) / (50 * A)
check("T an x=L [degC]", r.fields["Temperatur"][np.isclose(mesh.nodes[:, 0], L)].mean(), TL, 1e-4)
check("T an x=0 [degC]", r.fields["Temperatur"][np.isclose(mesh.nodes[:, 0], 0)].mean(), T0, 1e-4)

# 6) 3D-Druck: Zugstab quer / parallel zu den Layern -----------------------------
from femsim.materials import LIBRARY   # noqa: E402
pla = LIBRARY["PLA (3D-Druck)"]
F = 1000.0
sig = F / (B * H)
for axis, E_ref, sf_ref in ((0, pla.E_z, pla.strength_z / sig), (2, pla.E, 100.0)):
    print(f"6) PLA-Zugstab, Druckrichtung {'XYZ'[axis]} ({'quer' if axis == 0 else 'parallel'} zu Layern)")
    st = Study(STATIC)
    st.default_material = pla
    st.build_axis = axis
    st.bcs = [BC("displacement", faces=x0, ux=0.0, uy=None, uz=None),
              BC("displacement", faces=y0, ux=None, uy=0.0, uz=None),
              BC("displacement", faces=z0, ux=None, uy=None, uz=0.0),
              BC("force", faces=x1, fx=F)]
    r = solve(fe, st)
    ux = r.fields["Verschiebung X"][np.isclose(mesh.nodes[:, 0], L)].mean()
    check("Laengung [mm] = F L/(E A)", ux, F * L / (E_ref * B * H), 1e-4)
    check("SF Layerhaftung", r.fields["Layer: Sicherheitsfaktor"].min(), sf_ref, 1e-3)
    print("       ", r.summary.get("Versagt zuerst"), "|", r.summary.get("SF Layer je Richtung X/Y/Z"),
          "|", r.summary.get("Empfehlung", "-"))

print("\nALLE TESTS BESTANDEN" if ok_all else "\nFEHLER IN TESTS")
sys.exit(0 if ok_all else 1)
