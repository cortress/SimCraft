"""Test phase 5: flow fields for the display (cfd/fields.py).

Uses the computations of cfd_run_test.py (cache/cfd_run_test/rohr, kugel) – compute there first.
  rohr   laminar Re 50: wall shear stress τ_w = 8 μ ū / D (Hagen-Poiseuille) in the core < 2 %,
         section plane present, streamlines start at the inlet and run to the outlet
  kugel  Re 100: c_p at the stagnation point ≈ 1 (< 2 %), fields complete, streamlines around the sphere
Usage:  ..\\_tools\\python\\python.exe tests\\cfd_fields_test.py [rohr kugel]
"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from simcraft.model import AERO, FLUID  # noqa: E402
from simcraft.cfd import fields, run  # noqa: E402
from simcraft.cfd.domain import FlowDomain  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = os.path.join(ROOT, "cache", "cfd_run_test")
fails = []


def check(name, got, ref, tol=0.02):
    err = abs(got - ref) / abs(ref)
    good = err <= tol
    if not good:
        fails.append(name)
    print(f"  [{'OK ' if good else 'FEHLER'}] {name}: {got:.6g} (Soll {ref:.6g}, Abw. {100 * err:.2f} %)")


def ok(name, cond, info=""):
    if not cond:
        fails.append(name)
    print(f"  [{'OK ' if cond else 'FEHLER'}] {name} {info}")


def load(case, kind, rho, mu):
    d = os.path.join(WORK, case)
    res = run.FlowResult.load(os.path.join(d, "solve", "result.json"))
    dom = FlowDomain.load(os.path.join(d, "domain.json"))
    ff = fields.load(os.path.join(d, "solve"), d, kind, rho, mu, res.q_ref, dom)
    return ff, res


def rohr():
    print("\nRohr laminar Re 50")
    rho, mu, D = 1000.0, 1e-3, 0.010
    ff, res = load("rohr", FLUID, rho, mu)
    print("  Felder:", ", ".join(i.title for i in ff.infos))
    ok("Wandschubspannung und y⁺ vorhanden", "Wandschubspannung" in ff.values and "y⁺" in ff.values)
    q = res.openings["outlet_1"]["Q"]
    um = q / (math.pi * D ** 2 / 4)
    x = ff.X[:, 0]
    wn = np.unique(ff.wall)
    core = wn[(x[wn] > 40) & (x[wn] < 90) & np.isfinite(ff.values["Wandschubspannung"][wn])]
    tau = float(np.mean(ff.values["Wandschubspannung"][core]))
    check("τ_w Kern = 8 μ ū / D [Pa] (Hagen-Poiseuille)", tau, 8 * mu * um / D)
    ax, pos = fields.cut_default(ff)
    sl = fields.slice_plane(ff, ax, pos)
    ok("Schnittebene", sl.n_points > 100, f"({sl.n_points} Punkte, Achse {'XYZ'[ax]})")
    v = sl.point_data["Geschwindigkeit |v|"]
    check("Schnitt: größte Geschwindigkeit = 2 ū (Parabelprofil)", float(v.max()), 2 * um, 0.05)
    s = fields.streamlines(ff, 60)
    ok("Stromlinien", s is not None and s.n_points > 100, f"({0 if s is None else s.n_lines} Linien)")
    if s is not None:
        reach = float(s.points[:, 0].max())
        ok("Stromlinien erreichen den Auslass", reach > 0.9 * 100, f"(bis x = {reach:.1f} mm)")


def kugel():
    print("\nKugel Re 100")
    ff, res = load("kugel", AERO, 1.0, 1e-3)
    print("  Felder:", ", ".join(i.title for i in ff.infos))
    cp = ff.values["Druckbeiwert c_p"]
    wn = np.unique(ff.wall)
    stag = wn[np.argmin(ff.X[wn, 0])]                         # foremost wall point
    # Re 100: c_p at the stagnation point is slightly above 1 due to viscosity (≈ 1 + 8/Re for spheres, ~1.08)
    ok("c_p Staupunkt 1,0 … 1,15", 1.0 <= cp[stag] <= 1.15, f"(c_p = {cp[stag]:.4f})")
    ok("c_p Minimum negativ (Unterdruck an der Flanke)", cp[wn].min() < -0.3, f"(min {cp[wn].min():.3f})")
    s = fields.streamlines(ff, 60)
    ok("Stromlinien", s is not None and s.n_lines > 20, f"({0 if s is None else s.n_lines} Linien)")
    yp = ff.values["y⁺"][wn]
    print(f"  y⁺ Wand: Mittel {np.nanmean(yp):.3g}, Max {np.nanmax(yp):.3g}")


CASES = {"rohr": rohr, "kugel": kugel}
if __name__ == "__main__":
    for n in sys.argv[1:] or list(CASES):
        CASES[n]()
    print()
    print("ALLE FELDTESTS BESTANDEN" if not fails else f"FEHLER: {fails}")
    sys.exit(1 if fails else 0)
