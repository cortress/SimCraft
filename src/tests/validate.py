"""Validation against hand calculations. Usage: python tests\\validate.py"""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from simcraft import geometry as g                       # noqa: E402
from simcraft.model import Study, BC, STATIC, MODAL, THERMAL  # noqa: E402
from simcraft.solver import FEModel, solve                # noqa: E402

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

# 1) cantilever, end force -------------------------------------------------
print("1) Kragbalken mit Endkraft Fz = -100 N")
st = Study(STATIC)
st.bcs = [BC("fixed", faces=x0), BC("force", faces=x1, fz=-100.0)]
r = solve(fe, st)
tip = r.fields["Verschiebung Z"][np.isclose(mesh.nodes[:, 0], L)].mean()
I = B * H ** 3 / 12
G = E / (2 * (1 + NU))
d_ref = 100 * L ** 3 / (3 * E * I) + 100 * L / (5 / 6 * G * B * H)
check("Durchbiegung Spitze [mm] (Timoshenko)", -tip, d_ref, 0.02)
sel = np.isclose(mesh.nodes[:, 0], L / 2) & np.isclose(mesh.nodes[:, 2], H)
check("Biegespannung sigma_xx bei L/2 oben [MPa]", r.fields["σxx"][sel].mean(), 100 * (L / 2) * (H / 2) / I, 0.02)
check("Reaktionskraft Z [N]", list(r.reactions.values())[0][2], 100.0, 1e-6)

# 2) pressure -----------------------------------------------------------------
print("2) Druck 1 MPa auf Oberseite -> Summe Lasten")
st = Study(STATIC)
st.bcs = [BC("fixed", faces=z0), BC("pressure", faces=z1, value=1.0)]
r = solve(fe, st)
check("Reaktion Z = p*A [N]", list(r.reactions.values())[0][2], 1.0 * L * B, 1e-6)

# 3) thermal expansion, free support (symmetry supports) -------------------------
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
check("1. Biegeeigenfrequenz [Hz] (Euler-Bernoulli)", r.frequencies[0], f_ref, 0.02)
check("Gesamtmasse [kg]", float(r.summary["Gesamtmasse"].split()[0]), 7850 * L * B * H * 1e-9, 1e-3)

print("4b) Frei-frei: 6 Starrkoerpermoden ~0 Hz")
st = Study(MODAL, n_modes=8)
r = solve(fe, st)
print("       Frequenzen:", np.round(r.frequencies, 2))
ok_all &= bool(np.all(r.frequencies[:6] < 1.0) and r.frequencies[6] > 100)

# 5) thermal ----------------------------------------------------------------
print("5) Waermeleitung Stab 100 -> 0 degC")
st = Study(THERMAL)
st.bcs = [BC("temperature", faces=x0, value=100.0), BC("temperature", faces=x1, value=0.0)]
r = solve(fe, st)
mid = np.abs(mesh.nodes[:, 0] - L / 2) < 3.0          # nodes around the middle against the exact linear profile
check("T um L/2 [degC] (exakt linear)", r.fields["Temperatur"][mid].mean(),
      float((100 * (1 - mesh.nodes[mid, 0] / L)).mean()), 1e-6)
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

# 6) 3D printing: tension bar across / parallel to the layers -----------------------------
from simcraft.materials import LIBRARY, PrintSettings, infill_factors   # noqa: E402
pla = LIBRARY["PLA (3D-Druck)"]
F = 1000.0
sig = F / (B * H)
for axis, E_ref, sf_ref in ((0, pla.E_z, pla.strength_z / sig), (2, pla.E, 100.0)):
    print(f"6) PLA-Zugstab, Druckrichtung {'XYZ'[axis]} ({'quer' if axis == 0 else 'parallel'} zu Layern)")
    st = Study(STATIC)
    st.default_material = pla
    st.build_axis = axis
    st.printing = PrintSettings(infill=100.0)          # solid: material values directly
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

# 6b) 3D printing with shell and infill: tension bar, print direction Z ---------------------------
print("6b) PLA-Zugstab gedruckt: Wand 1,2 mm, 5/3 Lagen à 0,2 mm, 15 % Gyroid")
Lp, Bp, Hp = 60.0, 10.0, 12.0
g.make_box(Lp, Bp, Hp)
mesh_p = g.generate_mesh(1.0)
fe_p = FEModel(mesh_p, log=lambda s: None)
ps = PrintSettings(wall=1.2, infill=15.0, pattern="Gyroid", top_layers=5, bottom_layers=3, layer_height=0.2)
st = Study(STATIC)
st.default_material = pla
st.build_axis = 2
st.printing = ps
dL = 0.1                                          # displacement-controlled: end face x = L uniformly by 0.1 mm
st.bcs = [BC("displacement", faces=faces_at(mesh_p, 0, 0.0), ux=0.0, uy=None, uz=None),
          BC("displacement", faces=faces_at(mesh_p, 1, 0.0), ux=None, uy=0.0, uz=None),
          BC("displacement", faces=faces_at(mesh_p, 2, 0.0), ux=None, uy=None, uz=0.0),
          BC("displacement", faces=faces_at(mesh_p, 0, Lp), ux=dL, uy=None, uz=None, name="Zug")]
r = solve(fe_p, st)
fE = infill_factors("Gyroid", 15.0)[0]
A_core = (Bp - 2 * ps.wall) * (Hp - ps.top - ps.bottom)
A_skin = Bp * Hp - A_core
EA = pla.E * A_skin + fE * pla.E * A_core
# strain in the undisturbed middle part (solid end walls lie at the end faces)
Fx = abs(r.reactions["Zug"][0])
X = mesh_p.nodes[:, 0]
u = r.fields["Verschiebung X"]
eps = (u[np.abs(X - 0.75 * Lp) < 0.3].mean() - u[np.abs(X - 0.25 * Lp) < 0.3].mean()) / (0.5 * Lp)
print(f"       {mesh_p.n_elements} Elemente | {r.summary.get('3D-Druck')}")
check("Längssteifigkeit EA [N] = E A_Hülle + E_Füllung A_Kern", Fx / eps, EA, 0.02)
V_core = (Lp - 2 * ps.wall) * A_core
m_ref = pla.rho * 1e-9 * (Lp * Bp * Hp - V_core + 0.15 * V_core) * 1000      # g
check("Masse gedruckt [g]", float(r.summary["Masse gedruckt"].split()[0]), m_ref, 0.02)
print("6c) Gedruckter Kragbalken 120 x 10 x 12: Biegesteifigkeit EI aus der Krümmung im Mittelteil")
Lb = 120.0
g.make_box(Lb, Bp, Hp)
mesh_b = g.generate_mesh(1.0)
st_b = Study(STATIC)
st_b.default_material = pla
st_b.build_axis = 2
st_b.printing = ps
st_b.bcs = [BC("fixed", faces=faces_at(mesh_b, 0, 0.0)), BC("force", faces=faces_at(mesh_b, 0, Lb), fz=-20.0)]
r = solve(FEModel(mesh_b, log=lambda s: None), st_b)
Xb, wb = mesh_b.nodes[:, 0], -r.fields["Verschiebung Z"]
w3 = [wb[np.abs(Xb - x) < 0.3].mean() for x in (40.0, 60.0, 80.0)]
kappa = (w3[0] - 2 * w3[1] + w3[2]) / 20.0 ** 2          # w'' = M / EI, M = F (L - x)
Ec = fE * pla.E
zc = (pla.E * Bp * Hp * Hp / 2 - (pla.E - Ec) * A_core * (ps.bottom + Hp - ps.top) / 2) / EA


def I_rect(b, z0, z1):
    return b * (z1 - z0) ** 3 / 12 + b * (z1 - z0) * ((z0 + z1) / 2 - zc) ** 2


EI = pla.E * I_rect(Bp, 0.0, Hp) - (pla.E - Ec) * I_rect(Bp - 2 * ps.wall, ps.bottom, Hp - ps.top)
check("Biegesteifigkeit EI [N mm²] (Hülle massiv, Kern Füllung)", 20.0 * (Lb - 60.0) / kappa, EI, 0.02)
print("6d) Gleicher Stab mit 100 % Füllung = massiv")
st.printing = PrintSettings(infill=100.0)
st.bcs[-1] = BC("force", faces=faces_at(mesh_p, 0, Lp), fx=F)
r = solve(fe_p, st)
ux = r.fields["Verschiebung X"][np.isclose(mesh_p.nodes[:, 0], Lp)].mean()
check("Längung [mm] = F L/(E A)", ux, F * Lp / (pla.E * Bp * Hp), 1e-4)

print("6e) Gedruckter Stab (Hülle/Füllung): freie Wärmedehnung 20 -> 60 °C")
st = Study(STATIC)
st.default_material, st.build_axis, st.printing = pla, 2, ps
st.bcs = [BC("displacement", faces=faces_at(mesh_p, 0, 0.0), ux=0.0, uy=None, uz=None),
          BC("displacement", faces=faces_at(mesh_p, 1, 0.0), ux=None, uy=0.0, uz=None),
          BC("displacement", faces=faces_at(mesh_p, 2, 0.0), ux=None, uy=None, uz=0.0),
          BC("thermal_strain", value=60.0, value2=20.0)]
r = solve(fe_p, st)
ux = r.fields["Verschiebung X"][np.isclose(mesh_p.nodes[:, 0], Lp)].mean()
check("Längung [mm] = alpha dT L", ux, pla.alpha * 40 * Lp, 1e-4)
vm = r.fields["Von-Mises-Spannung"].max()
ok_all &= vm < 1e-6
print(f"  [{'OK ' if vm < 1e-6 else 'XX '}] keine Scheinspannung an der Grenze Hülle/Füllung: max. Von-Mises {vm:.1e} MPa")

print("6f) Gedruckte Platte 40 x 40 x 12: Wärmeleitung quer zu den Layern (Bodenlagen, Füllung, Decklagen in Reihe)")
from simcraft.materials import infill_conductivity   # noqa: E402
g.make_box(40.0, 40.0, Hp)
mesh_t = g.generate_mesh(1.5)
st = Study(THERMAL)
st.default_material, st.build_axis, st.printing = pla, 2, ps
st.bcs = [BC("temperature", faces=faces_at(mesh_t, 2, 0.0), value=100.0),
          BC("temperature", faces=faces_at(mesh_t, 2, Hp), value=0.0)]
r = solve(FEModel(mesh_t, log=lambda s: None), st)
kc = infill_conductivity(pla.k, 0.15)
R1 = (ps.top + ps.bottom) / 1000 / pla.k + (Hp - ps.top - ps.bottom) / 1000 / kc
cen = (np.abs(mesh_t.nodes[:, 0] - 20) < 6) & (np.abs(mesh_t.nodes[:, 1] - 20) < 6)   # far away from the walls
check("Wärmestromdichte Mitte [W/m²] = dT / Summe(t/k)", r.fields["Wärmestromdichte |q|"][cen].mean(), 100 / R1, 0.02)

print("6g) Gedruckter Stab fest-frei: erste Längseigenfrequenz (1D-Stab mit massiven Endwänden)")
st = Study(MODAL, n_modes=8)
st.default_material, st.build_axis, st.printing = pla, 2, ps
st.bcs = [BC("fixed", faces=faces_at(mesh_p, 0, 0.0))]
r = solve(fe_p, st)
f_ax = r.frequencies[int(np.argmax(r.eff_mass[:, 0]))]
import scipy.linalg as sl   # noqa: E402
n1 = 1200
xs = (np.arange(n1) + 0.5) * Lp / n1
cap = (xs < ps.wall) | (xs > Lp - ps.wall)
EA1 = np.where(cap, pla.E * Bp * Hp, EA)
mA1 = pla.rho * 1e-12 * np.where(cap, Bp * Hp, A_skin + 0.15 * A_core)
K1, M1 = np.zeros((n1 + 1, n1 + 1)), np.zeros((n1 + 1, n1 + 1))
for e in range(n1):
    K1[e:e + 2, e:e + 2] += EA1[e] / (Lp / n1) * np.array([[1, -1], [-1, 1]])
    M1[e:e + 2, e:e + 2] += mA1[e] * Lp / n1 / 6 * np.array([[2, 1], [1, 2]])
f_ref = np.sqrt(sl.eigh(K1[1:, 1:], M1[1:, 1:], eigvals_only=True, subset_by_index=[0, 0])[0]) / (2 * np.pi)
check("Längseigenfrequenz [Hz]", f_ax, f_ref, 0.02)

# 7) point load and force direction ---------------------------------------------------
print("7) Punktlast Mitte Stirnflaeche, Betrag 100 N, Richtung (0,0,-1)")
st = Study(STATIC)
st.bcs = [BC("fixed", faces=x0),
          BC("force", apply="point", point=[L, B / 2, H / 2], faces=x1, dir_mode="vector",
             magnitude=100.0, dvec=[0.0, 0.0, -2.0])]
r = solve(fe, st)
tip = r.fields["Verschiebung Z"][np.isclose(mesh.nodes[:, 0], L)].mean()
check("Reaktion Z [N]", list(r.reactions.values())[0][2], 100.0, 1e-6)
check("Durchbiegung wie Flaechenlast [mm]", -tip, d_ref, 0.02)
print("7b) Kraft senkrecht zur Flaeche, 100 N")
st.bcs[1] = BC("force", faces=x1, dir_mode="normal", magnitude=100.0)
r = solve(fe, st)
check("Reaktion X [N] (Kraft drueckt in -X)", -list(r.reactions.values())[0][0], -100.0, 1e-6)


def two_boxes(gap):
    """Block A (0..30, 0..30, 0..10) and block B above it (z = 10+gap .. 40+gap)."""
    g._init()
    a = g.gmsh.model.occ.addBox(0, 0, 0, 30, 30, 10)
    b = g.gmsh.model.occ.addBox(0, 0, 10 + gap, 30, 30, 30)
    if gap == 0:
        g.gmsh.model.occ.fragment([(3, a)], [(3, b)])
    g.gmsh.model.occ.synchronize()
    m = g.generate_mesh(3.0)
    top = faces_at(m, 2, 40 + gap)
    bot = faces_at(m, 2, 0.0)
    za, zb = faces_at(m, 2, 10.0), faces_at(m, 2, 10.0 + gap)
    return m, bot, top, za, zb


# 8) bolt: two separate blocks connected only by an M10 bolt -------
print("8) Schraube M10 8.8 verbindet zwei getrennte Bloecke (Spalt 5 mm)")
m2, bot, top, za, zb = two_boxes(5.0)
fe2 = FEModel(m2, log=lambda s: None)
for load, lab in (((0.0, 0.0, 5000.0), "Zug"), ((800.0, 0.0, 0.0), "Quer")):
    st = Study(STATIC)
    st.bcs = [BC("fixed", faces=bot), BC("force", faces=top, fx=load[0], fz=load[2]),
              BC("bolt", faces=za, faces2=zb, bolt_size="M10", bolt_grade="8.8", preload_on=(lab == "Zug"))]
    r = solve(fe2, st)
    c = r.connectors[0]
    if lab == "Zug":
        check("Schraubenlaengskraft = Last [N] (mit Vorspannung)", c["N"], 5000.0, 1e-3)
    else:
        check("Schraubenquerkraft = Last [N]", c["Q"], 800.0, 1e-3)
        # bending moment at the head side: the load acts 35 mm above the underside of B -> on the bolt
        print(f"        Biegemoment {c['Mb']:.4g} Nmm, sigma_v {c['sv']:.4g} MPa, SF {c['sf']:.3g}")
print("8b) Schraube in Modalanalyse: Block B schwingt auf der Schraube")
st = Study(MODAL, n_modes=3)
st.bcs = [BC("fixed", faces=bot), BC("bolt", faces=za, faces2=zb, bolt_size="M10", bolt_grade="8.8")]
r = solve(fe2, st)
print("       Frequenzen:", np.round(r.frequencies, 1))
ok_all &= bool(r.frequencies[0] > 1.0)

# 9) weld between two merged blocks ------------------------------
print("9) Kehlnaht a=4 umlaufend um Kontaktflaeche 30x30 (Laenge 120 mm)")
m3, bot, top, za, _ = two_boxes(0.0)
fe3 = FEModel(m3, log=lambda s: None)
va, vb = m3.volumes[:2]
Fz, Fx = 20000.0, 1000.0
st = Study(STATIC)
st.bcs = [BC("fixed", faces=bot), BC("force", faces=top, fz=Fz),
          BC("weld", volumes=[va, vb], weld_type="fillet", weld_a=4.0, weld_metal="S235")]
r = solve(fe3, st)
c = r.connectors[0]
check("Naht-Normalkraft [N]", abs(c["N"]), Fz, 0.02)
check("Nahtspannung sigma_w = F/(a*l) [MPa]", c["sv"], Fz / (4 * 120), 0.02)
st.bcs[1] = BC("force", faces=top, fx=Fx)
r = solve(fe3, st)
c = r.connectors[0]
# bending: M = Fx*30 (lever top edge -> contact face), W of the weld as a line a*(2*b*h/... )
Iw = 4 * (2 * 30 * 15 ** 2 + 2 * 30 ** 3 / 12)          # about the centre axis, 4 sides a=4
sig_ref = np.hypot(Fx * 30 * 15 / Iw, Fx / (4 * 120))
check("Querkraft [N]", c["Q"], Fx, 0.02)
check("Nahtspannung aus Biegung+Schub [MPa]", c["sv"], sig_ref, 0.02)

# 10) large deformation: cantilever with end load, exact elastica (Mattiasson 1981, PL²/EI = 2) -----------------
print("10) Große Verformung: Kragbalken 100 x 4 x 4, Endlast PL²/EI = 2 (Elastica)")
from simcraft.materials import Material   # noqa: E402
Le, be, Ee = 100.0, 4.0, 1000.0
g.make_box(Le, be, be)
mesh_e = g.generate_mesh(1.0)
EIe = Ee * be ** 4 / 12
st = Study(STATIC)
st.default_material = Material("Test nu=0", Ee, 0.0, 1000, 1e6, 1.0, 0.0)   # nu = 0: beam theory exact
st.nonlinear = True
st.bcs = [BC("fixed", faces=faces_at(mesh_e, 0, 0.0)), BC("force", faces=faces_at(mesh_e, 0, Le), fz=-2 * EIe / Le ** 2)]
r = solve(FEModel(mesh_e, log=lambda s: None), st)
Ue = r.fields["Verschiebung"][np.isclose(mesh_e.nodes[:, 0], Le)].mean(axis=0)
check("Absenkung Spitze v/L", -Ue[2] / Le, 0.49346, 0.02)
check("Verkürzung Spitze u/L", -Ue[0] / Le, 0.16064, 0.02)
print("       ", r.summary.get("Rechnung"))

print("\nALLE TESTS BESTANDEN" if ok_all else "\nFEHLER IN TESTS")
sys.exit(0 if ok_all else 1)
