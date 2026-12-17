"""Flow mesh (phase 3): tetrahedra in the core, prism layers at the no-slip walls, output as .su2.

Procedure
1. Read the domain BREP (phase 2) into gmsh/OpenCASCADE, set size fields (fine at walls, wake box for
   AERO), mesh the surface. Orient the triangles of every face outwards (out of the fluid).
2. Create the prism layers ourselves (gmsh can do wall layers in 3D only via the geo extrusion, which fails at the
   seams of OCC faces): node normals (angle-weighted), rotated into the plane of openings/floor at edges towards
   them, layer thickness per node limited by the distance to the opposite wall (gap) and smoothed, every prism
   checked for positive volume.
3. Faces adjoining layer walls (inlet, outlet, floor, symmetry) are dragged along in their plane:
   boundary nodes onto the top layer, a band behind them compressed with a sliding transition – so their mesh
   stays valid.
4. The core (bounded by the top layer + openings + other boundaries) is filled with tetrahedra by gmsh
   (geo volume from discrete faces, same size fields).
5. Write prisms + tetrahedra + boundary markers (= group names of the domain) as .su2 in metres.

First cell height: for turbulent flow from y⁺ ≈ 1 (wall shear stress from a friction-coefficient correlation),
for laminar from the mesh size. Mesh levels coarse / medium / fine scale all sizes.
Units internally mm (like the domain), output for SU2 in m.
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field, asdict

import numpy as np

import gmsh

from ..i18n import grp
from ..model import Study, AERO
from .domain import FlowDomain, _Model

LEVELS = {"coarse": ("Grob", 1.6), "medium": ("Mittel", 1.0), "fine": ("Fein", 0.65)}
LAYER_GROUPS = ("wall",)                 # no-slip walls get prism layers
# The fixed floor (aero) too: SST needs y⁺ ≈ 1 at every no-slip wall. Without layers the first floor cell
# is ~50 mm high, ω at the wall becomes tiny, the eddy viscosity huge and the floor boundary layer
# blocks the channel (body 30 m/s: core 30 -> 40 m/s, 600 Pa pressure drop). SU2 wall functions crash.


# ================================================================== key figures, y⁺
def flow_reference(study: Study, dom: FlowDomain | None) -> tuple[float, float] | None:
    """(velocity U [m/s], reference length L [m]) – aero: free stream and part length; fluid: mean
    inlet velocity and circle Ø of the (first) inlet face. None if it cannot be determined."""
    fs, fl = study.flow, study.flow.fluid
    if study.kind == AERO:
        if dom is not None and dom.ref_length:
            return fs.velocity, dom.ref_length / 1000
        return None
    if dom is None:
        return None
    for i, b in enumerate(study.bcs):
        if b.enabled and b.kind == "inlet":
            A = dom.areas.get(f"inlet_{i}", 0.0) * 1e-6
            if A <= 0:
                return None
            U = {"velocity": b.value, "volume": b.value / 60000 / A, "mass": b.value / fl.rho / A}[b.flow_spec]
            return U, (4 * A / math.pi) ** 0.5
    return None


def inflow(study: Study, dom: FlowDomain | None) -> float:
    """Total inflow Q [m³/s] over all inlets (FLUID), 0 if unknown."""
    if dom is None or study.kind == AERO:
        return 0.0
    fl, q = study.flow.fluid, 0.0
    for i, b in enumerate(study.bcs):
        if b.enabled and b.kind == "inlet":
            A = dom.areas.get(f"inlet_{i}", 0.0) * 1e-6
            q += {"velocity": b.value * A, "volume": b.value / 60000, "mass": b.value / fl.rho}[b.flow_spec]
    return q


def opening_velocities(study: Study, dom: FlowDomain | None) -> dict[str, float]:
    """Mean velocity per opening [m/s] from the inflow (outlets: inflow shared by area).
    The ambient region (discharge into open space) does not count."""
    q = inflow(study, dom)
    if q <= 0:
        return {}
    ins = {g: a for g, a in dom.areas.items() if g.startswith("inlet_") and a > 0}
    outs = {g: a for g, a in dom.areas.items() if g.startswith("outlet_") and g != "outlet_free" and a > 0}
    out = {}
    for i, b in enumerate(study.bcs):
        g = f"inlet_{i}"
        if b.enabled and b.kind == "inlet" and g in ins:
            A = ins[g] * 1e-6
            out[g] = {"velocity": b.value, "volume": b.value / 60000 / A,
                      "mass": b.value / study.flow.fluid.rho / A}[b.flow_spec]
    if outs:
        a_out = sum(outs.values()) * 1e-6
        out.update({g: q / a_out for g in outs})
    return out


def wall_velocity(study: Study, dom: FlowDomain | None, U: float) -> float:
    """Reference velocity of the wall layers: highest expected velocity. Preset (v_wall) or
    the fastest opening, at least U. For a nozzle the mouth is faster than the inlet – layers based on
    the inlet velocity would give y⁺ ≫ 1 there."""
    if study.flow.v_wall > 0:
        return max(study.flow.v_wall, U)
    return max([U] + list(opening_velocities(study, dom).values()))


def is_turbulent(study: Study, Re: float) -> bool:
    t = study.flow.turbulence
    if t != "auto":
        return t == "sst"
    return Re >= (1000 if study.kind == AERO else 2300)


def skin_friction(Re: float, internal: bool) -> float:
    """Friction coefficient c_f = τ_w / (½ ρ U²) turbulent: pipe after Blasius (Fanning), plate 0.026 Re^(−1/7)."""
    Re = max(Re, 1e3)
    return 0.079 * Re ** -0.25 if internal else 0.026 * Re ** (-1 / 7)


def first_cell_height(U: float, L: float, nu: float, y_plus: float = 1.0, internal: bool = False) -> float:
    """First cell height [m] for the target y⁺: y = y⁺ ν / u_τ, u_τ = U √(c_f/2)."""
    cf = skin_friction(U * L / nu, internal)
    u_tau = U * math.sqrt(cf / 2)
    return y_plus * nu / max(u_tau, 1e-12)


def y_plus_of(y1_m: float, U: float, L: float, nu: float, internal: bool = False) -> float:
    cf = skin_friction(U * L / nu, internal)
    return y1_m * U * math.sqrt(cf / 2) / nu


@dataclass
class LayerSpec:
    n: int = 0                  # number of layers (0 = none)
    first: float = 0.0          # first cell height [mm]
    ratio: float = 1.2          # growth
    turbulent: bool = False
    y_plus: float = 0.0         # target/estimate y⁺ of the first cell

    @property
    def total(self) -> float:
        r = self.ratio
        return self.first * self.n if abs(r - 1) < 1e-9 else self.first * (r ** self.n - 1) / (r - 1)

    def fractions(self) -> np.ndarray:
        """Cumulative heights of the layer boundaries 0 … 1 (length n+1)."""
        s = np.cumsum([0.0] + [self.first * self.ratio ** k for k in range(self.n)])
        return s / s[-1]


def layer_spec(h_wall: float, turbulent: bool, U: float, L: float, nu: float, internal: bool,
               y_plus: float = 1.0, max_layers: int = 30) -> LayerSpec:
    """Layer build-up for the surface mesh size h_wall [mm]: top layer ≈ 0.4 h_wall (smooth transition to the
    tetrahedra). Turbulent: first cell from y⁺, count from that. Laminar: 6 layers, growth 1.25."""
    top = 0.4 * h_wall
    if not turbulent:
        r, n = 1.25, 6
        return LayerSpec(n, top / r ** (n - 1), r, False, 0.0)
    y1 = 1000 * first_cell_height(U, L, nu, y_plus, internal)
    r = 1.2
    if y1 >= top:
        return LayerSpec(3, top / r ** 2, r, True, y_plus * top / r ** 2 / y1)
    n = int(math.ceil(math.log(top / y1) / math.log(r))) + 1
    if n > max_layers:
        n = max_layers
        r = min(1.35, (top / y1) ** (1 / (n - 1)))
    return LayerSpec(n, y1, r, True, y_plus)


# ================================================================== result
@dataclass
class FlowMesh:
    su2: str                                    # path of the .su2 file (m)
    level: str = "medium"
    n_nodes: int = 0
    n_tets: int = 0
    n_prisms: int = 0
    n_pyramids: int = 0                         # fading of the layers (gaps, contact points)
    h_wall: float = 0.0                         # mm
    h_far: float = 0.0                          # mm
    layers: dict = field(default_factory=dict)  # LayerSpec as dict
    U_wall: float = 0.0                         # reference velocity of the layers [m/s]
    h_min: float = 0.0                          # finest mesh size (narrow gaps) [mm]
    layer_scale_min: float = 1.0                # smallest layer thickness relative to the target (gaps, corners)
    layer_collapsed: float = 0.0                # share of wall nodes without layer (faded out)
    volume: float = 0.0                         # sum of element volumes [mm³]
    min_volume: float = 0.0                     # smallest element volume [mm³]
    max_aspect: float = 0.0                     # largest prism aspect ratio (edge / height)
    markers: dict[str, int] = field(default_factory=dict)   # marker -> boundary elements
    U: float = 0.0
    L: float = 0.0
    Re: float = 0.0
    seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=1)

    @staticmethod
    def load(path) -> "FlowMesh":
        with open(path, encoding="utf-8") as f:
            return FlowMesh(**json.load(f))

    @property
    def n_cells(self) -> int:
        return self.n_tets + self.n_prisms + self.n_pyramids

    def summary(self) -> str:
        n = grp(self.n_nodes)
        c = grp(self.n_cells)
        s = f"Netz {LEVELS[self.level][0].lower()}: {n} Knoten, {c} Zellen"
        ly = self.layers
        if ly.get("n"):
            s += (f" · {ly['n']} Wandschichten, erste {ly['first'] * 1000:.3g} µm"
                  + (f" (y⁺ ≈ {ly['y_plus']:.2g})" if ly.get("turbulent") else "") + f", Wachstum {ly['ratio']:.3g}")
        return s


# ================================================================== geometry helpers
def _tri_normals(P, T):
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    return np.cross(b - a, c - a)                      # length = 2 × area


def _vertex_normals(P, T, n_nodes):
    """Angle-weighted node normals (unit vectors) from triangles T."""
    N = _tri_normals(P, T)
    N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-300
    acc = np.zeros((n_nodes, 3))
    for k in range(3):
        a, b, c = P[T[:, k]], P[T[:, (k + 1) % 3]], P[T[:, (k + 2) % 3]]
        u, v = b - a, c - a
        cosang = np.einsum("ij,ij->i", u, v) / (np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1) + 1e-300)
        ang = np.arccos(np.clip(cosang, -1, 1))
        np.add.at(acc, T[:, k], N * ang[:, None])
    return acc


def _tet_vol(a, b, c, d):
    return np.einsum("ij,ij->i", np.cross(b - a, c - a), d - a) / 6.0


def _prism_vols(B, U):
    """Signed sub-volumes of a prism (bottom B, top U each (n,3,3)), bottom oriented outwards:
    valid if all three sub-tetrahedra are negative (the bottom normal points away from the top)."""
    a0, b0, c0 = B[:, 0], B[:, 1], B[:, 2]
    a1, b1, c1 = U[:, 0], U[:, 1], U[:, 2]
    return np.c_[_tet_vol(a0, b0, c0, a1), _tet_vol(b0, c0, a1, b1), _tet_vol(c0, a1, b1, c1)]


# ================================================================== mesh sizes
def hydraulic_diameter(dom: FlowDomain) -> float:
    """Smallest circle Ø of the openings [mm] (FLUID), otherwise L/10."""
    ins = [a for g, a in dom.areas.items() if g.startswith(("inlet", "outlet"))]
    return min((4 * a / math.pi) ** 0.5 for a in ins) if ins else dom.ref_length / 10


GAP_CELLS = 8.0            # cells across a narrow gap (level medium; coarse 5, fine 12)
GAP_CLASSES = 5            # refinement levels h, h/2, … h/16


def face_gaps(brep: str, faces, ref_length: float, inlet_faces=(), outlet_faces=()) -> tuple[dict, dict, dict]:
    """Geometric analysis of the wall faces before the actual mesh (coarse pre-mesh of the domain).

    Gap width [mm]: from triangle centres normal into the fluid to the next wall (20 % quantile per face).
    Hole: diameter; slot: slot height; free outer face: large.
    Opposite face: the face the ray hits (shows whether the gap lies between two parts).
    Flow-through: viscous substitute flow on the coarse mesh (Darcy/Hele-Shaw: ∇·(k ∇φ) = 0 with k = wall distance²,
    φ = 1 at the inlets, 0 at the outlets). u = k |∇φ| at the face relative to the inlet. In constrictions
    of the flow path u ≈ Q/A as in the real flow; dead grooves (threads, knurls) and thin leak gaps
    between parts stay near 0 (frictionless potential flow would show high velocities there).
    Returns (gap width, opposite face, flow-through)."""
    from vtkmodules.vtkCommonCore import reference, vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData, vtkStaticCellLocator, vtkGenericCell
    from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
    faces = set(int(f) for f in faces)
    tets = None
    with _Model("cfd_gaps"):
        gmsh.model.occ.importShapes(brep)
        gmsh.model.occ.synchronize()
        h = ref_length / 40
        gmsh.option.setNumber("Mesh.MeshSizeMax", h)
        gmsh.option.setNumber("Mesh.MeshSizeMin", h / 20)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 8)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.model.mesh.generate(2)
        if inlet_faces and outlet_faces:
            try:
                gmsh.option.setNumber("Mesh.Algorithm3D", 10)
                gmsh.model.mesh.generate(3)
                tl = []
                for _, v in gmsh.model.getEntities(3):
                    types, _, en = gmsh.model.mesh.getElements(3, v)
                    tl += [np.asarray(e, dtype=np.int64).reshape(-1, 4) for ty, e in zip(types, en) if ty == 4]
                tets = np.vstack(tl) if tl else None
            except Exception:                              # without potential flow: gap widths only
                tets = None
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        tags = tags.astype(np.int64)
        P = np.zeros((int(tags.max()) + 1, 3))
        P[tags] = xyz.reshape(-1, 3)
        tri = {}
        for _, f in gmsh.model.getEntities(2):
            types, _, en = gmsh.model.mesh.getElements(2, f)
            t = [np.asarray(e, dtype=np.int64).reshape(-1, 3) for ty, e in zip(types, en) if ty == 2]
            if t:
                tri[f] = np.vstack(t)
    _orient(P, tri)
    owner = np.concatenate([np.full(len(t), f) for f, t in tri.items()])
    allt = np.vstack(list(tri.values()))
    pts = vtkPoints()
    pts.SetData(numpy_to_vtk(np.ascontiguousarray(P), deep=True))
    ca = vtkCellArray()
    ca.SetData(numpy_to_vtkIdTypeArray(np.arange(0, 3 * len(allt) + 1, 3, dtype=np.int64), deep=True),
               numpy_to_vtkIdTypeArray(allt.ravel().astype(np.int64), deep=True))
    pd = vtkPolyData()
    pd.SetPoints(pts)
    pd.SetPolys(ca)
    loc = vtkStaticCellLocator()
    loc.SetDataSet(pd)
    loc.BuildLocator()
    cap = 2.0 * ref_length
    tt, x, pc, sub, cid, cell = reference(0.0), [0.0] * 3, [0.0] * 3, reference(0), reference(0), vtkGenericCell()
    rng = np.random.default_rng(0)
    gaps, partner = {}, {}
    for f, t in tri.items():
        if f not in faces:
            continue
        if len(t) > 16:
            t = t[rng.choice(len(t), 16, replace=False)]
        a, b, c = P[t[:, 0]], P[t[:, 1]], P[t[:, 2]]
        nrm = np.cross(b - a, c - a)
        ln = np.linalg.norm(nrm, axis=1)
        ok = ln > 0
        if not ok.any():
            continue
        d = -nrm[ok] / ln[ok, None]                       # into the fluid (triangles point outwards)
        o = (a[ok] + b[ok] + c[ok]) / 3 + d * 1e-6 * ref_length
        hits = []
        for oi, di in zip(o, d):
            if loc.IntersectWithLine(oi.tolist(), (oi + di * cap).tolist(), 1e-9, tt, x, pc, sub, cid, cell) \
                    and int(owner[int(cid)]) in faces:               # openings (inlet, ambient) are no wall
                hits.append((float(tt) * cap, int(owner[int(cid)])))
            else:
                hits.append((cap, -1))
        ts = np.array([h[0] for h in hits])
        g = float(np.quantile(ts, 0.2))
        gaps[int(f)] = g
        partner[int(f)] = hits[int(np.argmin(np.abs(ts - g)))][1]
    flow = {}
    if tets is not None:
        try:
            flow = _potential_flow(P, tets, tri, faces, inlet_faces, outlet_faces, faces)
        except Exception:
            flow = {}
    return gaps, partner, flow


def _potential_flow(P, tets, tri, faces, inlet_faces, outlet_faces, wall_faces) -> dict[int, float]:
    """u = k|∇φ| per wall face relative to the inlet (linear tetrahedra, k = wall distance², φ = 1 inlet, 0 outlet,
    otherwise ∂φ/∂n = 0)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import cg
    from scipy.spatial import cKDTree
    used = np.unique(tets)
    loc = np.full(len(P), -1, np.int64)
    loc[used] = np.arange(len(used))
    T = loc[tets]
    X = P[used]
    J = np.stack([X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]], X[T[:, 3]] - X[T[:, 0]]], axis=1)  # (n,3,3)
    det = np.linalg.det(J)
    good = np.abs(det) > 1e-18
    T, J, det = T[good], J[good], det[good]
    Ginv = np.linalg.inv(J)                                   # rows: derivatives of the shape functions 1..3
    G = np.concatenate([-Ginv.sum(axis=2, keepdims=True), Ginv], axis=2).transpose(0, 2, 1)  # (n,4,3)
    V = np.abs(det) / 6
    wt = np.vstack([tri[f] for f in wall_faces if f in tri])  # wall distance of the tetrahedron centres (wall finely sampled)
    wp = np.vstack([P[np.unique(wt)], P[wt].mean(axis=1)])
    dist, _ = cKDTree(wp).query(X[T].mean(axis=1))
    k = dist ** 2 + 1e-12
    Ke = (k * V)[:, None, None] * np.einsum("nik,njk->nij", G, G)
    n = len(X)
    rows = np.repeat(T, 4, axis=1).ravel()
    cols = np.tile(T, (1, 4)).ravel()
    K = coo_matrix((Ke.ravel(), (rows, cols)), shape=(n, n)).tocsr()

    def nodes(fs):
        ids = [loc[np.unique(tri[f])] for f in fs if f in tri]
        ids = np.concatenate(ids) if ids else np.zeros(0, np.int64)
        return ids[ids >= 0]
    ni, no = nodes(inlet_faces), nodes(outlet_faces)
    if not len(ni) or not len(no):
        return {}
    phi = np.zeros(n)
    fixed = np.zeros(n, bool)
    fixed[ni], fixed[no] = True, True
    phi[ni] = 1.0
    free = ~fixed
    Kff = K[free][:, free]
    rhs = -K[free][:, fixed] @ phi[fixed]
    d = Kff.diagonal()
    M = coo_matrix((1 / d, (np.arange(len(d)), np.arange(len(d)))), shape=Kff.shape).tocsr()
    try:
        sol, _ = cg(Kff, rhs, M=M, rtol=1e-6, maxiter=3000)
    except TypeError:                                          # older SciPy
        sol, _ = cg(Kff, rhs, M=M, tol=1e-6, maxiter=3000)
    phi[free] = sol
    g = k * np.linalg.norm(np.einsum("nik,ni->nk", G, phi[T]), axis=1)    # u = k|∇φ| per tetrahedron
    gs, cnt = np.zeros(n), np.zeros(n)                        # nodal value: mean of the adjacent tetrahedra
    np.add.at(gs, T.ravel(), np.repeat(g, 4))
    np.add.at(cnt, T.ravel(), 1.0)
    gn = gs / np.maximum(cnt, 1)
    ref = float(np.median(gn[ni])) if len(ni) else 0.0
    if ref <= 0:
        return {}
    out = {}
    for f in faces:
        if f in tri:
            ids = loc[np.unique(tri[f])]
            ids = ids[ids >= 0]
            if len(ids):
                out[int(f)] = float(np.quantile(gn[ids], 0.8) / ref)
    return out


def gap_size(gap: float, level: str) -> float:
    """Mesh size [mm] for a gap: GAP_CELLS cells across the gap width (scaled per mesh level)."""
    return gap / GAP_CELLS * LEVELS[level][1]


def mesh_sizes(dom: FlowDomain, level: str) -> tuple[float, float, float]:
    """(h_wall, h_far, h_wake) [mm] per mesh level. AERO: wall L/50, outside L/3, wake L/15.
    FLUID: h = D_h/12 in the whole channel, only in large spaces (> D_h/2 from every wall) up to 3 h."""
    f = LEVELS[level][1]
    L = dom.ref_length
    if dom.kind == AERO:
        return L / 50 * f, L / 3 * f, L / 15 * f
    h = min(hydraulic_diameter(dom) / 12, L / 30) * f
    return h, 3 * h, h


def _gap_classes(dom: FlowDomain, wall_faces, h_wall, level) -> dict[int, list[int]]:
    """Wall faces by refinement level k (mesh size h_wall / 2^k) from the gap widths. Without gap widths all k = 0."""
    gaps = getattr(dom, "face_gaps", None) or {}
    ext = set(getattr(dom, "quiet_faces", None) or ())
    cls: dict[int, list[int]] = {}
    for f in wall_faces:
        k = 0
        g = None if f in ext else gaps.get(f)
        if g is not None and g > 0:
            h = gap_size(g, level)
            if h < h_wall:
                k = min(GAP_CLASSES - 1, int(math.ceil(math.log2(h_wall / h) - 1e-9)))
        cls.setdefault(k, []).append(f)
    return cls


def _size_fields(dom: FlowDomain, wall_faces, h_wall, h_far, h_wake, level="medium"):
    fld = gmsh.model.mesh.field
    fl = []
    h_min = h_wall
    if wall_faces and dom.kind != AERO:
        cls = _gap_classes(dom, wall_faces, h_wall, level)
        dh = hydraulic_diameter(dom)
        for k, fs in sorted(cls.items()):
            hk = h_wall / 2 ** k
            h_min = min(h_min, hk)
            fd = fld.add("Distance")
            fld.setNumbers(fd, "SurfacesList", fs)
            fld.setNumber(fd, "Sampling", 40)
            ft = fld.add("Threshold")
            fld.setNumber(ft, "InField", fd)
            if k == 0:                                     # channel equally fine up to the middle
                d0, d1 = 0.5 * dh, 2 * dh
            else:                                          # narrow gap: up to the gap middle, then gently coarser
                d0 = 0.5 * hk * GAP_CELLS / LEVELS[level][1]
                d1 = d0 + (h_far - hk) / 0.3
            for kk, v in (("SizeMin", hk), ("SizeMax", h_far), ("DistMin", d0), ("DistMax", d1)):
                fld.setNumber(ft, kk, v)
            fl.append(ft)
        wall_faces = []
        _size_fields.classes = cls
    if wall_faces:
        fd = fld.add("Distance")
        fld.setNumbers(fd, "SurfacesList", wall_faces)
        fld.setNumber(fd, "Sampling", 40)
        ft = fld.add("Threshold")
        fld.setNumber(ft, "InField", fd)
        if dom.kind == AERO:
            d0, d1 = 2 * h_wall, 1.5 * dom.ref_length
        else:                                              # channel equally fine up to the middle
            dh = hydraulic_diameter(dom)
            d0, d1 = 0.5 * dh, 2 * dh
        for k, v in (("SizeMin", h_wall), ("SizeMax", h_far), ("DistMin", d0), ("DistMax", d1)):
            fld.setNumber(ft, k, v)
        fl.append(ft)
    if dom.kind == AERO:                                   # wake behind the part (2 L)
        lo, hi = np.array(dom.body_bbox[:3]), np.array(dom.body_bbox[3:])
        L, ax, sg = dom.ref_length, dom.flow_axis, dom.flow_sign
        blo, bhi = lo - 0.25 * L, hi + 0.25 * L
        if sg > 0:
            bhi[ax] = hi[ax] + 2 * L
        else:
            blo[ax] = lo[ax] - 2 * L
        fb = fld.add("Box")
        for k, v in (("VIn", h_wake), ("VOut", h_far), ("XMin", blo[0]), ("XMax", bhi[0]), ("YMin", blo[1]),
                     ("YMax", bhi[1]), ("ZMin", blo[2]), ("ZMax", bhi[2]), ("Thickness", 0.5 * L)):
            fld.setNumber(fb, k, v)
        fl.append(fb)
    if fl:
        fm = fld.add("Min")
        fld.setNumbers(fm, "FieldsList", fl)
        fld.setAsBackgroundMesh(fm)
    for k in ("MeshSizeFromPoints", "MeshSizeExtendFromBoundary"):
        gmsh.option.setNumber("Mesh." + k, 0)
    # curvature: AERO 20 elements per full circle. FLUID with gap widths without – holes are resolved via the gap width
    # (Ø), and small radii on outer faces (knurls, threads in the ambient region) would otherwise stay needlessly fine.
    curv = 0 if (dom.kind != AERO and getattr(dom, "face_gaps", None)) else 20
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curv)
    gmsh.option.setNumber("Mesh.MeshSizeMin", 0.25 * h_min)
    gmsh.option.setNumber("Mesh.MeshSizeMax", h_far)


# ================================================================== main function
def build(dom: FlowDomain, study: Study, out_dir: str, level: str = "medium", layers: bool = True,
          log=print) -> FlowMesh:
    """Meshes the flow domain and writes out_dir/mesh.su2 (+ mesh.json, mesh_view.npz for the display)."""
    t0 = time.perf_counter()
    os.makedirs(out_dir, exist_ok=True)
    fl = study.flow.fluid
    h_wall, h_far, h_wake = mesh_sizes(dom, level)
    ref = flow_reference(study, dom)
    U, L = ref if ref else (1.0, dom.ref_length / 1000)
    Re = U * L / fl.nu if fl.nu else 0.0
    turb = is_turbulent(study, Re)
    Uw = wall_velocity(study, dom, U) if dom.kind != AERO else U
    spec = layer_spec(h_wall, turb, Uw, L, fl.nu, internal=dom.kind != AERO) if layers else LayerSpec()
    res = FlowMesh(os.path.join(out_dir, "mesh.su2"), level, h_wall=h_wall, h_far=h_far, U=U, L=L, Re=Re)
    res.U_wall = Uw
    if dom.kind != AERO and getattr(dom, "face_gaps", None):
        walls = [t for g, ts in dom.groups.items() if not g.startswith(("inlet", "outlet")) for t in ts]
        cls = _gap_classes(dom, walls, h_wall, level)
        res.h_min = h_wall / 2 ** max(cls) if cls else h_wall
    if log:
        log(f"Netz {LEVELS[level][0]}: Wand {h_wall:.3g} mm"
            + (f" (enge Spalte bis {res.h_min:.3g} mm)" if res.h_min and res.h_min < h_wall else "")
            + f", außen {h_far:.3g} mm"
            + (f", {spec.n} Schichten ab {spec.first * 1000:.3g} µm" if spec.n else ", ohne Wandschichten")
            + (f" (für {Uw:.3g} m/s)" if spec.n and Uw > U * 1.01 else ""))
    groups = LAYER_GROUPS + ("ground",) if dom.kind == AERO and study.flow.ground != "none" else LAYER_GROUPS
    repair: list = []
    # fallback levels: 1. layers everywhere; 2. without layers in the finest gaps (slots: there the layer surfaces
    # easily intersect in tight fillets); 3. no layers at all (below)
    fine_gap = []
    if dom.kind != AERO and getattr(dom, "face_gaps", None):
        walls = [t for g, ts in dom.groups.items() if not g.startswith(("inlet", "outlet")) for t in ts]
        fine_gap = [f for k, fs in _gap_classes(dom, walls, h_wall, level).items() if k >= 2 for f in fs]
    stages = [()] + ([fine_gap] if fine_gap else [])
    try:
        for si, no_layer in enumerate(stages):
            try:
                for rnd in range(REPAIR_ROUNDS + 1):
                    try:
                        _mesh(dom, spec, h_wall, h_far, h_wake, res, log, groups, level, repair, no_layer)
                        break
                    except _LayerError as e:
                        if not e.points or rnd == REPAIR_ROUNDS:
                            raise
                        repair += e.points
                        if log:
                            log(f"Schichten schneiden sich an {len(e.points)} Stelle(n) – dort auslaufen lassen, "
                                f"neuer Versuch ({rnd + 1}/{REPAIR_ROUNDS})")
                if no_layer:
                    res.warnings.append(f"Keine Wandschichten in den engsten Spalten ({len(no_layer)} Flächen) – "
                                        "dort Tetraeder, Wandreibung im Spalt ungenauer.")
                    if log:
                        log("Hinweis: " + res.warnings[-1])
                break
            except _LayerError as e:
                if si == len(stages) - 1:
                    raise
                if log:
                    log(f"Wandschichten in engen Spalten nicht möglich ({e}) – Versuch ohne Schichten dort")
    except _LayerError as e:
        if not spec.n:
            raise
        res.warnings.append(f"Wandschichten nicht möglich ({e}) – Netz nur aus Tetraedern, an den Wänden "
                            "ungenauer.")
        if log:
            log("WARNUNG: " + res.warnings[-1])
        spec = LayerSpec()
        _mesh(dom, spec, h_wall, h_far, h_wake, res, log, groups, level)
    res.layers = asdict(spec) | {"total": spec.total}
    if spec.n:                                             # estimate y⁺ of the first cell (target thickness)
        res.layers["y_plus"] = y_plus_of(spec.first / 1000, Uw, L, fl.nu, dom.kind != AERO)
    res.seconds = time.perf_counter() - t0
    res.save(os.path.join(out_dir, "mesh.json"))
    return res


class _LayerError(RuntimeError):
    def __init__(self, msg, points=()):
        super().__init__(msg)
        self.points = list(points)                  # intersection points from the core meshing (mm) – repair there


REPAIR_ROUNDS = 4          # let the layers fade out at reported intersection points, then mesh again


def _intersection_points(lines) -> list[tuple[float, float, float]]:
    """Coordinates from gmsh messages "… intersect at point (x,y,z)"."""
    import re
    out = []
    for ln in lines:
        m = re.search(r"intersect at point \(([-\d.eE+]+),([-\d.eE+]+),([-\d.eE+]+)\)", ln)
        if m:
            out.append(tuple(float(x) for x in m.groups()))
    return out


_runs = [0]


def _mesh(dom, spec, h_wall, h_far, h_wake, res: FlowMesh, log, groups=LAYER_GROUPS, level="medium", repair=(),
          no_layer=()):
    _runs[0] += 1                                          # own model name per attempt (after HXT errors
    with _Model(f"cfd_mesh_{_runs[0]}"):                   # a model with the same name stayed empty)
        gmsh.option.setNumber("Mesh.ElementOrder", 1)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.model.occ.importShapes(dom.brep)
        gmsh.model.occ.synchronize()
        vols = [t for _, t in gmsh.model.getEntities(3)]
        group_of = {t: g for g, ts in dom.groups.items() for t in ts}
        # boundary faces of the fluid with orientation (inner separating faces of two fluid volumes are dropped)
        sign: dict[int, int] = {}
        count: dict[int, int] = {}
        for v in vols:
            for _, t in gmsh.model.getBoundary([(3, v)], oriented=True, combined=False):
                sign[abs(t)] = 1 if t > 0 else -1
                count[abs(t)] = count.get(abs(t), 0) + 1
        faces = [f for f in sign if count[f] == 1]
        # no layers on faces hardly flowed through (dead grooves, threads, fit gaps, outer faces)
        skip = set(getattr(dom, "quiet_faces", None) or ()) | set(getattr(dom, "gap_between", None) or ()) | \
            set(no_layer)
        layered = [f for f in faces if group_of.get(f, "wall") in groups and f not in skip] if spec.n else []
        _size_fields.classes = {}
        _size_fields(dom, [f for f in faces if group_of.get(f, "wall") == "wall"], h_wall, h_far, h_wake, level)
        face_scale = {f: 0.5 ** k for k, fs in _size_fields.classes.items() for f in fs}
        gmsh.model.mesh.generate(2)

        tags, xyz, _ = gmsh.model.mesh.getNodes()
        if not len(tags):
            raise RuntimeError("Oberflächennetz leer (gmsh). SimCraft neu starten und erneut vernetzen.")
        tags = tags.astype(np.int64)
        P = np.zeros((int(tags.max()) + 1, 3))
        P[tags] = xyz.reshape(-1, 3)
        tri: dict[int, np.ndarray] = {}
        for f in faces:
            types, _, en = gmsh.model.mesh.getElements(2, f)
            tri[f] = np.vstack([np.asarray(e, dtype=np.int64).reshape(-1, 3) for ty, e in zip(types, en) if ty == 2])
        _orient(P, tri)
        _check_closed(P, tri, dom, log)
        next_tag = int(tags.max()) + 1

        if spec.n and layered:
            lay = _layers(P, tri, layered, spec, h_wall, log, face_scale,
                          [f for f in faces if group_of.get(f, "wall") in groups and f in skip], repair)
        else:
            lay = None
        gmsh.model.removeEntities([(3, v) for v in vols])

        # ---- core boundary: top layer, dragged neighbouring faces, other faces
        loop = []
        cap_tri: dict[int, np.ndarray] = {}
        lat_quads: dict[int, np.ndarray] = {}
        if lay is not None:
            coll = lay["collapsed"]                       # faded-out layer: top node = wall node
            wn = lay["nodes"]
            new_top = np.arange(next_tag, next_tag + int((~coll).sum()))
            next_tag += len(new_top)
            top_arr = wn.copy()
            top_arr[~coll] = new_top
            top_tag = {int(a): int(b) for a, b in zip(wn, top_arr)}
            s_top = gmsh.model.addDiscreteEntity(2)
            if len(new_top):
                gmsh.model.mesh.addNodes(2, s_top, new_top.tolist(), lay["layer_pos"][-1][~coll].ravel())
            wt = lay["tri"]
            gmsh.model.mesh.addElementsByType(s_top, 2, [], np.vectorize(top_tag.get)(wt)[:, ::-1].ravel())
            loop.append(s_top)
            for f, (t_new, moved) in lay["neighbors"].items():
                # moved inner nodes get new tags, boundary nodes at the wall -> top layer
                remap = dict(top_tag)
                if len(moved):
                    ids, pos = moved
                    new = np.arange(next_tag, next_tag + len(ids))
                    next_tag += len(ids)
                    remap.update({int(a): int(b) for a, b in zip(ids, new)})
                s = gmsh.model.addDiscreteEntity(2)
                if len(moved):
                    gmsh.model.mesh.addNodes(2, s, new.tolist(), pos.ravel())
                    P = _grow(P, next_tag)
                    P[new] = pos
                t2 = np.vectorize(lambda n: remap.get(int(n), int(n)))(t_new)
                gmsh.model.mesh.addElementsByType(s, 2, [], t2.ravel())
                cap_tri[f] = t2
                lat_quads[f] = lay["lateral"].get(f, np.zeros((0, 4), np.int64))
                loop.append(s)
            P = _grow(P, next_tag)
            P[new_top] = lay["layer_pos"][-1][~coll]
        for f in faces:                                    # other faces as a discrete copy (same nodes)
            if f in (layered if lay is not None else []) or f in cap_tri:
                continue
            s = gmsh.model.addDiscreteEntity(2)
            gmsh.model.mesh.addElementsByType(s, 2, [], tri[f].ravel())
            loop.append(s)
            cap_tri[f] = tri[f]
        gmsh.model.geo.addVolume([gmsh.model.geo.addSurfaceLoop(loop)])
        gmsh.model.geo.synchronize()
        # HXT fails on core faces lying very close together (layers in narrow gaps); Delaunay is more
        # forgiving there. Important: via the Python API gmsh runs with AbortOnError = 2 (exception). If HXT aborts that way,
        # gmsh meshes nothing more in the whole process afterwards (even a cube stays empty) – the attempt without
        # layers would be impossible. With 1, generate() returns without an exception and work continues.
        err = None
        gmsh.logger.start()
        for alg in (10, 1):
            gmsh.option.setNumber("Mesh.Algorithm3D", alg)
            prev = gmsh.option.getNumber("General.AbortOnError")
            gmsh.option.setNumber("General.AbortOnError", 1)
            try:
                gmsh.model.mesh.generate(3)
            except Exception as e:                         # noqa: BLE001
                err = e
            finally:
                gmsh.option.setNumber("General.AbortOnError", prev)
                gmsh.option.setNumber("Mesh.Algorithm3D", 10)
            if any(len(en) for _, v in gmsh.model.getEntities(3) for en in gmsh.model.mesh.getElements(3, v)[1]):
                break
            if err is None:
                err = gmsh.logger.getLastError() or "keine Tetraeder"
            if log and alg == 10:
                log(f"Kern mit HXT nicht vernetzbar ({str(err).splitlines()[0]}) – Versuch mit Delaunay")
        msgs = gmsh.logger.get()
        gmsh.logger.stop()
        tets = []
        for _, v in gmsh.model.getEntities(3):
            types, _, en = gmsh.model.mesh.getElements(3, v)
            for ty, e in zip(types, en):
                if ty == 4:
                    tets.append(np.asarray(e, dtype=np.int64).reshape(-1, 4))
        if not tets:
            if lay is not None:
                raise _LayerError("Kern ohne Tetraeder", _intersection_points(msgs + str(err or "").splitlines()))
            raise RuntimeError("Vernetzung des Strömungsgebiets fehlgeschlagen (keine Tetraeder).")
        tets = np.vstack(tets)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        P = _grow(P, int(tags.max()) + 1)
        P[tags.astype(np.int64)] = xyz.reshape(-1, 3)

    # ---- assembly: layer cells (prisms; pyramids and tetrahedra where the layer fades out)
    lay_cells = {5: [], 6: [], 4: []}
    markers: dict[str, list] = {}
    extra = np.zeros((0, 3))
    if lay is not None:
        wn, wt, pos, coll = lay["nodes"], lay["tri"], lay["layer_pos"], lay["collapsed"]
        n_l = len(pos) - 1
        base = len(P)
        # level k (0 = wall, n_l = top): tags; intermediate levels new after P, faded-out nodes = wall nodes
        lvl = np.zeros((n_l + 1, len(wn)), np.int64)
        lvl[0] = wn
        lvl[n_l] = top_arr
        mids = []
        for k in range(1, n_l):
            lvl[k] = base + (k - 1) * len(wn) + np.arange(len(wn))
            lvl[k][coll] = wn[coll]
            mids.append(pos[k])
        extra = np.vstack(mids) if mids else extra
        loc = np.full(int(wn.max()) + 1, -1, np.int64)
        loc[wn] = np.arange(len(wn))
        lt = _rotate_collapsed(loc[wt], coll)
        cnt = coll[lt].sum(axis=1)
        for k in range(n_l):
            lo_, hi_ = lvl[k][lt], lvl[k + 1][lt]
            lay_cells[6].append(np.c_[lo_, hi_][cnt == 0])
            p = cnt == 1                                     # a faded out: base b0 c0 c1 b1, apex a
            lay_cells[5].append(np.c_[lo_[p, 1], lo_[p, 2], hi_[p, 2], hi_[p, 1], lo_[p, 0]])
            t = cnt == 2                                     # a, b ausgelaufen: Tetraeder a b c0 c1
            lay_cells[4].append(np.c_[lo_[t, 0], lo_[t, 1], lo_[t, 2], hi_[t, 2]])
        for f in layered:
            markers.setdefault(group_of.get(f, "wall"), []).append(tri[f])
        for f, q in lat_quads.items():
            if not len(q):
                continue
            ca, cb = coll[loc[q[:, 0]]], coll[loc[q[:, 1]]]
            for k in range(n_l):
                a0, b0 = lvl[k][loc[q[:, 0]]], lvl[k][loc[q[:, 1]]]
                a1, b1 = lvl[k + 1][loc[q[:, 0]]], lvl[k + 1][loc[q[:, 1]]]
                full = ~ca & ~cb
                markers.setdefault(group_of.get(f, "wall"), []).extend([
                    np.c_[a0, b0, b1, a1][full],
                    np.c_[a0, b0, b1][ca & ~cb],                 # side face fades into a triangle
                    np.c_[a0, b0, a1][cb & ~ca]])
    P = np.vstack([P, extra]) if len(extra) else P
    for f, t in cap_tri.items():
        markers.setdefault(group_of.get(f, "wall"), []).append(t)
    cells = {n: (np.vstack(v) if v else np.zeros((0, n), np.int64)) for n, v in lay_cells.items()}

    # ---- only used nodes, checks, output
    used = np.unique(np.concatenate([tets.ravel()] + [c.ravel() for c in cells.values()]))
    idx = np.full(len(P), -1, np.int64)
    idx[used] = np.arange(len(used))
    X = P[used]
    T4 = np.vstack([idx[tets], idx[cells[4]]])
    T5, T6 = idx[cells[5]], idx[cells[6]]
    vt = _tet_vol(X[T4[:, 0]], X[T4[:, 1]], X[T4[:, 2]], X[T4[:, 3]])
    flip = vt < 0                                          # SU2 expects positively oriented tetrahedra
    T4[flip] = T4[flip][:, [0, 2, 1, 3]]
    vt = np.abs(vt)
    vol, vmin = float(vt.sum()), float(vt.min())
    if len(T5):
        v1 = _tet_vol(X[T5[:, 0]], X[T5[:, 1]], X[T5[:, 2]], X[T5[:, 4]])
        v2 = _tet_vol(X[T5[:, 0]], X[T5[:, 2]], X[T5[:, 3]], X[T5[:, 4]])
        if np.any(np.sign(v1) != np.sign(v2)) or np.any(v1 == 0):
            raise _LayerError("ungültige Pyramiden im Auslauf der Wandschichten")
        vol += float(np.abs(v1 + v2).sum())
        vmin = min(vmin, float(np.abs(v1 + v2).min()))
    if len(T6):
        pv = _prism_vols(X[T6[:, :3]], X[T6[:, 3:]])
        if np.any(pv >= 0):
            raise _LayerError(f"{int(np.any(pv >= 0, axis=1).sum())} ungültige Prismen")
        vol += float(-pv.sum())
        vmin = min(vmin, float(-pv.sum(axis=1).max()))
        e = np.linalg.norm(X[T6[:, 1]] - X[T6[:, 0]], axis=1)
        hgt = np.linalg.norm(X[T6[:, 3]] - X[T6[:, 0]], axis=1)
        res.max_aspect = float((e / np.maximum(hgt, 1e-300)).max())
    mk = {}
    for g, parts in markers.items():
        tris = [idx[p] for p in parts if p.shape[1] == 3 and len(p)]
        quads = [idx[p] for p in parts if p.shape[1] == 4 and len(p)]
        mk[g] = (np.vstack(tris) if tris else np.zeros((0, 3), np.int64),
                 np.vstack(quads) if quads else np.zeros((0, 4), np.int64))
        if (mk[g][0] < 0).any() or (mk[g][1] < 0).any():
            raise RuntimeError(f"Randmarker {g} verweist auf Knoten außerhalb des Netzes.")
        mk[g] = (mk[g][0][:, ::-1], mk[g][1][:, ::-1])       # SU2 expects boundary normals into the fluid (checked)
    write_su2(res.su2, X * 1e-3, T4, T6, mk, T5)
    res.n_nodes, res.n_tets, res.n_prisms, res.n_pyramids = len(X), len(T4), len(T6), len(T5)
    res.volume, res.min_volume = vol, vmin
    res.markers = {g: len(a) + len(b) for g, (a, b) in mk.items()}
    if lay is not None:
        res.layer_scale_min = float(lay["scale_min"])
        res.layer_collapsed = float(lay["collapsed"].mean())
    err = abs(vol - dom.volume) / dom.volume if dom.volume else 0.0
    if err > 0.02:
        res.warnings.append(f"Netzvolumen weicht {100 * err:.1f} % vom Gebiet ab.")
    np.savez_compressed(os.path.join(os.path.dirname(res.su2), "mesh_view.npz"), X=X.astype(np.float32),
                        tets=T4.astype(np.int32), prisms=T6.astype(np.int32), pyramids=T5.astype(np.int32),
                        **{f"tri_{g}": a.astype(np.int32) for g, (a, _) in mk.items()},
                        **{f"quad_{g}": b.astype(np.int32) for g, (_, b) in mk.items()})
    if log:
        log(f"Netz: {len(X)} Knoten, {len(T4)} Tetraeder, {len(T6)} Prismen, Volumen {vol / 1e6:.4g} l")


def _grow(P, n):
    if len(P) >= n:
        return P
    return np.vstack([P, np.zeros((n - len(P), 3))])


def _orient(P, tri: dict[int, np.ndarray]):
    """Orients all faces consistently (shared edges in opposite directions) and then outwards (volume > 0).
    The orientation from getBoundary does not always match the triangle order of the OCC faces."""
    owner: dict[tuple, tuple[int, bool]] = {}
    links: dict[int, list] = {f: [] for f in tri}
    for f, t in tri.items():
        for a, b in np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]):
            k = (a, b) if a < b else (b, a)
            o = owner.get(k)
            if o is None:
                owner[k] = (f, a < b)
            elif o[0] != f:
                same = o[1] == (a < b)                     # same direction -> flip one face
                links[f].append((o[0], same))
                links[o[0]].append((f, same))
    flip: dict[int, bool] = {}
    for start in tri:
        if start in flip:
            continue
        flip[start] = False
        stack = [start]
        while stack:
            f = stack.pop()
            for g, same in links[f]:
                if g not in flip:
                    flip[g] = flip[f] ^ same
                    stack.append(g)
    for f in tri:
        if flip[f]:
            tri[f] = tri[f][:, ::-1]
    T = np.vstack(list(tri.values()))
    if np.einsum("ij,ij->i", P[T[:, 0]], np.cross(P[T[:, 1]], P[T[:, 2]])).sum() < 0:
        for f in tri:
            tri[f] = tri[f][:, ::-1]


def _check_closed(P, tri, dom, log):
    """Gauss theorem: volume from the outward-oriented boundary triangles = domain volume."""
    T = np.vstack(list(tri.values()))
    v = float(np.einsum("ij,ij->i", P[T[:, 0]], np.cross(P[T[:, 1]], P[T[:, 2]])).sum() / 6)
    if dom.volume and (v <= 0 or abs(v - dom.volume) / dom.volume > 0.05):
        raise RuntimeError(f"Randnetz nicht geschlossen oder falsch orientiert (Volumen {v:.4g} statt "
                           f"{dom.volume:.4g} mm³).")


# ================================================================== prism layers
def _layers(P, tri, layered, spec: LayerSpec, h_wall, log, face_scale=None, stop_faces=(), repair=()) -> dict:
    """Creates the layer nodes. Returns: nodes (wall node tags), tri (wall triangles), layer_pos
    (n+1, m, 3), neighbors {face: (triangles, (moved nodes, new position))}, lateral {face: (k, 2) edges}."""
    from scipy.spatial import cKDTree
    wt = np.vstack([tri[f] for f in layered])
    wn = np.unique(wt)
    nP = len(P)
    loc = np.full(nP, -1, np.int64)
    loc[wn] = np.arange(len(wn))
    lt = loc[wt]
    W = P[wn]
    m = len(wn)
    nrm = -_vertex_normals(W, lt, m)                          # inwards (into the fluid)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-300

    # neighbouring faces (share nodes with the layer walls): rotate the normal into their plane
    others = [f for f in tri if f not in set(layered)]
    on_wall = np.zeros(nP, bool)
    on_wall[wn] = True
    touching = {f: np.unique(tri[f][on_wall[tri[f]]]) for f in others}
    touching = {f: v for f, v in touching.items() if len(v)}
    # walls without layers (hardly flowed through, fit gap): not dragged along; the layer fades to zero at the
    # shared edge (thickness 0, slope limited afterwards)
    stop_nodes = np.zeros(m, bool)
    for f in set(stop_faces) & set(touching):
        stop_nodes[loc[touching.pop(f)]] = True
    planes: dict[int, list] = {}
    for f, nodes in touching.items():
        fn = _vertex_normals(P, tri[f], nP)[nodes]
        fn /= np.linalg.norm(fn, axis=1, keepdims=True) + 1e-300
        for n, v in zip(nodes, fn):
            planes.setdefault(int(loc[n]), []).append(v)
    for i, ms in planes.items():
        n = nrm[i]
        if len(ms) == 1:
            n = n - np.dot(n, ms[0]) * ms[0]
        else:
            m1 = ms[0]
            m2 = max(ms[1:], key=lambda v: np.linalg.norm(np.cross(m1, v)))
            d = np.cross(m1, m2)
            if np.linalg.norm(d) < 1e-6:
                n = n - np.dot(n, m1) * m1
            else:
                n = d * np.sign(np.dot(d, n) or 1.0)
        nrm[i] = n / (np.linalg.norm(n) + 1e-300)

    # gap: distance to the opposite wall along the normal (probes against all boundary nodes)
    # for nodes on the edge to a neighbouring face (opening, floor) its nodes do not count: the layer
    # slides along in the plane there. All other wall nodes see the complete boundary.
    edge = np.zeros(m, bool)
    edge[list(planes)] = True
    T0 = spec.total
    # layer stack per node: in finely meshed gaps thinner in proportion to the local mesh size (same
    # layer count, first cell correspondingly smaller – the flow is faster there anyway)
    ns = np.ones(nP)
    for f in layered:
        sc = (face_scale or {}).get(f, 1.0)
        if sc < 1.0:
            np.minimum.at(ns, tri[f].ravel(), sc)
    T0n = T0 * ns[wn]
    gap = np.full(m, np.inf)
    for sel, faces_ in ((~edge, list(tri)), (edge, [f for f in tri if f not in touching])):
        if sel.any():
            gap[sel] = _ray_gap(W[sel], nrm[sel], wn[sel], P, np.vstack([tri[f] for f in faces_]), 8 * T0)
    # thickness: at most 20 % of the gap; where that drops below 15 % of the target the layer fades out (thickness 0,
    # pyramids/tetrahedra there instead of prisms). Then limit the slope between neighbours to 0.5.
    z_min = 0.15 * T0n
    thick = np.minimum(T0n, 0.2 * gap)
    thick[thick < z_min] = 0.0
    thick[stop_nodes] = 0.0
    if len(repair):                                          # reported intersection points: let the layer fade out there
        from scipy.spatial import cKDTree as _T
        near = _T(W).query_ball_point(np.asarray(repair, float), 0.3 * h_wall)
        for ids in near:
            thick[ids] = 0.0
    e = np.vstack([lt[:, [0, 1]], lt[:, [1, 2]], lt[:, [2, 0]]])
    el = np.linalg.norm(W[e[:, 0]] - W[e[:, 1]], axis=1)

    def smooth(th):
        for _ in range(200):
            new = th.copy()
            np.minimum.at(new, e[:, 0], th[e[:, 1]] + 0.5 * el)
            np.minimum.at(new, e[:, 1], th[e[:, 0]] + 0.5 * el)
            if np.allclose(new, th):
                return new
            th = new
        return th

    thick = smooth(thick)
    for it in range(30):                                     # invalid cells: reduce the thickness locally
        coll = thick <= 0
        bad = _bad_layer_cells(W, W + nrm * thick[:, None], lt, coll)
        if not bad.any():
            break
        nodes = np.unique(lt[bad])
        thick[nodes] *= 0.6
        thick[thick < 0.3 * z_min] = 0.0
        thick = smooth(thick)
    else:
        raise _LayerError(f"{int(bad.sum())} Schichtzellen bleiben ungültig")
    frac = spec.fractions()
    for it in range(12):                                     # also check the intermediate layers; invalid cells
        coll = thick <= 0                                    # let the layer fade out there instead of everything
        layer_pos = W[None] + nrm[None] * (thick[None, :, None] * frac[:, None, None])   # discard
        bad = np.zeros(len(lt), bool)
        for k in range(1, len(frac)):
            bad |= _bad_layer_cells(layer_pos[k - 1], layer_pos[k], lt, coll)
        if not bad.any():
            break
        nodes = np.unique(lt[bad])
        thick[nodes] *= 0.5
        thick[thick < 0.3 * z_min] = 0.0
        thick = smooth(thick)
    else:
        raise _LayerError(f"ungültige Zellen in den Zwischenschichten ({int(bad.sum())})")
    coll = thick <= 0
    ta = 0.5 * np.linalg.norm(np.cross(W[lt[:, 1]] - W[lt[:, 0]], W[lt[:, 2]] - W[lt[:, 0]]), axis=1)
    na = np.bincount(lt.ravel(), np.repeat(ta / 3, 3), m)
    if na[coll].sum() > 0.5 * na.sum():                       # by area, not by node count (fine = many)
        raise _LayerError("an mehr als der Hälfte der Wand ist kein Platz für Schichten")
    scale = thick / T0n

    # drag neighbouring faces along: boundary nodes -> top layer, band behind compressed with a sliding transition
    fixed = np.zeros(nP, bool)
    for f in tri:
        if f not in touching and f not in set(layered):
            fixed[tri[f].ravel()] = True                       # nodes of uninvolved faces stay
    neighbors, lateral = {}, {}
    wall_edges = {}
    for a, b in np.vstack([wt[:, [0, 1]], wt[:, [1, 2]], wt[:, [2, 0]]]):
        wall_edges[(min(a, b), max(a, b))] = (a, b)
    for f, nodes in touching.items():
        t = tri[f]
        fnodes = np.unique(t)
        inner = fnodes[~on_wall[fnodes] & ~fixed[fnodes]]
        moved = ()
        if len(inner):
            ek = loc[nodes]
            etree = cKDTree(W[ek])
            d, j = etree.query(P[inner])
            band = np.minimum(3 * thick[ek], 0.5 * np.where(np.isfinite(gap[ek]), gap[ek], np.inf))
            band = np.maximum(band, 1.5 * thick[ek])
            bj = band[j]
            w = np.where(bj > 0, np.clip(1 - d / np.where(bj > 0, bj, 1.0), 0, None), 0.0)
            pos = P[inner] + nrm[ek[j]] * (thick[ek[j]] * w)[:, None]
            keep = w > 0
            if keep.any():
                moved = (inner[keep], pos[keep])
        # edges of this face adjoining layer walls -> side faces of the prisms (quads)
        fe = np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
        q = []
        for a, b in fe:
            k = (min(a, b), max(a, b))
            if k in wall_edges:
                wa, wb = wall_edges[k]
                q.append((wb, wa))                           # wall edge reversed -> outwards
        lateral[f] = np.array(q, np.int64).reshape(-1, 2)
        neighbors[f] = (t, moved)
        # check: compressed triangles must not flip
        Pm = P.copy()
        if len(moved):
            Pm[moved[0]] = moved[1]
        Pm[wn] = layer_pos[-1]
        n0, n1 = _tri_normals(P, t), _tri_normals(Pm, t)
        if np.any(np.einsum("ij,ij->i", n0, n1) <= 0):
            raise _LayerError(f"Nachbarfläche {f} lässt sich nicht mitziehen")
    if log and scale.min() < 0.999:
        s = scale[~coll].min() if (~coll).any() else 0.0
        log(f"Wandschichten: in Spalten/Ecken bis auf {100 * s:.0f} % der Dicke verringert"
            + (f", an {100 * coll.mean():.1f} % der Wandknoten ausgelaufen (kein Platz)" if coll.any() else ""))
    return {"nodes": wn, "tri": wt, "layer_pos": layer_pos, "neighbors": neighbors, "lateral": lateral,
            "scale_min": float(scale[~coll].min()) if (~coll).any() else 0.0, "collapsed": coll}


def _ray_gap(O, D, own, P, T, reach, k=12, batch=20000):
    """Distance along the ray O + t·D (D unit vector) to the first boundary triangle from T (node tags in P),
    excluding triangles at the own node `own`. Candidates: nearest triangle centroids at sample points of the
    ray up to `reach`. Exact intersection after Möller-Trumbore. No hit -> inf."""
    from scipy.spatial import cKDTree
    A, B, C = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    tree = cKDTree((A + B + C) / 3)
    kk = min(k, len(T))
    out = np.full(len(O), np.inf)
    samples = reach * np.array([0.0, 0.03, 0.07, 0.12, 0.2, 0.3, 0.45, 0.65, 0.85, 1.0])
    for i0 in range(0, len(O), batch):
        o, d, me = O[i0:i0 + batch], D[i0:i0 + batch], own[i0:i0 + batch]
        cand = np.hstack([tree.query(o + d * s, k=kk)[1].reshape(len(o), -1) for s in samples])
        cand = np.sort(cand, axis=1)                     # remove duplicates
        dup = np.zeros_like(cand, bool)
        dup[:, 1:] = cand[:, 1:] == cand[:, :-1]
        a, b, c = A[cand], B[cand], C[cand]
        e1, e2 = b - a, c - a
        pv = np.cross(d[:, None, :], e2)
        det = np.einsum("ijk,ijk->ij", e1, pv)
        ok = np.abs(det) > 1e-14 * (np.einsum("ijk,ijk->ij", e1, e1) + 1e-300)
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        tv = o[:, None, :] - a
        u = np.einsum("ijk,ijk->ij", tv, pv) * inv
        qv = np.cross(tv, e1)
        v = np.einsum("ijk,ijk->ij", d[:, None, :].repeat(cand.shape[1], 1), qv) * inv
        t = np.einsum("ijk,ijk->ij", e2, qv) * inv
        mine = np.any(T[cand] == me[:, None, None], axis=2)
        hit = ok & ~dup & ~mine & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > 1e-9)
        out[i0:i0 + batch] = np.where(hit, t, np.inf).min(axis=1)
    return out


def _rotate_collapsed(lt, coll):
    """Rotates every triangle (orientation stays) so that faded-out nodes come first:
    1 faded out -> (a*, b, c), 2 faded out -> (a*, b*, c)."""
    c = coll[lt]
    out = lt.copy()
    for r in (1, 2):
        rot = np.roll(lt, -r, axis=1)
        cr = np.roll(c, -r, axis=1)
        cnt = c.sum(axis=1)
        need = ((cnt == 1) & ~c[:, 0] & cr[:, 0]) | ((cnt == 2) & ~(c[:, 0] & c[:, 1]) & cr[:, 0] & cr[:, 1])
        out[need] = rot[need]
    return out


def _bad_layer_cells(B, U, lt, coll):
    """Per wall triangle: True if the layer cell between bottom position B and top position U is invalid
    (prism or pyramid/tetrahedron in the fade-out). Bottom oriented outwards -> valid sub-volumes < 0."""
    r = _rotate_collapsed(lt, coll)
    cnt = coll[r].sum(axis=1)
    v = _prism_vols(B[r], U[r])
    ref = np.abs(v).max() + 1e-300
    nondeg = np.arange(3)[None, :] >= cnt[:, None]
    bad = np.any(nondeg & (v >= -1e-9 * ref), axis=1)
    tn, bn = _tri_normals(U, r), _tri_normals(B, r)
    flip = np.einsum("ij,ij->i", tn, bn) <= 0.1 * np.einsum("ij,ij->i", bn, bn)
    return bad | (flip & (cnt < 3))


# ================================================================== SU2 file
def write_su2(path, X, tets, prisms, markers: dict[str, tuple[np.ndarray, np.ndarray]], pyramids=None):
    """Writes a 3D SU2 mesh: tetrahedra (10), prisms (13), pyramids (14), boundary triangles (5) and
    quads (9). Numbering 0-based, node order as in VTK."""
    pyramids = np.zeros((0, 5), np.int64) if pyramids is None else pyramids
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("NDIME= 3\n")
        f.write(f"NELEM= {len(tets) + len(prisms) + len(pyramids)}\n")
        i0 = 0
        for code, el in ((10, tets), (13, prisms), (14, pyramids)):
            if len(el):
                np.savetxt(f, np.c_[np.full(len(el), code), el, i0 + np.arange(len(el))], fmt="%d")
                i0 += len(el)
        f.write(f"NPOIN= {len(X)}\n")
        np.savetxt(f, np.c_[X, np.arange(len(X))], fmt="%.12g %.12g %.12g %d")
        f.write(f"NMARK= {len(markers)}\n")
        for g, (t3, t4) in markers.items():
            f.write(f"MARKER_TAG= {g}\nMARKER_ELEMS= {len(t3) + len(t4)}\n")
            if len(t3):
                np.savetxt(f, np.c_[np.full(len(t3), 5), t3], fmt="%d")
            if len(t4):
                np.savetxt(f, np.c_[np.full(len(t4), 9), t4], fmt="%d")
