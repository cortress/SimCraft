"""3D printing (FDM): shell and infill in the FE mesh.

A slicer prints walls (wall thickness around all side faces, also around holes), top layers below every upward
facing face and bottom layers above every downward facing face as solid; the infill lies in between.
`skin_layout` determines per tetrahedron the volume share of the solid shell (0 = infill only, 1 = shell only) and,
for elements at the boundary, the material per integration point.

Method:
- Boundary per body from the outer tetrahedron faces, densely sampled (spacing ≈ a third of the thinnest shell
  layer), with outward normal. Search via KD trees (scipy).
- Wall: distance in the layer plane to the nearest side face ≤ wall thickness. For inclined faces the normal
  distance is converted to the layer plane (d / √(1 − (n·b)²)).
- Top/bottom layer: perpendicular distance (along the print direction b) to the face above or below ≤ layers ×
  layer height (ray-plane intersection with the nearest sample points).
- Per element 11 test points (centroid, 4 Gauss points, 6 points towards the edge midpoints); elements with a mixed
  result at all 64 points of the fine quadrature (stiffness per point, see elements.tet10_stiffness_qp_batch).
"""
from __future__ import annotations

import numpy as np

# test points in the tetrahedron (barycentric, corners 0..3)
_G = (0.5854101966249685, 0.1381966011250105)


def _sample_bary() -> np.ndarray:
    pts = [np.full(4, 0.25)]
    for i in range(4):
        w = np.full(4, _G[1])
        w[i] = _G[0]
        pts.append(w)
    for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)):
        m = np.zeros(4)
        m[a] = m[b] = 0.5
        pts.append(0.5 * m + 0.5 * np.full(4, 0.25))
    return np.array(pts)


BARY = _sample_bary()
LEVELS = 20                       # shell share for stresses/mass rounded to 5 % (one material matrix per step)


def _boundary(corners: np.ndarray, tets: np.ndarray):
    """Outer faces of a set of tetrahedra: (triangles as node indices, outward unit normals)."""
    faces = np.concatenate([tets[:, [1, 2, 3]], tets[:, [0, 3, 2]], tets[:, [0, 1, 3]], tets[:, [0, 2, 1]]])
    opp = np.concatenate([tets[:, 0], tets[:, 1], tets[:, 2], tets[:, 3]])
    key = np.sort(faces, axis=1)
    _, idx, cnt = np.unique(key, axis=0, return_index=True, return_counts=True)
    one = idx[cnt == 1]
    tri, o = faces[one], opp[one]
    a, b, c = corners[tri[:, 0]], corners[tri[:, 1]], corners[tri[:, 2]]
    n = np.cross(b - a, c - a)
    flip = np.einsum("ij,ij->i", n, (a + b + c) / 3 - corners[o]) < 0
    n[flip] *= -1
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-300
    return tri, n


def _sample_surface(X: np.ndarray, tri: np.ndarray, normals: np.ndarray, spacing: float):
    """Sample points on the triangles with spacing ≈ spacing (barycentric grid per triangle)."""
    a, b, c = X[tri[:, 0]], X[tri[:, 1]], X[tri[:, 2]]
    edge = np.maximum.reduce([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1),
                              np.linalg.norm(a - c, axis=1)])
    k = np.clip(np.ceil(edge / spacing).astype(int), 1, 200)
    P, N = [], []
    for kk in np.unique(k):
        sel = k == kk
        ii, jj = np.meshgrid(np.arange(kk + 1), np.arange(kk + 1), indexing="ij")
        m = ii + jj <= kk
        u = (ii[m] / kk)[None, :, None]
        v = (jj[m] / kk)[None, :, None]
        A, B, C = a[sel][:, None, :], b[sel][:, None, :], c[sel][:, None, :]
        pts = A + u * (B - A) + v * (C - A)
        P.append(pts.reshape(-1, 3))
        N.append(np.repeat(normals[sel], pts.shape[1], axis=0))
    return np.concatenate(P), np.concatenate(N)


def _wall_depth(P, tree, S, NS, b, tol):
    """Distance in the layer plane to the nearest side face."""
    d, j = tree.query(P, k=1, workers=-1)
    q, n = S[j], NS[j]
    r = P - q
    dn = -np.einsum("ij,ij->i", r, n)                     # depth below the face (positive inside)
    lat = np.linalg.norm(r + dn[:, None] * n, axis=1)
    depth = np.where(lat <= tol, np.abs(dn), d)          # close to the edge: true distance
    nb = np.einsum("ij,j->i", n, b)
    return depth / np.sqrt(np.maximum(1 - nb ** 2, 0.05))


def _vertical(P, tree, S, NS, b, limit, tol, k=8):
    """True if within `limit` in direction b there is a face from the tree that points in direction b (n·b > 0)."""
    k = min(k, len(S))
    _, J = tree.query(P, k=k, workers=-1)
    if k == 1:
        J = J[:, None]
    hit = np.zeros(len(P), dtype=bool)
    for c in range(J.shape[1]):
        q, n = S[J[:, c]], NS[J[:, c]]
        bn = n @ b
        t = np.einsum("ij,ij->i", q - P, n) / np.where(bn > 1e-6, bn, np.inf)
        foot = P + t[:, None] * b
        ok = (bn > 1e-6) & (t >= -tol) & (t <= limit) & (np.linalg.norm(foot - q, axis=1) <= 3 * tol)
        hit |= ok
    return hit


class SkinClassifier:
    """Decides for arbitrary points of a body: does the point lie in the solid shell?"""

    def __init__(self, nodes: np.ndarray, corners: np.ndarray, build_axis: int, ps):
        from scipy.spatial import cKDTree
        self.ps = ps
        self.b = np.zeros(3)
        self.b[build_axis] = 1.0
        X = nodes
        tri, nrm = _boundary(X, corners)
        thick = [x for x in (ps.wall, ps.top, ps.bottom) if x > 0]
        self.empty = not thick
        if self.empty:
            return
        # sampling spacing: a third of the thinnest layer, at most ~3 million boundary points
        area = 0.5 * np.linalg.norm(np.cross(X[tri[:, 1]] - X[tri[:, 0]], X[tri[:, 2]] - X[tri[:, 0]]), axis=1).sum()
        self.spacing = max(min(thick) / 3, np.sqrt(area / 3e6), 1e-3)
        S, NS = _sample_surface(X, tri, nrm, self.spacing)
        self.n_samples = len(S)
        self.tol = 1.5 * self.spacing
        nb = NS @ self.b
        side = np.abs(nb) < 0.95
        self.side = (cKDTree(S[side]), S[side], NS[side]) if ps.wall > 0 and side.any() else None
        self.caps = []
        for sel, lim, sgn in ((nb > 0.05, ps.top, 1.0), (nb < -0.05, ps.bottom, -1.0)):
            if lim > 0 and sel.any():
                self.caps.append((cKDTree(S[sel]), S[sel], NS[sel], lim, sgn))

    def __call__(self, P: np.ndarray) -> np.ndarray:
        skin = np.zeros(len(P), dtype=bool)
        if self.empty:
            return skin
        if self.side is not None:
            tree, S, NS = self.side
            skin |= _wall_depth(P, tree, S, NS, self.b, self.tol) <= self.ps.wall
        for tree, S, NS, lim, sgn in self.caps:
            rest = ~skin
            if rest.any():
                skin[rest] |= _vertical(P[rest], tree, S, NS, self.b * sgn, lim, self.tol)
        return skin


def _points(nodes, corners, bary):
    return np.einsum("sk,ekj->esj", bary, nodes[corners]).reshape(-1, 3)


def skin_layout(nodes: np.ndarray, tets: np.ndarray, build_axis: int, ps, qp: np.ndarray, qw: np.ndarray, log=None):
    """Shell/infill of a body element set `tets` (Tet10).

    Returns (frac, mixed, skin_q):
      frac   – shell share per element (0…1),
      mixed  – indices of the elements that cut the shell/infill boundary,
      skin_q – for these elements per integration point qp (natural coordinates) True = shell.
    First 11 test points per element; elements with a mixed result are checked at all integration points.
    So a shell layer that fills an element only partly stays in place (instead of being smeared over the element);
    this keeps the shell continuously stiff along the wall.
    """
    corners = tets[:, :4]
    cls = SkinClassifier(nodes, corners, build_axis, ps)
    ne = len(tets)
    if cls.empty:
        return np.zeros(ne), np.zeros(0, dtype=np.int64), np.zeros((0, len(qp)), dtype=bool)
    s11 = cls(_points(nodes, corners, BARY)).reshape(ne, len(BARY))
    frac = s11.mean(axis=1)
    mixed = np.flatnonzero((frac > 0) & (frac < 1))
    bq = np.column_stack([1 - qp.sum(axis=1), qp])       # natural -> barycentric coordinates
    skin_q = cls(_points(nodes, corners[mixed], bq)).reshape(len(mixed), len(qp))
    w = qw / qw.sum()
    frac[mixed] = skin_q.astype(float) @ w
    if log:
        log(f"3D-Druck: Rand {cls.n_samples:,} Prüfpunkte (Abstand {cls.spacing:.2f} mm), {len(mixed):,} Elemente "
            f"an der Grenze Hülle/Füllung")
    return frac, mixed, skin_q


# ====================================================================== G-code
_PERM = {2: (0, 1, 2), 0: (1, 2, 0), 1: (2, 0, 1)}     # print direction -> printer Z
_ROT = ((1, 0), (0, 1), (-1, 0), (0, -1))                # rotation about printer Z in 90° steps


class GcodeField:
    """Deposited material of a G-code in the printer coordinate system.

    Solid paths (walls, top/bottom layers …) are boxes: centre line × width (from the volume: V / (L·h)) ×
    layer height. A point belongs to the shell if it lies in a solid path of its layer (exact, without
    a grid). Infill paths are stored as points with volume for the local infill density.
    """

    ZS = 50.0                  # Z stretch for the search: neighbouring layers lie far outside the search radius

    def __init__(self, tp):
        from scipy.spatial import cKDTree
        from .gcode import SOLID, SPARSE, OUTER
        self.tp = tp
        self.tops = tp.tops
        bot = tp.bottoms
        il_all = np.clip(np.searchsorted(self.tops, tp.a[:, 2] - 1e-6), 0, len(self.tops) - 1)
        h_all = self.tops[il_all] - bot[il_all]
        self.z0 = float(bot[il_all.min()])                        # bottom edge of the part in the printer
        self.mid = 0.5 * (self.tops + bot)
        sel = np.flatnonzero((tp.kind == SOLID) | (tp.kind == OUTER))
        a, b = tp.a[sel, :2], tp.b[sel, :2]
        d = b - a
        Ls = np.hypot(d[:, 0], d[:, 1])
        ok = Ls > 1e-3
        sel, a, b, d, Ls = sel[ok], a[ok], b[ok], d[ok], Ls[ok]
        width = np.clip(tp.vol[sel] / (Ls * h_all[sel]), 0.05, 2.0)
        self.sa, self.sd, self.sL, self.sw = a, d / Ls[:, None], Ls, width
        self.sil = il_all[sel]
        # support points along the centre lines (spacing ≤ half the path width) for the neighbour search
        step = np.maximum(0.5 * width, 0.05)
        n = np.maximum(1, np.ceil(Ls / step).astype(np.int64)) + 1
        idx = np.repeat(np.arange(len(sel)), n)
        start = np.repeat(np.cumsum(n) - n, n)
        t = (np.arange(idx.size) - start) / (n[idx] - 1).clip(min=1)
        P = a[idx] + (t * Ls[idx])[:, None] * self.sd[idx]
        self.sid = idx
        self.tree = cKDTree(np.column_stack([P, self.mid[self.sil[idx]] * self.ZS]))
        self.radius = float(np.sqrt((0.5 * step.max()) ** 2 + (0.5 * width.max()) ** 2)) + 1e-6
        sp = np.flatnonzero(tp.kind == SPARSE)
        self.sparse_pts, self.sparse_vol = self._splat(tp.a[sp], tp.b[sp], tp.vol[sp], h_all[sp], 0, 0.5)
        self.vol_total = float(tp.vol.sum())
        self.vol_sparse = float(tp.vol[sp].sum())
        out = tp.kind == OUTER
        if not out.any():
            out = tp.kind == SOLID
        mid, _ = self._splat(tp.a[out], tp.b[out], tp.vol[out], h_all[out], 0, 0.5)   # uniform by length
        if len(mid) > 40000:
            mid = mid[np.random.default_rng(0).choice(len(mid), 40000, replace=False)]
        self.outer = mid

    @staticmethod
    def _splat(a, b, vol, h, lateral, step):
        """Points along the paths with volume share; z = layer centre. lateral > 0: additionally across the
        path width at spacing `lateral` (uniform, so that every grid cell gets its share)."""
        if not len(a):
            return np.zeros((0, 3)), np.zeros(0)
        d = b - a
        L = np.linalg.norm(d[:, :2], axis=1)
        n = np.maximum(1, np.ceil(L / step).astype(np.int64))
        idx = np.repeat(np.arange(len(a)), n)
        start = np.repeat(np.cumsum(n) - n, n)
        t = (np.arange(idx.size) - start + 0.5) / n[idx]
        P = a[idx] + t[:, None] * d[idx]
        P[:, 2] -= 0.5 * h[idx]
        w = vol[idx] / n[idx]
        if lateral:
            width = np.minimum(vol / np.maximum(L * h, 1e-9), 3.0)
            nl = max(1, int(np.ceil(np.percentile(width, 95) / lateral)))
            nrm = np.column_stack([-d[:, 1], d[:, 0], np.zeros(len(d))]) / np.maximum(L, 1e-9)[:, None]
            offs = (np.arange(nl) + 0.5) / nl - 0.5
            P = np.concatenate([P + (o * width[idx])[:, None] * nrm[idx] for o in offs])
            w = np.tile(w / nl, nl)
        return P, w

    def solid(self, Q, k=12):
        """1 if the point (printer coordinates) lies in a solid path, otherwise 0."""
        out = np.zeros(len(Q))
        il = np.searchsorted(self.tops, Q[:, 2])
        ok = np.flatnonzero((Q[:, 2] > self.z0 - 1e-6) & (il < len(self.tops)))
        if not len(ok) or not len(self.sid):
            return out
        il = il[ok]
        q = Q[ok, :2]
        _, J = self.tree.query(np.column_stack([q, self.mid[il] * self.ZS]), k=k,
                               distance_upper_bound=self.radius, workers=-1)
        hit = np.zeros(len(ok), dtype=bool)
        n_s = len(self.sid)
        for c in range(J.shape[1]):
            j = J[:, c]
            valid = j < n_s
            if not valid.any():
                break
            r = np.flatnonzero(valid & ~hit)
            s = self.sid[j[r]]
            rel = q[r] - self.sa[s]
            along = np.einsum("ij,ij->i", rel, self.sd[s])
            perp = np.abs(rel[:, 0] * self.sd[s, 1] - rel[:, 1] * self.sd[s, 0])
            inside = (along >= 0) & (along <= self.sL[s]) & (perp <= 0.5 * self.sw[s]) & (self.sil[s] == il[r])
            hit[r[inside]] = True
        out[ok] = hit
        return out


def _box3(a):
    """Sum over 3×3×3 neighbour cells (boundary: 0 outside). Own implementation; scipy.ndimage is not in the EXE."""
    p = np.pad(a, 1)
    out = np.zeros_like(a)
    sx, sy, sz = a.shape
    for i in range(3):
        for j in range(3):
            for k in range(3):
                out += p[i:i + sx, j:j + sy, k:k + sz]
    return out


class _Align:
    def __init__(self, axis, flip, rot, t):
        self.axis, self.flip, self.rot, self.t = axis, flip, rot, t

    def rotate(self, P):
        Q = P[:, _PERM[self.axis]].copy()
        if self.flip:
            Q[:, 1] *= -1
            Q[:, 2] *= -1
        c, s = _ROT[self.rot]
        return np.column_stack([c * Q[:, 0] - s * Q[:, 1], s * Q[:, 0] + c * Q[:, 1], Q[:, 2]])

    def __call__(self, P):
        return self.rotate(P) + self.t

    def describe(self):
        txt = [f"gedreht {90 * self.rot}°"] if self.rot else []
        if self.flip:
            txt.append("kopfüber")
        return ", ".join(txt) or "wie im CAD"


def _pt_tri_dist(P, A, B, C):
    """Point–triangle distance (vectorised, closest point after Ericson, Real-Time Collision Detection 5.1.5)."""
    ab, ac, ap = B - A, C - A, P - A
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    bp = P - B
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    cp = P - C
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    den = np.where(np.abs(va + vb + vc) > 1e-30, va + vb + vc, 1e-30)
    v, w = vb / den, vc / den
    Q = A + v[:, None] * ab + w[:, None] * ac                       # inside
    with np.errstate(divide="ignore", invalid="ignore"):
        cases = [
            ((d1 <= 0) & (d2 <= 0), A),
            ((d3 >= 0) & (d4 <= d3), B),
            ((d6 >= 0) & (d5 <= d6), C),
            ((vc <= 0) & (d1 >= 0) & (d3 <= 0), A + (d1 / (d1 - d3))[:, None] * ab),
            ((vb <= 0) & (d2 >= 0) & (d6 <= 0), A + (d2 / (d2 - d6))[:, None] * ac),
            ((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0),
             B + ((d4 - d3) / ((d4 - d3) + (d5 - d6)))[:, None] * (C - B)),
        ]
    done = np.zeros(len(P), dtype=bool)
    for mask, pt in cases:
        m = mask & ~done
        Q[m] = pt[m]
        done |= m
    return np.linalg.norm(P - Q, axis=1)


def align_gcode(field: GcodeField, nodes, corners, axes=(0, 1, 2), prefer=2):
    """Search the placement of the part in the printer: print direction (X/Y/Z of the CAD) -> printer Z, 4 rotations ×
    upright/upside down, offset via the bounding box. Measure: distance of the outer-wall paths to the part surface
    (≈ half the line width when it fits). One search tree in the CAD system; the G-code points are transformed back per
    placement. Returns (median distance, placement, 90 % distance)."""
    from scipy.spatial import cKDTree
    tri, _ = _boundary(nodes, corners)
    TA, TB, TC = nodes[tri[:, 0]], nodes[tri[:, 1]], nodes[tri[:, 2]]
    tree = cKDTree((TA + TB + TC) / 3)
    rmax = float(np.max(np.linalg.norm(np.stack([TA, TB, TC]) - (TA + TB + TC) / 3, axis=2)))

    def surf_dist(P):
        """Exact distance to the surface: triangles whose centroid lies within the radius (KD tree)."""
        d0, j0 = tree.query(P, workers=-1)
        best = _pt_tri_dist(P, TA[j0], TB[j0], TC[j0])
        cand = tree.query_ball_point(P, best + rmax, workers=-1)
        lens = np.array([len(c) for c in cand])
        if lens.sum():
            rows = np.repeat(np.arange(len(P)), lens)
            cols = np.concatenate([np.asarray(c, dtype=np.int64) for c in cand if len(c)])
            dd = _pt_tri_dist(P[rows], TA[cols], TB[cols], TC[cols])
            np.minimum.at(best, rows, dd)
        return best

    O = field.outer
    if len(O) > 15000:
        O = O[np.random.default_rng(0).choice(len(O), 15000, replace=False)]
    oc = 0.5 * (O[:, :2].min(axis=0) + O[:, :2].max(axis=0))
    lo, hi = nodes[tri].reshape(-1, 3).min(axis=0), nodes[tri].reshape(-1, 3).max(axis=0)
    box = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    best = None
    for axis in sorted(axes, key=lambda a: a != prefer):          # on a tie the configured direction
        for flip in (False, True):
            for rot in range(4):
                al = _Align(axis, flip, rot, np.zeros(3))
                R = al.rotate(np.eye(3))                         # al.rotate(P) = P @ R
                Qb = box @ R
                qc = 0.5 * (Qb[:, :2].min(axis=0) + Qb[:, :2].max(axis=0))
                al.t = np.array([oc[0] - qc[0], oc[1] - qc[1], field.z0 - Qb[:, 2].min()])
                d = surf_dist((O - al.t) @ R.T)
                fit = float(np.minimum(d, 3.0).mean())  # selection: the mean also sees small features (lettering)
                if best is None or fit < best[0] - 1e-4:
                    best = (fit, al, float(np.median(d)), float(np.percentile(d, 90)))
    return best[2], best[1], best[3]


def gcode_layout(nodes, tets, build_axis, tp, qp, qw, log=None, auto_axis=True):
    """Shell/infill of all printed elements from a G-code.

    Returns as skin_layout, plus 'infill' (local infill density in % per element) and 'info'.
    Shell share per point = density of the solid paths (0…1, rounded to tenths); infill density per element from the
    infill paths in cells of about 2.5 path spacings (smoothed over 3×3×3 cells).
    """
    fld = getattr(tp, "_field", None)
    if fld is None:
        fld = tp._field = GcodeField(tp)
    corners = tets[:, :4]
    score, al, p90 = align_gcode(fld, nodes, corners, (0, 1, 2) if auto_axis else (build_axis,), build_axis)
    ne = len(tets)
    # pre-screen with 11 points: only elements without any solid path are surely pure infill. Check all others at the
    # 64 integration points – gaps remain between real paths (purely "solid" elements are mostly only
    # ~90 % filled).
    s11 = fld.solid(al(_points(nodes, corners, BARY))).reshape(ne, len(BARY))
    frac = s11.mean(axis=1)
    cand = np.flatnonzero(s11.max(axis=1) > 0)
    bq = np.column_stack([1 - qp.sum(axis=1), qp])
    w = qw / qw.sum()
    sq = np.empty((len(cand), len(qp)))
    for c in range(0, len(cand), 20000):
        m = cand[c:c + 20000]
        sq[c:c + len(m)] = fld.solid(al(_points(nodes, corners[m], bq))).reshape(len(m), -1)
    frac[cand] = sq @ w
    part = sq.min(axis=1) != sq.max(axis=1)
    mixed, skin_q = cand[part], sq[part]
    # local infill density
    X = nodes[corners]
    vol = np.abs(np.einsum("ij,ij->i", np.cross(X[:, 1] - X[:, 0], X[:, 2] - X[:, 0]), X[:, 3] - X[:, 0])) / 6
    core = vol * (1 - frac)
    meta = tp.meta
    r_glob = fld.vol_sparse / max(core.sum(), 1e-9)
    if meta.get("density") is not None and r_glob <= 0:
        r_glob = meta["density"] / 100
    R = float(np.clip(2.5 * 0.45 / max(r_glob, 0.05), 2.0, 8.0))
    C = al(X.mean(axis=1))
    lo = np.minimum(C.min(axis=0), fld.sparse_pts.min(axis=0) if len(fld.sparse_pts) else C.min(axis=0)) - R
    hi = np.maximum(C.max(axis=0), fld.sparse_pts.max(axis=0) if len(fld.sparse_pts) else C.max(axis=0)) + R
    shape = tuple(int(np.ceil((hi[i] - lo[i]) / R)) + 1 for i in range(3))

    def cell(P):
        I = np.floor((P - lo) / R).astype(np.int64)
        I = np.clip(I, 0, np.array(shape) - 1)
        return (I[:, 0] * shape[1] + I[:, 1]) * shape[2] + I[:, 2]

    n_cells = shape[0] * shape[1] * shape[2]
    num = np.bincount(cell(fld.sparse_pts), weights=fld.sparse_vol, minlength=n_cells).reshape(shape) \
        if len(fld.sparse_pts) else np.zeros(shape)
    den = np.bincount(cell(C), weights=core, minlength=n_cells).reshape(shape)
    numf, denf = _box3(num), _box3(den)
    with np.errstate(invalid="ignore", divide="ignore"):
        rr = np.where(denf > 0.05 * R ** 3, numf / denf, r_glob)     # sums over 27 cells
    infill = np.clip(rr.ravel()[cell(C)], 0.0, 1.0) * 100
    info = {"score": score, "p90": p90, "align": al.describe(), "axis": al.axis, "r_glob": 100 * r_glob, "cell": R,
            "vol_gcode": fld.vol_total, "name": tp.name, "describe": tp.describe(),
            "pattern": meta.get("pattern")}
    if log:
        log(f"G-Code {tp.name}: Druckrichtung {'XYZ'[al.axis]}, Lage {al.describe()}, Abstand Außenwand–Oberfläche Median {score:.2f} mm "
            f"(90 % < {p90:.2f} mm); Hülle {100 * (frac @ vol) / vol.sum():.0f} %, Füllung Ø {100 * r_glob:.0f} %")
    return {"frac": frac, "mixed": mixed, "skin_q": skin_q, "infill": infill, "info": info}
