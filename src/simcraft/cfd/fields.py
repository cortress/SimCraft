"""Flow result as fields for the display (phase 5).

Source: `…\\solve\\restart.csv` (nodal values from SU2 in m, order by PointID = mesh node) and
`mesh_view.npz` (nodes in mm, cells, boundary triangles per marker). Everything in mm for the 3D view, values in SI.

SimCraft computes wall shear stress and y⁺ itself from the prism layers: every wall node has exactly one neighbour in
the first layer in its prism (edge wall → layer 1). There u_wall = 0, so
τ_w = μ |u_t| / d  and  y⁺ = d · √(τ_w/ρ) / ν  (d = distance of the neighbour node to the wall). This is the value
SU2 also uses for the first cell, and exactly the quantity by which the layer design (y⁺ ≈ 1) is measured.
Wall nodes without layers (layers faded out) get NaN.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import numpy as np

from . import su2
from ..model import AERO

VTK = {"tets": 10, "prisms": 13, "pyramids": 14}


@dataclass
class FieldInfo:
    name: str
    unit: str
    where: str            # "vol" (section, streamlines), "wall" (part surface), "both"
    diverging: bool = False

    @property
    def title(self) -> str:
        return f"{self.name} [{self.unit}]" if self.unit else self.name

    @property
    def plot_title(self) -> str:
        """Title for the 3D view (the VTK font knows neither |, ⁺ nor ²)."""
        t = self.title.replace(" |v|", "").replace("⁺", "+").replace("²", "^2")
        return t


@dataclass
class FlowField:
    kind: str
    X: np.ndarray                                    # nodes [mm]
    values: dict = field(default_factory=dict)       # name -> nodal values (len N)
    infos: list = field(default_factory=list)        # FieldInfo in Anzeigereihenfolge
    U: np.ndarray | None = None                      # velocity [m/s] (N, 3)
    wall: np.ndarray | None = None                   # wall triangles (part)
    openings: dict = field(default_factory=dict)     # marker -> triangles (inlet_*, outlet_*, inlet …)
    cells: dict = field(default_factory=dict)        # tets/prisms/pyramids -> node lists
    bbox: tuple = ()                                 # domain [mm]
    body_bbox: tuple = ()
    flow_axis: int = 0
    flow_sign: int = 1
    ref_length: float = 1.0
    _grid: object = None

    def info(self, name) -> FieldInfo | None:
        return next((i for i in self.infos if i.name == name), None)

    def grid(self):
        """Volume mesh (pyvista) with all fields and the vector "U"; built once, then cached."""
        if self._grid is None:
            import pyvista as pv
            cells, types = [], []
            for key, el in self.cells.items():
                if len(el):
                    cells.append(np.hstack([np.full((len(el), 1), el.shape[1]), el]).ravel())
                    types.append(np.full(len(el), VTK[key], np.uint8))
            g = pv.UnstructuredGrid(np.concatenate(cells), np.concatenate(types), self.X)
            for k, v in self.values.items():
                g.point_data[k] = v
            g.point_data["U"] = self.U
            self._grid = g
        return self._grid

    def stats(self, name, wall=False) -> tuple[float, float]:
        v = self.values[name]
        if wall and self.wall is not None and len(self.wall):
            v = v[np.unique(self.wall)]
        v = v[np.isfinite(v)]
        return (float(v.min()), float(v.max())) if len(v) else (0.0, 1.0)


def wall_shear(X_m: np.ndarray, U: np.ndarray, wall_nodes: np.ndarray, prisms: np.ndarray, mu: float, rho: float):
    """τ_w [Pa] and y⁺ per node (NaN off the wall / without layer). X_m in m."""
    n = len(X_m)
    tau = np.full(n, np.nan)
    yp = np.full(n, np.nan)
    if not len(prisms) or not len(wall_nodes):
        return tau, yp
    is_wall = np.zeros(n, bool)
    is_wall[wall_nodes] = True
    a = np.concatenate([prisms[:, i] for i in range(3)])            # underside
    b = np.concatenate([prisms[:, i + 3] for i in range(3)])        # opposite in the next layer
    w = np.concatenate([a, b])
    o = np.concatenate([b, a])
    keep = is_wall[w] & ~is_wall[o] & (w != o)
    w, o = w[keep], o[keep]
    if not len(w):
        return tau, yp
    w, first = np.unique(w, return_index=True)
    o = o[first]
    dv = X_m[o] - X_m[w]
    d = np.linalg.norm(dv, axis=1)
    ok = d > 0
    w, o, dv, d = w[ok], o[ok], dv[ok], d[ok]
    nrm = dv / d[:, None]

    def tangential(u):
        return u - (u * nrm).sum(axis=1)[:, None] * nrm
    ut1 = tangential(U[o])
    g = ut1 / d[:, None]                                       # 1st order: u_t / d
    # 2nd order with the node of the second layer (o2): u_t(y) ≈ a y + b y² through (d1, u1), (d2, u2)
    # -> du/dy(0) = (u1 d2² − u2 d1²) / (d1 d2 (d2 − d1)). Laminar pipe: 1st order 1.75 % too small.
    src = np.concatenate([a, b])
    dst = np.concatenate([b, a])
    pair = np.unique(np.c_[src, dst], axis=0)
    starts = np.searchsorted(pair[:, 0], o)
    ends = np.searchsorted(pair[:, 0], o, side="right")
    o2 = np.full(len(o), -1)
    for k in range(3):                                         # at most 2 partners per node in the stack
        j = starts + k
        valid = j < ends
        cand = np.where(valid, pair[np.minimum(j, len(pair) - 1), 1], -1)
        take = valid & (cand != w) & (o2 < 0) & (cand >= 0)
        take[take] &= ~is_wall[cand[take]]
        o2[take] = cand[take]
    has2 = o2 >= 0
    if has2.any():
        d1 = d[has2]
        d2 = ((X_m[o2[has2]] - X_m[w[has2]]) * nrm[has2]).sum(axis=1)
        ok2 = d2 > 1.05 * d1
        idx = np.flatnonzero(has2)[ok2]
        d1, d2 = d1[ok2], d2[ok2]
        u2, n2 = U[o2[idx]], nrm[idx]
        ut2 = u2 - (u2 * n2).sum(axis=1)[:, None] * n2
        g[idx] = (ut1[idx] * (d2 ** 2)[:, None] - ut2 * (d1 ** 2)[:, None]) / (d1 * d2 * (d2 - d1))[:, None]
    t = mu * np.linalg.norm(g, axis=1)
    tau[w] = t
    yp[w] = d * np.sqrt(t / rho) / (mu / rho)
    return tau, yp


def load(case_dir: str, mesh_dir: str, kind: str, rho: float, mu: float, q_ref: float, dom=None) -> FlowField:
    """Reads result and mesh. q_ref: dynamic pressure [Pa] (aero, for c_p)."""
    z = np.load(os.path.join(mesh_dir, "mesh_view.npz"))
    X_m = z["X"].astype(float) * 1e-3                 # mesh_view.npz stores mm
    rs = su2.read_csv(os.path.join(case_dir, "restart.csv"))
    if len(rs["PointID"]) != len(X_m):
        raise RuntimeError("Ergebnis passt nicht zum Netz (Knotenzahl) – bitte neu rechnen.")
    order = np.argsort(rs["PointID"].astype(np.int64))
    p = rs["Pressure"][order].astype(float)
    U = np.c_[rs["Velocity_x"], rs["Velocity_y"], rs["Velocity_z"]][order].astype(float)
    ff = FlowField(kind, X_m * 1000.0, U=U)
    vals, infos = ff.values, ff.infos
    vals["Geschwindigkeit |v|"] = np.linalg.norm(U, axis=1)
    infos.append(FieldInfo("Geschwindigkeit |v|", "m/s", "vol"))
    vals["Druck"] = p
    infos.append(FieldInfo("Druck", "Pa", "both", diverging=True))
    if kind == AERO and q_ref > 0:
        vals["Druckbeiwert c_p"] = p / q_ref
        infos.append(FieldInfo("Druckbeiwert c_p", "", "both", diverging=True))
    vals["Totaldruck"] = p + 0.5 * rho * vals["Geschwindigkeit |v|"] ** 2
    infos.append(FieldInfo("Totaldruck", "Pa", "both"))
    ff.cells = {k: z[k].astype(np.int64) for k in VTK if k in z and len(z[k])}
    wall = z["tri_wall"].astype(np.int64) if "tri_wall" in z else np.zeros((0, 3), np.int64)
    ff.wall = wall
    tau, yp = wall_shear(X_m, U, np.unique(wall), ff.cells.get("prisms", np.zeros((0, 6), np.int64)), mu, rho)
    if np.isfinite(tau).any():
        vals["Wandschubspannung"] = tau
        infos.append(FieldInfo("Wandschubspannung", "Pa", "wall"))
        vals["y⁺"] = yp
        infos.append(FieldInfo("y⁺", "", "wall"))
    if "Turb_Kin_Energy" in rs:
        vals["Turbulente Energie k"] = rs["Turb_Kin_Energy"][order].astype(float)
        infos.append(FieldInfo("Turbulente Energie k", "m²/s²", "vol"))
    for key in z.files:
        if key.startswith("tri_") and (key[4:].startswith("inlet") or key[4:].startswith("outlet")):
            ff.openings[key[4:]] = z[key].astype(np.int64)
    if dom is not None:
        ff.bbox, ff.body_bbox = tuple(dom.bbox), tuple(dom.body_bbox or dom.bbox)
        ff.flow_axis, ff.flow_sign, ff.ref_length = dom.flow_axis, dom.flow_sign, dom.ref_length or 1.0
    else:
        bb = np.r_[ff.X.min(0), ff.X.max(0)]
        ff.bbox = ff.body_bbox = tuple(bb)
    return ff


# ------------------------------------------------------------------ display geometry
def cut_default(ff: FlowField) -> tuple[int, float]:
    """Default for the section plane: axis (normal) and position [mm]. Aero: side view through the middle of the part,
    fluid: normal to the smallest extent of the domain."""
    if ff.kind == AERO:
        ax = 0 if ff.flow_axis == 1 else 1
        bb = np.array(ff.body_bbox)
    else:
        bb = np.array(ff.bbox)
        ax = int(np.argmin(bb[3:] - bb[:3]))
    return ax, float((bb[ax] + bb[ax + 3]) / 2)


def cut_range(ff: FlowField, ax: int) -> tuple[float, float]:
    """Sensible range of the section plane: fluid the whole domain, aero part ± 0.5 L (otherwise an empty channel)."""
    if ff.kind == AERO:
        bb = np.array(ff.body_bbox)
        pad = 0.5 * ff.ref_length
        lo, hi = bb[ax] - pad, bb[ax + 3] + pad
        ob = np.array(ff.bbox)
        return float(max(lo, ob[ax])), float(min(hi, ob[ax + 3]))
    bb = np.array(ff.bbox)
    return float(bb[ax]), float(bb[ax + 3])


def view_box(ff: FlowField) -> tuple | None:
    """Aero: window around the part (1 L in front, 2.5 L wake, 0.75 L to the side/top), so that section and
    streamlines do not fill the whole wind tunnel. Fluid: None (whole domain)."""
    if ff.kind != AERO:
        return None
    bb, ob = np.array(ff.body_bbox, float), np.array(ff.bbox, float)
    L = ff.ref_length
    lo, hi = bb[:3] - 0.75 * L, bb[3:] + 0.75 * L
    ax = ff.flow_axis
    if ff.flow_sign > 0:
        lo[ax], hi[ax] = bb[ax] - 1.0 * L, bb[ax + 3] + 2.5 * L
    else:
        lo[ax], hi[ax] = bb[ax] - 2.5 * L, bb[ax + 3] + 1.0 * L
    lo, hi = np.maximum(lo, ob[:3]), np.minimum(hi, ob[3:])
    return (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2])


def _clip(ff, obj):
    import pyvista as pv
    box = view_box(ff)
    if box is None or obj is None or not obj.n_points:
        return obj
    out = obj.clip_box(box, invert=False)
    return out.extract_surface(algorithm=None) if not isinstance(out, pv.PolyData) else out


def slice_plane(ff: FlowField, ax: int, pos: float):
    """Section through the volume mesh (pyvista PolyData with all fields), limited to the window for aero."""
    nrm = np.zeros(3)
    nrm[ax] = 1.0
    org = np.array(ff.X.mean(axis=0))
    org[ax] = pos
    return _clip(ff, ff.grid().slice(normal=nrm, origin=org))


def seeds(ff: FlowField, n: int = 160) -> np.ndarray:
    """Seed points of the streamlines [mm]. Fluid: on the inlets (slightly offset into the fluid), aero: rake in front
    of the part across its frontal area (+20 %)."""
    rng = np.random.default_rng(0)
    if ff.kind == AERO:
        bb = np.array(ff.body_bbox)
        ax = ff.flow_axis
        a1, a2 = [i for i in range(3) if i != ax]
        L = ff.ref_length
        m = int(np.sqrt(n * 1.5))
        g1 = np.linspace(bb[a1] - 0.1 * (bb[a1 + 3] - bb[a1]), bb[a1 + 3] + 0.1 * (bb[a1 + 3] - bb[a1]), m)
        g2 = np.linspace(bb[a2] + 0.02 * (bb[a2 + 3] - bb[a2]), bb[a2 + 3] + 0.1 * (bb[a2 + 3] - bb[a2]),
                         max(3, int(m * 0.6)))
        A, B = np.meshgrid(g1, g2)
        P = np.zeros((A.size, 3))
        P[:, a1], P[:, a2] = A.ravel(), B.ravel()
        P[:, ax] = (bb[ax] - 0.3 * L) if ff.flow_sign > 0 else (bb[ax + 3] + 0.3 * L)
        ob = np.array(ff.bbox)
        P = np.clip(P, ob[:3] + 1e-3 * L, ob[3:] - 1e-3 * L)
        return P
    pts = []
    for g, tri in ff.openings.items():
        if not g.startswith("inlet") or not len(tri):
            continue
        A, B, C = ff.X[tri[:, 0]], ff.X[tri[:, 1]], ff.X[tri[:, 2]]
        area = 0.5 * np.linalg.norm(np.cross(B - A, C - A), axis=1)
        k = rng.choice(len(tri), size=max(10, n // max(1, len(ff.openings))), p=area / area.sum())
        r1, r2 = rng.random(len(k)), rng.random(len(k))
        s = np.sqrt(r1)
        P = (1 - s)[:, None] * A[k] + (s * (1 - r2))[:, None] * B[k] + (s * r2)[:, None] * C[k]
        cen = ff.X[np.unique(tri)].mean(axis=0)
        nrm = np.cross(B - A, C - A).sum(axis=0)
        nrm /= np.linalg.norm(nrm) or 1.0
        inside = cen + 1e-3 * np.linalg.norm(ff.X.max(0) - ff.X.min(0)) * nrm
        # normal into the fluid: SU2 boundary triangles point into the fluid (mesh.py) – offset points minimally inwards
        P = P + (inside - cen)
        P = cen + 0.97 * (P - cen)                    # do not start directly on the no-slip wall
        pts.append(P)
    return np.vstack(pts) if pts else np.zeros((0, 3))


def streamlines(ff: FlowField, n: int = 160):
    """Streamlines (pyvista PolyData with fields) from `seeds`."""
    import pyvista as pv
    P = seeds(ff, n)
    if not len(P):
        return None
    diag = float(np.linalg.norm(np.array(ff.bbox[3:]) - np.array(ff.bbox[:3])))
    g = ff.grid()
    g.set_active_vectors("U")
    sl = g.streamlines_from_source(pv.PolyData(P), vectors="U", integration_direction="forward",
                                   max_length=3.0 * diag, initial_step_length=0.2, step_unit="cl",
                                   max_steps=4000, terminal_speed=1e-9)
    if ff.kind == AERO and sl.n_points:
        box = view_box(ff)
        if box is not None:
            sl = sl.clip_box(box, invert=False)
            sl = sl.extract_surface(algorithm=None) if not isinstance(sl, pv.PolyData) else sl
    return sl if sl.n_points else None
