"""Rechenzeit-Messung SU2: gleiche Kugel (Re 100, ~73 k Knoten) mit verschiedenen Löser-Einstellungen.

Aufruf:  ..\\_tools\\python\\python.exe tests\\cfd_bench.py [variante ...]
Voraussetzung: cfd_validate.py kugel wurde einmal gerechnet (Netz in cache\\cfd_validate\\kugel_hs0.0125_hw0.04).
Ergebnis je Variante: Gesamtzeit, Iterationen, Zeit je Iteration, c_W.
"""
from __future__ import annotations

import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from simcraft.cfd import su2  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASE = os.path.join(ROOT, "cache", "cfd_validate", "kugel_hs0.0125_hw0.04")
OUT = os.path.join(ROOT, "cache", "cfd_bench")

CAUCHY = {"CONV_FIELD": "DRAG", "CONV_CAUCHY_ELEMS": 50, "CONV_CAUCHY_EPS": 1e-5, "CONV_STARTITER": 20}

VARIANTS = {
    "basis_t8": (8, {}),
    "t16": (16, {}),
    "t4": (4, {}),
    "lusgs": (8, {"LINEAR_SOLVER_PREC": "LU_SGS"}),
    "jacobi": (8, {"LINEAR_SOLVER_PREC": "JACOBI"}),
    "ilu_lin5": (8, {"LINEAR_SOLVER_ITER": 5}),
    "mg2": (8, {"MGLEVEL": 2, "MGCYCLE": "W_CYCLE"}),
    "mg3": (8, {"MGLEVEL": 3, "MGCYCLE": "W_CYCLE"}),
    "cfl1e4": (8, {"CFL_NUMBER": 1e4}),
    "cauchy": (8, CAUCHY),
    "cauchy_mg2": (8, {**CAUCHY, "MGLEVEL": 2, "MGCYCLE": "W_CYCLE"}),
    # relativer Residuenabfall (einheitenunabhängig) statt absolutem rms[P]
    "rel4_lusgs": (8, {"LINEAR_SOLVER_PREC": "LU_SGS", "CONV_FIELD": "REL_RMS_PRESSURE",
                       "CONV_RESIDUAL_MINVAL": -4, "HISTORY_OUTPUT": "( ITER, RMS_RES, REL_RMS_RES, AERO_COEFF )"}),
    "rel4_lusgs_t16": (16, {"LINEAR_SOLVER_PREC": "LU_SGS", "CONV_FIELD": "REL_RMS_PRESSURE",
                            "CONV_RESIDUAL_MINVAL": -4,
                            "HISTORY_OUTPUT": "( ITER, RMS_RES, REL_RMS_RES, AERO_COEFF )"}),
    "cauchy_lusgs": (8, {**CAUCHY, "LINEAR_SOLVER_PREC": "LU_SGS"}),
    "cauchy_lusgs_t16": (16, {**CAUCHY, "LINEAR_SOLVER_PREC": "LU_SGS"}),
}


def bench(name):
    threads, extra = VARIANTS[name]
    d = os.path.join(OUT, name)
    os.makedirs(d, exist_ok=True)
    shutil.copy(os.path.join(BASE, "mesh.su2"), d)
    cfg = su2.read_cfg(os.path.join(BASE, "case.cfg"))
    cfg.update({"OUTPUT_FILES": ("RESTART_ASCII",), "SCREEN_WRT_FREQ_INNER": 100})
    cfg.update(extra)
    su2.write_cfg(os.path.join(d, "case.cfg"), cfg)
    for f in ("history.csv",):
        if os.path.exists(os.path.join(d, f)):
            os.remove(os.path.join(d, f))
    t = time.time()
    rc = su2.run(d, threads=threads, log=None)
    dt = time.time() - t
    if rc != 0 or not os.path.exists(os.path.join(d, "history.csv")):
        print(f"{name:12s} FEHLER rc={rc}", flush=True)
        return
    h = su2.read_csv(os.path.join(d, "history.csv"))
    n = len(h["Inner_Iter"])
    print(f"{name:12s} t={threads:2d}  {dt:7.1f} s  {n:4d} It.  {dt / n * 1000:6.0f} ms/It.  "
          f"c_W={h['CD'][-1]:.5f}", flush=True)


if __name__ == "__main__":
    for v in sys.argv[1:] or list(VARIANTS):
        bench(v)
