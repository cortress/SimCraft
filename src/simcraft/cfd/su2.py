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


def read_cfg(path: str) -> dict:
    """Liest eine SU2-Konfiguration als Rohtext-Werte (Klammerlisten bleiben Text)."""
    out = {}
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            ln = ln.split("%", 1)[0].strip()
            if "=" in ln:
                k, v = ln.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def run(case_dir: str, cfg: str = "case.cfg", threads: int | None = None, log=print, stop=None,
        on_history=None, history="history.csv") -> int:
    """Startet SU2_CFD im Fallordner, gibt die Ausgabe zeilenweise an `log`. `stop()` -> True bricht ab.

    `on_history(zeile: dict)` bekommt jede neue Zeile der Verlaufsdatei. SU2 schreibt history.csv je Iteration,
    die Bildschirmausgabe in eine Pipe dagegen blockweise gepuffert (~60 Iterationen) – Fortschritt und Abbruch
    laufen deshalb über die Datei (Abfrage alle 0,25 s), die Ausgabe in einem eigenen Thread ins Protokoll."""
    import threading
    import time as _time
    # Vorgabe: physische Kerne (= logische/2). Gemessen: 16 logische Threads langsamer als 8
    threads = threads or max(1, (os.cpu_count() or 2) // 2)
    cmd = [su2_exe(), "-t", str(threads), cfg]
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    hist_path = os.path.join(case_dir, history)
    if on_history and os.path.exists(hist_path):
        os.remove(hist_path)
    with open(os.path.join(case_dir, "su2.log"), "w", encoding="utf-8", errors="replace") as lf:
        p = subprocess.Popen(cmd, cwd=case_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, errors="replace", creationflags=flags)

        def drain():
            for line in p.stdout:
                lf.write(line)
                if log:
                    log(line.rstrip())
        t = threading.Thread(target=drain, daemon=True)
        t.start()
        head, pos, buf = None, 0, ""
        while True:
            done = p.poll() is not None
            if stop and stop():
                p.kill()
                break
            if on_history and os.path.exists(hist_path):
                try:
                    with open(hist_path, encoding="ascii", errors="replace") as hf:
                        hf.seek(pos)
                        chunk = hf.read()
                        pos = hf.tell()
                except OSError:
                    chunk = ""
                buf += chunk
                *lines, buf = buf.split("\n")
                for ln in lines:
                    cells = [c.strip().strip('"').strip() for c in ln.split(",")]
                    if head is None:
                        head = cells
                        continue
                    try:
                        on_history(dict(zip(head, map(float, cells))))
                    except ValueError:
                        pass
            if done:
                break
            _time.sleep(0.25)
        rc = p.wait()
        t.join(timeout=5)
    return rc


def read_csv(path: str) -> dict[str, np.ndarray]:
    """Liest SU2-CSV (Restart oder history) in Spalten; Namen ohne Anführungszeichen/Leerzeichen."""
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    head = [h.strip().strip('"').strip() for h in rows[0]]
    good = []
    for r in rows[1:]:                    # nach Abbruch kann die letzte Zeile unvollständig sein
        if len(r) != len(head):
            continue
        try:
            good.append([float(x) for x in r])
        except ValueError:
            continue
    data = np.array(good, dtype=float).reshape(-1, len(head))
    return {h: data[:, i] for i, h in enumerate(head)}


def read_markers(mesh_path: str) -> dict[str, np.ndarray]:
    """Randelemente je Marker aus einer .su2-Datei: (n, 3) Dreiecke in 3D bzw. (n, 2) Linien in 2D,
    0-basierte Punktnummern (= PointID der Restart-Datei). Vierecke werden in zwei Dreiecke geteilt."""
    out: dict[str, list] = {}
    with open(mesh_path) as f:
        name, left = None, 0
        for ln in f:
            if left:
                v = ln.split()
                typ = int(v[0])
                if typ == 5:                      # Dreieck
                    out[name].append([int(v[1]), int(v[2]), int(v[3])])
                elif typ == 9:                    # Viereck
                    a, b, c, d = map(int, v[1:5])
                    out[name] += [[a, b, c], [a, c, d]]
                elif typ == 3:                    # Linie (2D)
                    out[name].append([int(v[1]), int(v[2])])
                left -= 1
            elif ln.startswith("MARKER_TAG="):
                name = ln.split("=", 1)[1].strip()
                out[name] = []
            elif ln.startswith("MARKER_ELEMS="):
                left = int(ln.split("=", 1)[1])
    return {k: np.array(v, dtype=np.int64) for k, v in out.items()}


def flow_rate(restart: dict, elems: np.ndarray) -> float:
    """Volumenstrom [m³/s] (2D: je m Tiefe) durch einen Rand, lineare Interpolation der Knotenwerte.
    Normalen werden auf die mittlere Randnormale ausgerichtet; Ergebnis als Betrag."""
    order = np.argsort(restart["PointID"].astype(np.int64))
    P = np.c_[restart["x"], restart["y"], restart.get("z", np.zeros_like(restart["x"]))][order]
    U = np.c_[restart["Velocity_x"], restart["Velocity_y"],
              restart.get("Velocity_z", np.zeros_like(restart["x"]))][order]
    if elems.shape[1] == 3:
        a, b, c = P[elems[:, 0]], P[elems[:, 1]], P[elems[:, 2]]
        n = 0.5 * np.cross(b - a, c - a)                       # Flächennormale × Fläche
        um = (U[elems[:, 0]] + U[elems[:, 1]] + U[elems[:, 2]]) / 3
    else:
        a, b = P[elems[:, 0]], P[elems[:, 1]]
        t = b - a
        n = np.c_[t[:, 1], -t[:, 0], np.zeros(len(t))]          # Länge × Normale (2D)
        um = (U[elems[:, 0]] + U[elems[:, 1]]) / 2
    ref = n.sum(axis=0)
    if np.linalg.norm(ref) > 0:
        n = np.where((n @ ref)[:, None] < 0, -n, n)
    return float(abs(np.einsum("ij,ij->", n, um)))


def regulate_inflow(case_dir: str, cfg: dict, targets: dict[str, float], threads=None, log=print,
                    tol=0.005, rounds=5, stop=None, on_history=None) -> dict[str, tuple[float, float]]:
    """Rechnet so lange mit Restart weiter, bis jeder Einlass seinen Soll-Volumenstrom [m³/s] auf `tol` trifft.

    Grund (Phase 0): SU2 speichert Werte an Knoten; die Knoten am Rand Einlass/Wand haften, eine reine
    Geschwindigkeitsvorgabe verliert daher einen Randring (Rohr: 5–8 % des Durchflusses). Der inkompressible
    Löser kennt keinen Massenstrom-Einlass. Lösung: Geschwindigkeit je Einlass mit Q_soll/Q_ist skalieren.
    cfg["MARKER_INLET"] = (name, T, |v|, nx, ny, nz, name2, ...). Rückgabe: Einlass -> (Q_ist, |v|).
    """
    mk = read_markers(os.path.join(case_dir, cfg.get("MESH_FILENAME", "mesh.su2")))
    inl = list(cfg["MARKER_INLET"])
    res = {}
    for r in range(rounds):
        write_cfg(os.path.join(case_dir, "case.cfg"), cfg)
        rc = run(case_dir, threads=threads, log=log, stop=stop, on_history=on_history)
        if stop and stop():
            break
        if rc != 0:
            raise RuntimeError(f"SU2 Fehlercode {rc} (siehe su2.log)")
        rs = read_csv(os.path.join(case_dir, cfg.get("RESTART_FILENAME", "restart.csv")))
        with open(os.path.join(case_dir, "su2.log"), encoding="utf-8", errors="replace") as lf:
            if "All convergence criteria satisfied" not in lf.read():
                # nicht auskonvergiert: Durchfluss-Messung unsicher, Nachregeln schaukelt auf (Rohrbogen SST)
                if log:
                    log("Volumenstrom-Regelung: Rechnung nicht konvergiert – keine weitere Runde.")
                return res
        worst = 0.0
        for i in range(0, len(inl), 6):
            name = inl[i]
            if name not in targets:
                continue
            q = flow_rate(rs, mk[name])
            res[name] = (q, float(inl[i + 2]))
            ratio = targets[name] / q if q > 0 else 1.0
            if not 0.7 <= ratio <= 1.4:
                # Feld nicht auskonvergiert (Messung unbrauchbar): nicht nachregeln, sonst schaukelt es sich auf
                if log:
                    log(f"Volumenstrom-Regelung: Messwert {name} unplausibel (Faktor {ratio:.2f}), keine Korrektur.")
                return res
            worst = max(worst, abs(ratio - 1))
            inl[i + 2] = float(inl[i + 2]) * ratio
        if log:
            log(f"Volumenstrom-Regelung Runde {r + 1}: größte Abweichung {100 * worst:.2f} %")
        if worst <= tol:
            break
        cfg = dict(cfg, MARKER_INLET=tuple(inl), RESTART_SOL=True, READ_BINARY_RESTART=False,
                   SOLUTION_FILENAME=cfg.get("RESTART_FILENAME", "restart.csv"))
        if r == 0:
            # Folgerunden starten aus der fast fertigen Lösung. Ein relatives Kriterium (REL_RMS_*) zählt ab dem
            # Neustart und verlangt dann noch einmal volle Größenordnungen -> jede Runde liefe bis ITER (Rohrbogen
            # SST: 5 × 2000). Daher: absolutes Ziel = in Runde 1 erreichtes Residuum, Iterationen begrenzt.
            try:
                reached = float(read_csv(os.path.join(case_dir, "history.csv"))["rms[P]"][-1])
                cfg.update({"CONV_FIELD": "RMS_PRESSURE", "CONV_RESIDUAL_MINVAL": reached, "CONV_STARTITER": 10})
            except (OSError, KeyError, IndexError, ValueError):
                pass
            cfg["ITER"] = max(200, int(cfg.get("ITER", 2000)) // 4)
    return res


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
        "LINEAR_SOLVER_PREC": "LU_SGS",       # gemessen: 1,4x schneller als ILU, gleiches Ergebnis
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
