"""Test phase 3: flow mesh (tetrahedra + prism layers) for the pipe bend (cavity) and the body (wind tunnel).
Checks volume, validity of all cells, boundary markers, y⁺ calculator and readability by SU2 (mesh check).
Usage:  ..\\_tools\\python\\python.exe tests\\cfd_mesh_test.py [grob|mittel|fein] [--su2]"""
from __future__ import annotations

import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from simcraft import geometry as geom  # noqa: E402
from simcraft.model import Study, BC, AERO, FLUID  # noqa: E402
from simcraft.cfd import domain, mesh, su2  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SAMPLES = os.path.join(ROOT, "samples")
WORK = os.path.join(ROOT, "cache", "cfd_mesh_test")
LEVEL = {"grob": "coarse", "mittel": "medium", "fein": "fine"}.get(
    next((a for a in sys.argv[1:] if not a.startswith("--")), "mittel"), "medium")
RUN_SU2 = "--su2" in sys.argv
fails = []


def check(name, got, ref, tol=0.02):
    err = abs(got - ref) / abs(ref)
    ok = err <= tol
    if not ok:
        fails.append(name)
    print(f"  [{'OK ' if ok else 'FEHLER'}] {name}: {got:.6g} (Soll {ref:.6g}, Abw. {100 * err:.2f} %)")


def ok(name, cond, info=""):
    if not cond:
        fails.append(name)
    print(f"  [{'OK ' if cond else 'FEHLER'}] {name} {info}")


def su2_check(m: mesh.FlowMesh, markers_cfg: dict):
    """SU2 reads the mesh and computes 2 iterations (mesh preprocessing, orientation, markers)."""
    d = os.path.dirname(m.su2)
    cfg = su2.inc_base(mesh=os.path.basename(m.su2), iters=2)
    cfg.update(markers_cfg)
    su2.write_cfg(os.path.join(d, "case.cfg"), cfg)
    rc = su2.run(d, log=None)
    logtxt = open(os.path.join(d, "su2.log"), encoding="utf-8", errors="replace").read()
    ok("SU2 liest das Netz und rechnet", rc == 0, f"(Code {rc})")
    for ln in logtxt.splitlines():
        if "orientation" in ln.lower() or "re-orientation" in ln.lower() or "negative" in ln.lower():
            print("     SU2:", ln.strip())


def check_mesh(m: mesh.FlowMesh, dom: domain.FlowDomain, groups: set[str]):
    print("  ", m.summary(), f"({m.seconds:.1f} s)")
    for w in m.warnings:
        print("   WARNUNG:", w)
    check("Netzvolumen = Gebietsvolumen [mm³]", m.volume, dom.volume, 0.01)
    ok("alle Zellen mit positivem Volumen", m.min_volume > 0, f"(kleinstes {m.min_volume:.3g} mm³)")
    ok("Wandschichten vorhanden", m.n_prisms > 0 and m.layers.get("n", 0) > 0,
       f"({m.n_prisms} Prismen, {m.layers.get('n')} Schichten, Dicke min. {100 * m.layer_scale_min:.0f} %)")
    ok("Randmarker = Gebietsgruppen", set(m.markers) == groups, str(sorted(m.markers)))


# ---------------------------------------------------------------- y⁺ calculator
print("\ny⁺-Rechner")
# plate Re = 1e6 (U = 15 m/s, L = 1 m, ν = 1.5e-5): c_f = 0.026 Re^(−1/7) = 3.57e-3, u_τ = 0.634 m/s
cf = mesh.skin_friction(1e6, internal=False)
check("c_f Platte Re 10⁶ (0,026 Re^−1/7)", cf, 0.026 / 1e6 ** (1 / 7), 1e-9)
y1 = mesh.first_cell_height(15.0, 1.0, 1.5e-5, 1.0)
check("erste Zellhöhe für y⁺ = 1 [m]", y1, 1.5e-5 / (15 * math.sqrt(cf / 2)), 1e-9)
check("y⁺ zurückgerechnet", mesh.y_plus_of(y1, 15.0, 1.0, 1.5e-5), 1.0, 1e-9)
sp = mesh.layer_spec(2.0, True, 15.0, 1.0, 1.5e-5, internal=False)
check("oberste Schicht = 0,4 h", sp.first * sp.ratio ** (sp.n - 1), 0.8, 0.25)
print(f"   Schichten: {sp.n} × ab {sp.first * 1000:.3g} µm, Wachstum {sp.ratio:.3g}, Dicke {sp.total:.3g} mm")

# ---------------------------------------------------------------- pipe bend
print(f"\nRohrbogen – Hohlraum, Netz {LEVEL}")
p = os.path.join(SAMPLES, "rohrbogen.step")
geo = geom.load_cad(p)
import gmsh  # noqa: E402
ends = [f for f in geo.faces if abs(gmsh.model.occ.getCenterOfMass(2, f)[0]) < 1e-6 or
        abs(gmsh.model.occ.getCenterOfMass(2, f)[1] - 100.0) < 1e-6]
fin = min(ends, key=lambda f: gmsh.model.occ.getCenterOfMass(2, f)[0])
fout = [f for f in ends if f != fin][0]
st = Study(FLUID)
st.bcs = [BC("inlet", faces=[fin], value=10.0, flow_spec="volume"), BC("outlet", faces=[fout])]
dom = domain.build(p, st, os.path.join(WORK, "rohr"))
t = time.time()
m = mesh.build(dom, st, os.path.join(WORK, "rohr"), LEVEL, log=print)
check_mesh(m, dom, {"inlet_0", "outlet_1", "wall"})
ok("turbulent erkannt (Re ≈ 10 500)", m.layers["turbulent"], f"Re = {m.Re:.0f}")
if RUN_SU2:
    su2_check(m, {"MARKER_INLET": ("inlet_0", 0.0, 0.5, 1.0, 0.0, 0.0), "INC_INLET_TYPE": "VELOCITY_INLET",
                  "INC_OUTLET_TYPE": "PRESSURE_OUTLET", "MARKER_OUTLET": ("outlet_1", 0.0),
                  "MARKER_HEATFLUX": ("wall", 0.0)})

# ---------------------------------------------------------------- body in the wind tunnel
print(f"\nKörper – Windkanal +X mit festem Boden, 30 m/s, Netz {LEVEL}")
p3 = os.path.join(SAMPLES, "koerper.step")
geom.load_cad(p3)
st3 = Study(AERO)
st3.flow.ground = "fixed"
st3.flow.velocity = 30.0
dom3 = domain.build(p3, st3, os.path.join(WORK, "aero"))
m3 = mesh.build(dom3, st3, os.path.join(WORK, "aero"), LEVEL, log=print)
check_mesh(m3, dom3, {"inlet", "outlet", "far", "ground", "wall"})
if RUN_SU2:
    su2_check(m3, {"MARKER_INLET": ("inlet", 0.0, 30.0, 1.0, 0.0, 0.0), "INC_INLET_TYPE": "VELOCITY_INLET",
                   "INC_OUTLET_TYPE": "PRESSURE_OUTLET", "MARKER_OUTLET": ("outlet", 0.0),
                   "MARKER_SYM": ("far",), "MARKER_HEATFLUX": ("wall", 0.0, "ground", 0.0)})

print()
print("ALLE NETZTESTS BESTANDEN" if not fails else f"FEHLER: {fails}")
sys.exit(1 if fails else 0)
