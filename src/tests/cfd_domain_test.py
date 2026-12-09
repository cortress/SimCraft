"""Test Phase 2: Strömungsgebiet aus CAD (Hohlraum mit Deckeln, Bauteil als Fluid, Windkanal).
Aufruf:  ..\\_tools\\python\\python.exe tests\\cfd_domain_test.py"""
from __future__ import annotations

import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from simcraft import geometry as geom  # noqa: E402
from simcraft.model import Study, BC, AERO, FLUID  # noqa: E402
from simcraft.cfd import domain  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SAMPLES = os.path.join(ROOT, "samples")
WORK = os.path.join(ROOT, "cache", "cfd_domain_test")
fails = []


def check(name, got, ref, tol=0.02):
    err = abs(got - ref) / abs(ref)
    ok = err <= tol
    if not ok:
        fails.append(name)
    print(f"  [{'OK ' if ok else 'FEHLER'}] {name}: {got:.6g} (Soll {ref:.6g}, Abw. {100 * err:.2f} %)")


def end_faces(geo, path):
    """Ebene Ringflächen an den Rohrenden (kleinste Flächen mit Normale entlang X bzw. Y an den Enden)."""
    import gmsh
    out = []
    for f in geo.faces:
        c = gmsh.model.occ.getCenterOfMass(2, f)
        if abs(c[0]) < 1e-6 or abs(c[1] - 100.0) < 1e-6:
            out.append(f)
    return out


print("\nRohrbogen – Hohlraum mit Deckeln")
p = os.path.join(SAMPLES, "rohrbogen.step")
geo = geom.load_cad(p)
import gmsh  # noqa: E402
ends = end_faces(geo, p)
print("  Stirnflächen:", ends)
assert len(ends) == 2, ends
st = Study(FLUID)
fin = min(ends, key=lambda f: gmsh.model.occ.getCenterOfMass(2, f)[0])
fout = [f for f in ends if f != fin][0]
st.bcs = [BC("inlet", faces=[fin], value=5.0, flow_spec="volume"), BC("outlet", faces=[fout])]
dom = domain.build(p, st, os.path.join(WORK, "rohr"))
print(" ", dom.summary())
def ext_vol(d):
    """Volumen der Auslass-Verlängerungen (Querschnitt × Länge)."""
    return sum(d.areas[g] / len(pl) * e[3] for g, pl in d.outlet_planes.items() for e in pl)


check("Auslass verlängert um 5 D_h [mm]", dom.outlet_planes["outlet_1"][0][3], 5 * 20.0)
check("Fluidvolumen [mm³] = π Ri² · Rohrlänge (+ Verlängerung)", dom.volume - ext_vol(dom),
      math.pi * 10 ** 2 * (120 + math.pi / 2 * 40))
assert set(dom.groups) == {"inlet_0", "outlet_1", "wall"}, dom.groups
assert gmsh.model.getCurrent() == "simcraft", gmsh.model.getCurrent()
assert len(geo.faces) == len(gmsh.model.getEntities(2)), "Bauteilmodell verändert"
pts, tris = domain.preview(dom)
print("  Vorschau:", {g: len(t) for g, t in tris.items()})

print("\nRohrbogen – Bauteil als Fluidkörper (Wand 2 mm als 'Fluid', nur Formtest)")
st2 = Study(FLUID)
st2.flow.domain = "solid"
st2.bcs = [BC("inlet", faces=[fin]), BC("outlet", faces=[fout])]
dom2 = domain.build(p, st2, os.path.join(WORK, "solid"))
print(" ", dom2.summary())
check("Volumen = Bauteilvolumen [mm³] (+ Verlängerung)", dom2.volume - ext_vol(dom2),
      math.pi * (12 ** 2 - 10 ** 2) * (120 + math.pi / 2 * 40))
assert {"inlet_0", "outlet_1", "wall"} <= set(dom2.groups), dom2.groups

print("\nKörper – Windkanal in +X mit Boden")
p3 = os.path.join(SAMPLES, "koerper.step")
geo3 = geom.load_cad(p3)
st3 = Study(AERO)
st3.flow.ground = "fixed"
top = max(geo3.faces, key=lambda f: gmsh.model.occ.getCenterOfMass(2, f)[2])
st3.bcs = [BC("slip_wall", faces=[top])]
dom3 = domain.build(p3, st3, os.path.join(WORK, "aero"))
print(" ", dom3.summary())
L = 120.0
check("Stirnfläche [mm²] = 50·40 − (4−π)·8²", dom3.ref_area, 50 * 40 - (4 - math.pi) * 64)
box = (3 * L + 120 + 8 * L) * (50 + 6 * L) * (40 + 3 * L)     # Boden bei z = 10 (Unterseite), oben 3 L über z = 50
check("Kanallänge [mm]", dom3.bbox[3] - dom3.bbox[0], 3 * L + 120 + 8 * L)
check("Bodenhöhe [mm]", dom3.bbox[2], 10.0)
for g in ("inlet", "outlet", "far", "ground", "wall", "slip_wall_0"):
    assert g in dom3.groups, (g, dom3.groups.keys())
assert len(dom3.groups["far"]) == 3, dom3.groups["far"]        # zwei Seiten + oben
assert dom3.face_origin.get(dom3.groups["slip_wall_0"][0]) == top
check("Fluidvolumen = Kanal − Körper [mm³]", dom3.volume + geo3.volume_size[geo3.volumes[0]], box)

print("\nKörper – Windkanal in −Y ohne Boden")
st4 = Study(AERO)
st4.flow.direction = "-Y"
dom4 = domain.build(p3, st4, os.path.join(WORK, "aero_y"))
check("Stirnfläche quer zu Y [mm²] = 120·40 − (4−π)·8²", dom4.ref_area, 120 * 40 - (4 - math.pi) * 64)
check("Einlass bei y = 50 + 3 L", dom4.bbox[4], 50 + 3 * L)
check("Auslass bei y = −8 L", dom4.bbox[1], -8 * L)
assert "ground" not in dom4.groups

print()
print("ALLE GEBIETSTESTS BESTANDEN" if not fails else f"FEHLER: {fails}")
sys.exit(1 if fails else 0)
