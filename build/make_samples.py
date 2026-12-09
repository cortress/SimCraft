"""Erzeugt Beispielteile in samples/ (mit gmsh/OpenCASCADE).

winkel_verschraubt.step:
  Fuss  C: 100 x 50 x 18 mm (z = -20 .. -2), zwei Bohrungen D9
  Platte A: 100 x 50 x 8 mm (z = 0 .. 8), zwei Bohrungen D9 (2 mm Spalt zum Fuss)
  Rippe B: 8 x 50 x 60 mm, auf A aufgesetzt (Kontaktflaeche -> Schweissnaht)
"""
import os
import sys

import gmsh

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "samples", "winkel_verschraubt.step")
gmsh.initialize(interruptible=False)
gmsh.option.setNumber("General.Terminal", 0)
occ = gmsh.model.occ
gmsh.model.add("winkel")
foot = occ.addBox(0, 0, -20, 100, 50, 18)
plate = occ.addBox(0, 0, 0, 100, 50, 8)
rib = occ.addBox(46, 0, 8, 8, 50, 60)
holes = [occ.addCylinder(x, 25, -25, 0, 0, 40, 4.5) for x in (20, 80)]
foot_cut, _ = occ.cut([(3, foot)], [(3, h) for h in holes], removeTool=False)
plate_cut, _ = occ.cut([(3, plate)], [(3, h) for h in holes])
occ.fragment(plate_cut, [(3, rib)])
occ.synchronize()
gmsh.write(out)
print("geschrieben:", os.path.abspath(out), [t for _, t in gmsh.model.getEntities(3)])
gmsh.finalize()
sys.exit(0)
