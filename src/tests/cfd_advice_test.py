"""Test recommendations (cfd/advice.py) and nozzle key figures (run.FlowResult) – without meshing and solving.

Synthetic domains and results: missing inlet/outlet, discharge into open space, turbulent constriction, wall layers
by y⁺, convergence, mass balance, fit gap, Mach warning, apply; ζ at the narrowest opening, K-factor.
Usage:  ..\\_tools\\python\\python.exe tests\\cfd_advice_test.py
"""
from __future__ import annotations

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from simcraft.model import Study, BC, FLUID, AERO  # noqa: E402
from simcraft.fluids import FLUID_LIB  # noqa: E402
from simcraft.cfd import advice  # noqa: E402
from simcraft.cfd.domain import FlowDomain  # noqa: E402
from simcraft.cfd.mesh import FlowMesh  # noqa: E402
from simcraft.cfd.run import FlowResult  # noqa: E402

fails = []


def ok(name, cond, info=""):
    if not cond:
        fails.append(name)
    print(f"  [{'OK ' if cond else 'FEHLER'}] {name} {info}")


def titles(lst):
    return [a.title for a in lst]


WATER = [f for k, f in FLUID_LIB.items() if k.startswith("Wasser")][0]


def fluid_study(outlet=True, q=10.0):
    st = Study(FLUID)
    st.flow.fluid = WATER
    st.bcs = [BC("inlet", faces=[1], value=q, flow_spec="volume")]
    if outlet:
        st.bcs.append(BC("outlet", faces=[2]))
    return st


def dom_pipe(d_in=20.0, d_out=20.0, free=False):
    a_in, a_out = math.pi * d_in ** 2 / 4, math.pi * d_out ** 2 / 4
    areas = {"inlet_0": a_in, "wall": 1e4}
    groups = {"inlet_0": [1], "wall": [3, 4, 5]}
    if free:
        areas["outlet_free"], groups["outlet_free"] = 1e5, [9]
    else:
        areas["outlet_1"], groups["outlet_1"] = a_out, [2]
    return FlowDomain(FLUID, "x.brep", groups, bbox=(0, 0, 0, 100, 30, 30), body_bbox=(0, 0, 0, 100, 30, 30),
                      ref_length=100.0, areas=areas, free_outlet=free)


print("\nAufbau")
st = Study(FLUID)
r = advice.recommend(st)
ok("Einlass fehlt -> Warnung", "Einlass fehlt" in titles(r))
st = fluid_study(outlet=False)
r = advice.recommend(st)
a = [x for x in r if x.title == "Kein Auslass gewählt"]
ok("kein Auslass -> Austritt ins Freie vorgeschlagen", a and a[0].apply == {"free_outlet": True})
done = advice.apply(st, r)
ok("Übernehmen setzt free_outlet", st.flow.free_outlet and any("Austritt ins Freie" in d for d in done), str(done))
st.flow.domain = "solid"
ok("Austritt ins Freie + Bauteil=Fluidkörper -> Warnung",
   any(x.level == "warn" and x.apply.get("domain") == "cavity" for x in advice.recommend(st)))

print("\nKennzahlen aus dem Gebiet")
st = fluid_study()
st.flow.turbulence = "laminar"
r = advice.recommend(st, dom_pipe())
ok("laminar bei Re ≈ 10 600 -> Warnung + auto", any(x.apply.get("turbulence") == "auto" for x in r), titles(r))
st = fluid_study(q=1.0)                      # Re at the inlet ≈ 1060, in the mouth Ø2: ≈ 10,600
r = advice.recommend(st, dom_pipe(20, 2))
ok("laminar am Einlass, turbulente Engstelle -> SST", any(x.apply.get("turbulence") == "sst" for x in r), titles(r))
ok("Verengung zum Auslass erkannt", "Verengung zum Auslass" in titles(r))
ok("starke Verengung -> Strahl ins Freie vorgeschlagen", any(x.apply.get("free_outlet") for x in r))
st = fluid_study()
st.flow.layers = False
r = advice.recommend(st, dom_pipe())
ok("turbulent ohne Schichten -> einschalten", any(x.apply.get("layers") is True for x in r))
st = fluid_study()
st.flow.iterations = 500
r = advice.recommend(st, dom_pipe())
ok("Iterationen turbulent ≥ 2000", any(x.apply.get("iterations") == 2000 for x in r))
st.flow.free_outlet = True
r = advice.recommend(st, dom_pipe(free=True))
ok("Iterationen Strahl ins Freie ≥ 3000", any(x.apply.get("iterations") == 3000 for x in r))

print("\nGas")
st = Study(AERO)
st.flow.velocity = 150.0
dom = FlowDomain(AERO, "x.brep", {}, ref_length=100.0)
r = advice.recommend(st, dom)
ok("Luft 150 m/s -> Mach-Warnung", any(x.level == "warn" and x.title.startswith("Mach") for x in r), titles(r))

print("\nSpalte")
st = fluid_study(outlet=False)
st.flow.free_outlet = True
dom = dom_pipe(free=True)
dom.face_gaps = {3: 0.5, 4: 0.09, 5: 12.0}
dom.gap_between = {4: [1, 2]}
dom.quiet_faces = []
st.flow.mesh_level = "coarse"
r = advice.recommend(st, dom, n_bodies=2)
eng = [x for x in r if x.title.startswith("Engstelle")]
ok("Engstelle 0,5 mm gemeldet (ohne Passungsspalt)", eng and "0,5 mm" in eng[0].text, eng[0].text if eng else "")
ok("Passungsspalt zwischen Teilen gemeldet", any("Körper 1 und 2" in x.text for x in r))
ok("Baugruppe gemeldet", any(x.title.startswith("Baugruppe") for x in r))
dom.quiet_faces = [3]
r = advice.recommend(st, dom, n_bodies=2)
ok("ruhige Fläche zählt nicht als Engstelle", not any("0,5 mm" in x.text for x in r if x.title.startswith("Engstelle")))

print("\nErgebnis")
st = fluid_study()
res = FlowResult(FLUID, ".", turbulent=True, iterations=2000, converged=False, U=0.53, rho=998.0, v_max=4.2,
                 y_plus=[3.0, 9.3], mass_error=0.05)
r = advice.recommend(st, dom_pipe(), FlowMesh("x", n_tets=10), res)
ok("nicht konvergiert -> mehr Iterationen", any(x.apply.get("iterations") == 3000 for x in r), titles(r))
ok("y⁺ 9,3 -> Schichten für v_max", any(x.apply.get("v_wall") == 4.2 for x in r))
ok("Massenbilanz 5 % -> feineres Netz", any(x.apply.get("mesh_level") == "fine" for x in r))
ok("Warnungen/Tipps vor Infos sortiert",
   [advice.LEVEL_ORDER[x.level] for x in r] == sorted(advice.LEVEL_ORDER[x.level] for x in r))
merged = advice.merged_apply(r)
ok("Übernehmen fasst zusammen", merged.get("v_wall") == 4.2 and merged.get("iterations") == 3000, str(merged))
res = FlowResult(FLUID, ".", turbulent=True, iterations=900, converged=True, U=0.53, rho=998.0, v_max=1.0,
                 y_plus=[0.5, 1.2], mass_error=0.003)
r = advice.recommend(st, dom_pipe(), None, res)
ok("plausible Rechnung -> ok", any(x.level == "ok" for x in r))

print("\nDüsenkennwerte")
q, rho = 10 / 60000, 998.0
a_in, a_out = math.pi * 0.01 ** 2, math.pi * 0.004 ** 2
res = FlowResult(FLUID, ".", U=q / a_in, rho=rho, q_ref=0.5 * rho * (q / a_in) ** 2, dp_total=453.0, dp=6018.0)
res.openings = {"inlet_0": {"kind": "inlet", "area": a_in, "Q": q, "p": 6018.0, "p_tot": 6158.0, "v": q / a_in},
                "outlet_1": {"kind": "outlet", "area": a_out, "Q": q, "p": 0.0, "p_tot": 5705.0, "v": q / a_out}}
ok("engste Öffnung = Auslass", res.narrowest and res.narrowest[0] == "outlet_1")
zn = 453.0 / (0.5 * rho * (q / a_out) ** 2)
ok("ζ engste Öffnung = Δp_tot / ½ρv_Mund²", abs(res.zeta_narrow - zn) < 1e-12, f"({res.zeta_narrow:.4f})")
ok("ohne Umgebungsraum keine Düsenkennwerte", res.nozzle() == {})
res.openings = {"inlet_0": res.openings["inlet_0"],
                "outlet_free": {"kind": "outlet", "area": 1.0, "Q": q, "p": 0.0, "p_tot": 0.0, "v": 1e-4}}
res.dp_total = 5600.0
nz = res.nozzle()
ok("K-Faktor = Q[l/min]/√(p[bar])", abs(nz["K"] - 10 / math.sqrt(0.06018)) < 1e-9, f"({nz['K']:.4f})")
vj = math.sqrt(2 * 5600 / rho)
ok("Strahl v = √(2Δp_tot/ρ), A_eff = Q/v", abs(nz["v_jet"] - vj) < 1e-12 and abs(nz["A_eff"] - q / vj) < 1e-15)
rows = dict(res.summary_rows())
ok("Tabelle: K-Faktor, Strahl, Umgebung", all(k in rows for k in ("K-Faktor", "Strahl", "Umgebung (Austritt)")))
ok("Umgebung zählt nicht als engste Öffnung", res.narrowest is None)

print()
print("ALLE EMPFEHLUNGSTESTS BESTANDEN" if not fails else f"FEHLER: {fails}")
sys.exit(1 if fails else 0)
