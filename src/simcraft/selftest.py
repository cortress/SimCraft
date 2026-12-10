"""Selbsttest der installierten (portablen) Version: rechnet einen Kragbalken
statisch, modal und thermisch und vergleicht mit Handrechnungen."""
from __future__ import annotations

import os
import time

import numpy as np


def run(out_path: str) -> bool:
    lines = []
    ok = True

    def log(s):
        lines.append(s)

    try:
        from . import geometry as g
        from .model import Study, BC, STATIC, MODAL, THERMAL
        from .solver import FEModel, solve, warmup
        t = time.perf_counter()
        warmup()
        log(f"Kernel bereit: {time.perf_counter() - t:.1f} s, {os.cpu_count()} Threads")
        L, B, H, E, nu = 100.0, 10.0, 20.0, 210000.0, 0.3
        g.make_box(L, B, H)
        m = g.generate_mesh(3.0)
        fe = FEModel(m, log=lambda s: None)
        fx = lambda ax, v: [f for f, tr in m.face_tris.items() if np.allclose(m.nodes[tr.ravel(), ax], v)]
        x0, x1 = fx(0, 0.0), fx(0, L)

        def chk(name, got, ref, tol):
            nonlocal ok
            e = abs(got - ref) / abs(ref)
            ok &= e <= tol
            log(f"[{'OK' if e <= tol else 'FEHLER'}] {name}: {got:.6g} (Soll {ref:.6g}, {100 * e:.2f} %)")

        st = Study(STATIC)
        st.bcs = [BC("fixed", faces=x0), BC("force", faces=x1, fz=-100.0)]
        r = solve(fe, st)
        I = B * H ** 3 / 12
        G = E / (2 * (1 + nu))
        chk("Durchbiegung", -r.fields["Verschiebung Z"][np.isclose(m.nodes[:, 0], L)].mean(),
            100 * L ** 3 / (3 * E * I) + 100 * L / (5 / 6 * G * B * H), 0.02)
        st = Study(MODAL, n_modes=3)
        st.bcs = [BC("fixed", faces=x0)]
        r = solve(fe, st)
        chk("1. Eigenfrequenz", r.frequencies[0],
            1.875104 ** 2 / (2 * np.pi) * np.sqrt(E * (H * B ** 3 / 12) / (7.85e-9 * B * H * L ** 4)), 0.02)
        st = Study(THERMAL)
        st.bcs = [BC("temperature", faces=x0, value=100.0), BC("temperature", faces=x1, value=0.0)]
        r = solve(fe, st)
        chk("Temperatur Mitte", r.fields["Temperatur"][np.isclose(m.nodes[:, 0], L / 2)].mean(), 50.0, 1e-4)

        # STL-Import: Zylinder Ø40 × 100 wie aus einem CAD-Export (Deckel als Fächer aus Splitterdreiecken)
        import tempfile
        n, R, Hc = 200, 20.0, 100.0
        a = np.linspace(0, 2 * np.pi, n, endpoint=False)
        ring = np.c_[R * np.cos(a), R * np.sin(a)]
        P = np.vstack([np.c_[ring, np.zeros(n)], np.c_[ring, np.full(n, Hc)]])
        i = np.arange(n)
        j = (i + 1) % n
        tri = [np.c_[i, j + n, j], np.c_[i, i + n, j + n]]                          # Mantel
        k = np.arange(1, n - 1)
        tri += [np.c_[np.zeros_like(k), k + 1, k], np.c_[np.full_like(k, n), k + n, k + 1 + n]]   # Deckel-Fächer
        stl = os.path.join(tempfile.mkdtemp(prefix="simcraft_selftest_"), "zylinder.stl")
        g._write_stl(stl, P, np.vstack(tri))
        geo = g.load_cad(stl)
        m = g.generate_mesh(5.0)
        log(f"STL: {len(geo.faces)} Flächen, {m.n_elements} Tet10")
        fe = FEModel(m, log=lambda s: None)
        fz = lambda v: [f for f, tr in m.face_tris.items() if np.allclose(m.nodes[tr.ravel(), 2], v)]
        st = Study(STATIC)
        st.bcs = [BC("fixed", faces=fz(0.0)), BC("force", faces=fz(Hc), fz=-1000.0)]
        r = solve(fe, st)
        A = 0.5 * n * R ** 2 * np.sin(2 * np.pi / n)                                 # Fläche des n-Ecks
        chk("STL-Zylinder Stauchung", -r.fields["Verschiebung Z"][np.isclose(m.nodes[:, 2], Hc)].mean(),
            1000 * Hc / (E * A), 0.02)
        log(f"Gesamtzeit: {time.perf_counter() - t:.1f} s")
    except Exception as ex:  # noqa: BLE001
        import traceback
        ok = False
        log("FEHLER: " + "".join(traceback.format_exception(ex)))
    log("SELBSTTEST BESTANDEN" if ok else "SELBSTTEST FEHLGESCHLAGEN")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return ok
