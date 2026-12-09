"""Erzeugt Beispielteile für Strömungsstudien in samples/ (gmsh/OpenCASCADE).

rohrbogen.step:  Rohr Außen-D 24 / Innen-D 20 mm (Wand 2 mm): 60 mm gerade in +X, 90°-Bogen (R 40 mm) nach +Y,
                 60 mm gerade in +Y. Öffnungen: Ringflächen bei x = 0 (Einlass) und am Ende (Auslass).
koerper.step:    abgerundeter Quader 120 × 50 × 40 mm (Kantenradius 8 mm), Unterseite z = 10 mm (Bodenfreiheit).
"""
import math
import os

import gmsh

here = os.path.dirname(os.path.abspath(__file__))
samples = os.path.join(here, "..", "samples")
gmsh.initialize(interruptible=False)
gmsh.option.setNumber("General.Terminal", 0)
occ = gmsh.model.occ

# --- Rohrbogen
gmsh.model.add("rohrbogen")
Ro, Ri, R, L1, L2 = 12.0, 10.0, 40.0, 60.0, 60.0
p0 = occ.addPoint(0, 0, 0)
p1 = occ.addPoint(L1, 0, 0)
pc = occ.addPoint(L1, R, 0)
p2 = occ.addPoint(L1 + R, R, 0)
p3 = occ.addPoint(L1 + R, R + L2, 0)
wire = occ.addWire([occ.addLine(p0, p1), occ.addCircleArc(p1, pc, p2), occ.addLine(p2, p3)])
outer = occ.addDisk(0, 0, 0, Ro, Ro, zAxis=[1, 0, 0], xAxis=[0, 1, 0])
inner = occ.addDisk(0, 0, 0, Ri, Ri, zAxis=[1, 0, 0], xAxis=[0, 1, 0])
ring, _ = occ.cut([(2, outer)], [(2, inner)])
occ.addPipe(ring, wire, "DiscreteTrihedron")
occ.remove(ring, recursive=True)
occ.synchronize()
gmsh.write(os.path.join(samples, "rohrbogen.step"))
v = gmsh.model.getEntities(3)
print("rohrbogen.step:", v, "Volumen", sum(occ.getMass(3, t) for _, t in v),
      "Soll", math.pi * (Ro ** 2 - Ri ** 2) * (L1 + L2 + math.pi / 2 * R))

# --- abgerundeter Körper
gmsh.model.add("koerper")
b = occ.addBox(0, 0, 10, 120, 50, 40)
occ.synchronize()
edges = [t for _, t in gmsh.model.getEntities(1)]
occ.fillet([b], edges, [8.0])
occ.synchronize()
gmsh.write(os.path.join(samples, "koerper.step"))
print("koerper.step:", gmsh.model.getEntities(3), "Flächen", len(gmsh.model.getEntities(2)))
gmsh.finalize()
