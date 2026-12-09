"""Anbindung an den Strömungslöser SU2 (https://su2code.github.io, LGPL 2.1).

SU2 läuft als eigenes Programm (`SU2_CFD.exe`, OpenMP-Build: mehrere Threads ohne MPI). SimCraft schreibt
Netz (.su2 aus gmsh) und Konfiguration (.cfg) in einen Fallordner, startet den Löser und liest die Ergebnisse
(Restart-CSV mit Knotenwerten, history.csv mit Residuen und Kräften) wieder ein.
Einheiten in SU2: SI (m, kg, s, Pa).
"""
from __future__ import annotations

import csv
import os
import subprocess
import sys

import numpy as np


def su2_dir() -> str:
    """Ordner mit SU2_CFD.exe: neben der EXE (su2\\) oder im Quellbaum unter _tools\\su2."""
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), "su2")
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    return os.path.join(root, "_tools", "su2")


def su2_exe() -> str:
    p = os.path.join(su2_dir(), "SU2_CFD.exe")
    if not os.path.isfile(p):
        raise FileNotFoundError(f"SU2 nicht gefunden: {p} (build\\setup.ps1 legt es an)")
    return p


def _fmt(v) -> str:
    if isinstance(v, bool):
        return "YES" if v else "NO"
    if isinstance(v, (tuple, list)):
        return "( " + ", ".join(_fmt(x) for x in v) + " )"
    if isinstance(v, float):
        return repr(v)
    return str(v)


def write_cfg(path: str, opts: dict):
    with open(path, "w", encoding="ascii") as f:
        for k, v in opts.items():
            f.write(f"{k}= {_fmt(v)}\n")


def run(case_dir: str, cfg: str = "case.cfg", threads: int | None = None, log=print, stop=None) -> int:
    """Startet SU2_CFD im Fallordner, gibt die Ausgabe zeilenweise an `log`. `stop()` -> True bricht ab."""
    threads = threads or os.cpu_count() or 1
    cmd = [su2_exe(), "-t", str(threads), cfg]
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with open(os.path.join(case_dir, "su2.log"), "w", encoding="utf-8", errors="replace") as lf:
        p = subprocess.Popen(cmd, cwd=case_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, errors="replace", creationflags=flags)
        for line in p.stdout:
            lf.write(line)
            if log:
                log(line.rstrip())
            if stop and stop():
                p.kill()
                break
        rc = p.wait()
    return rc


def read_csv(path: str) -> dict[str, np.ndarray]:
    """Liest SU2-CSV (Restart oder history) in Spalten; Namen ohne Anführungszeichen/Leerzeichen."""
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    head = [h.strip().strip('"').strip() for h in rows[0]]
    data = np.array([[float(x) for x in r] for r in rows[1:] if r], dtype=float)
    return {h: data[:, i] for i, h in enumerate(head)}


def last_history(case_dir: str) -> dict[str, float]:
    h = read_csv(os.path.join(case_dir, "history.csv"))
    return {k: float(v[-1]) for k, v in h.items()}


def inc_base(mesh="mesh.su2", rho=1.0, mu=1e-3, vel=(1.0, 0.0, 0.0), iters=3000, cfl=1000.0, conv_min=-11) -> dict:
    """Grundkonfiguration inkompressibel, laminar, stationär, 2. Ordnung."""
    return {
        "SOLVER": "INC_NAVIER_STOKES",
        "KIND_TURB_MODEL": "NONE",
        "MATH_PROBLEM": "DIRECT",
        "RESTART_SOL": False,
        "INC_NONDIM": "DIMENSIONAL",
        "INC_DENSITY_MODEL": "CONSTANT",
        "INC_DENSITY_INIT": rho,
        "INC_VELOCITY_INIT": tuple(vel),
        "INC_ENERGY_EQUATION": False,
        "VISCOSITY_MODEL": "CONSTANT_VISCOSITY",
        "MU_CONSTANT": mu,
        "NUM_METHOD_GRAD": "WEIGHTED_LEAST_SQUARES",
        "CFL_NUMBER": cfl,
        "CFL_ADAPT": False,
        "CONV_NUM_METHOD_FLOW": "FDS",
        "MUSCL_FLOW": True,
        "SLOPE_LIMITER_FLOW": "NONE",
        "TIME_DISCRE_FLOW": "EULER_IMPLICIT",
        "LINEAR_SOLVER": "FGMRES",
        "LINEAR_SOLVER_PREC": "ILU",
        "LINEAR_SOLVER_ERROR": 1e-4,          # genuegt bei CFL 1000 (gemessen: 3,5x schneller)
        "LINEAR_SOLVER_ITER": 10,
        "ITER": iters,
        "CONV_FIELD": "RMS_PRESSURE",
        "CONV_RESIDUAL_MINVAL": conv_min,
        "CONV_STARTITER": 10,
        "MESH_FILENAME": mesh,
        "MESH_FORMAT": "SU2",
        "OUTPUT_FILES": ("RESTART_ASCII", "PARAVIEW"),
        "RESTART_FILENAME": "restart.csv",
        "VOLUME_FILENAME": "flow",
        "CONV_FILENAME": "history",
        "TABULAR_FORMAT": "CSV",
        "OUTPUT_WRT_FREQ": 100000,
        "SCREEN_WRT_FREQ_INNER": 50,
        "SCREEN_OUTPUT": ("INNER_ITER", "RMS_PRESSURE", "RMS_VELOCITY-X", "RMS_VELOCITY-Y"),
    }
