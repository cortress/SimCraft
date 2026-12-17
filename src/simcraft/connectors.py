"""Connectors: bolts (M2-M20, ISO 898-1 / ISO 3506) and
welds (EN 1993-1-8 / EN 1999-1-1, simplified method).

Bolts are modelled as a spring between two face groups
(head/nut side or hole walls). The coupling to the faces is
distributing (RBE3-like, translation only): the bolt acts on the
area-weighted mean of the face displacements.
"""
from __future__ import annotations

import math

import numpy as np

# thread: d [mm], pitch P [mm], stress cross-section As [mm^2], head Ø dk (ISO 4762)
THREADS = {
    "M2":   (2.0, 0.40, 2.07, 3.8),
    "M2.5": (2.5, 0.45, 3.39, 4.5),
    "M3":   (3.0, 0.50, 5.03, 5.5),
    "M4":   (4.0, 0.70, 8.78, 7.0),
    "M5":   (5.0, 0.80, 14.2, 8.5),
    "M6":   (6.0, 1.00, 20.1, 10.0),
    "M8":   (8.0, 1.25, 36.6, 13.0),
    "M10":  (10.0, 1.50, 58.0, 16.0),
    "M12":  (12.0, 1.75, 84.3, 18.0),
    "M14":  (14.0, 2.00, 115.0, 21.0),
    "M16":  (16.0, 2.00, 157.0, 24.0),
    "M18":  (18.0, 2.50, 192.0, 27.0),
    "M20":  (20.0, 2.50, 245.0, 30.0),
}

# property class: (Rm, Rp0.2 [MPa], E [MPa]); 8.8 above M16 with higher values
GRADES = {
    "4.6":   (400.0, 240.0, 210000.0),
    "5.6":   (500.0, 300.0, 210000.0),
    "8.8":   (800.0, 640.0, 210000.0),
    "10.9":  (1040.0, 940.0, 210000.0),
    "12.9":  (1220.0, 1100.0, 210000.0),
    "A2-70": (700.0, 450.0, 200000.0),
    "A4-80": (800.0, 600.0, 200000.0),
}
DEFAULT_SIZE, DEFAULT_GRADE = "M8", "8.8"
PRELOAD_FACTOR = 0.7     # assembly preload ~ 0.7 * Rp0.2 * As (close to the ISO 898-1 proof load)


def bolt_props(size: str, grade: str) -> dict:
    d, P, As, dk = THREADS[size]
    Rm, Rp, E = GRADES[grade]
    if grade == "8.8" and d > 16:
        Rm, Rp = 830.0, 660.0
    return {"d": d, "P": P, "As": As, "dk": dk, "Rm": Rm, "Rp": Rp, "E": E}


def default_preload(size: str, grade: str) -> float:
    b = bolt_props(size, grade)
    return PRELOAD_FACTOR * b["Rp"] * b["As"]


def bolt_stiffness(size: str, grade: str, L: float) -> tuple[float, float]:
    """Axial and transverse stiffness [N/mm] of a bolt shank fixed at both
    ends with clamping length L (bending + shear in series)."""
    b = bolt_props(size, grade)
    E, As = b["E"], b["As"]
    L = max(L, b["d"])
    G = E / (2 * 1.3)
    ds = math.sqrt(4 * As / math.pi)
    I = math.pi * ds ** 4 / 64
    k_ax = E * As / L
    k_bend = 12 * E * I / L ** 3
    k_shear = 0.9 * G * As / L
    k_q = 1.0 / (1.0 / k_bend + 1.0 / k_shear)
    return k_ax, k_q


# ------------------------------------------------------------- welds
# base material: (fy, fu, beta_w) - aluminium: f_w of the filler metal (5356), beta = 1
WELD_METALS = {
    "S235":            (235.0, 360.0, 0.80),
    "S275":            (275.0, 430.0, 0.85),
    "S355":            (355.0, 490.0, 0.90),
    "S460":            (460.0, 540.0, 1.00),
    "Edelstahl 1.4301": (230.0, 540.0, 1.00),
    "Aluminium 6082-T6": (125.0, 210.0, 1.00),   # fy = HAZ value
}
WELD_TYPES = {"fillet": "Kehlnaht", "butt": "Stumpfnaht (durchgeschweißt)"}
GAMMA_M0, GAMMA_M2 = 1.0, 1.25


def weld_strength(metal: str, weld_type: str) -> tuple[float, str]:
    """Design strength [MPa] for the equivalent stress, and text."""
    fy, fu, bw = WELD_METALS[metal]
    if weld_type == "butt":
        return fy / GAMMA_M0, f"f_y/γM0 = {fy / GAMMA_M0:.0f} MPa"
    f = fu / (math.sqrt(3) * bw * GAMMA_M2)
    return f, f"f_vw,d = f_u/(√3·β_w·γM2) = {f:.0f} MPa"


# ------------------------------------------------------- geometry helpers
def faces_centroid(mesh, faces):
    """Area centroid and sum of the normals (corners of the Tri6)."""
    tris = [mesh.face_tris[f] for f in faces if f in mesh.face_tris]
    if not tris:
        return None, None
    t = np.vstack(tris)
    p0, p1, p2 = (mesh.nodes[t[:, i]] for i in range(3))
    cr = np.cross(p1 - p0, p2 - p0)
    a = 0.5 * np.linalg.norm(cr, axis=1)
    c = ((p0 + p1 + p2) / 3 * a[:, None]).sum(0) / max(a.sum(), 1e-30)
    return c, 0.5 * cr.sum(0)


def perimeter_segments(nodes, tris6):
    """Boundary edges of a Tri6 face group: (midpoint, length, polyline)."""
    E = [(0, 1, 3), (1, 2, 4), (2, 0, 5)]
    a = np.concatenate([tris6[:, i] for i, _, _ in E])
    b = np.concatenate([tris6[:, j] for _, j, _ in E])
    m = np.concatenate([tris6[:, k] for _, _, k in E])
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    key = lo.astype(np.int64) * (nodes.shape[0] + 1) + hi
    _, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    sel = cnt[inv] == 1
    A, B, M = nodes[a[sel]], nodes[b[sel]], nodes[m[sel]]
    length = np.linalg.norm(M - A, axis=1) + np.linalg.norm(B - M, axis=1)
    return M, length, np.stack([A, M, B], axis=1)