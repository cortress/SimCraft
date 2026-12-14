"""3D-Druck (FDM): Hülle und Füllung im FE-Netz.

Ein Slicer druckt Wände (Wandstärke um alle Seitenflächen, auch um Bohrungen), Decklagen unter jeder nach oben
zeigenden Fläche und Bodenlagen über jeder nach unten zeigenden Fläche massiv; dazwischen liegt die Füllung.
`skin_layout` bestimmt je Tetraeder den Volumenanteil der massiven Hülle (0 = nur Füllung, 1 = nur Hülle) und für
Elemente an der Grenze den Werkstoff je Integrationspunkt.

Verfahren:
- Rand je Körper aus den Tetraeder-Außenflächen, dicht abgetastet (Abstand ≈ ein Drittel der dünnsten Hüllschicht),
  mit äußerer Normale. Suche über KD-Bäume (scipy).
- Wand: Abstand in der Layer-Ebene zur nächsten Seitenfläche ≤ Wandstärke. Bei schrägen Flächen wird der
  Normalabstand auf die Layer-Ebene umgerechnet (d / √(1 − (n·b)²)).
- Deck-/Bodenlage: senkrechter Abstand (entlang der Druckrichtung b) zur Fläche darüber bzw. darunter ≤ Lagen ×
  Schichthöhe (Strahl-Ebene-Schnitt mit den nächsten Abtastpunkten).
- Je Element 11 Prüfpunkte (Schwerpunkt, 4 Gauß-Punkte, 6 Punkte zu den Kantenmitten); Elemente mit gemischtem
  Ergebnis an allen 64 Punkten der feinen Quadratur (Steifigkeit je Punkt, siehe elements.tet10_stiffness_qp_batch).
"""
from __future__ import annotations

import numpy as np

# Prüfpunkte im Tetraeder (baryzentrisch, Ecken 0..3)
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
LEVELS = 20                       # Hüllanteil für Spannungen/Masse auf 5 % gerundet (je Stufe eine Werkstoffmatrix)


def _boundary(corners: np.ndarray, tets: np.ndarray):
    """Außenflächen einer Tetraedermenge: (Dreiecke als Knotenindizes, äußere Einheitsnormalen)."""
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
    """Abtastpunkte auf den Dreiecken mit Abstand ≈ spacing (baryzentrisches Raster je Dreieck)."""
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
    """Abstand in der Layer-Ebene zur nächsten Seitenfläche."""
    d, j = tree.query(P, k=1, workers=-1)
    q, n = S[j], NS[j]
    r = P - q
    dn = -np.einsum("ij,ij->i", r, n)                     # Tiefe unter der Fläche (innen positiv)
    lat = np.linalg.norm(r + dn[:, None] * n, axis=1)
    depth = np.where(lat <= tol, np.abs(dn), d)          # nahe der Kante: echter Abstand
    nb = np.einsum("ij,j->i", n, b)
    return depth / np.sqrt(np.maximum(1 - nb ** 2, 0.05))


def _vertical(P, tree, S, NS, b, limit, tol, k=8):
    """True, wenn in Richtung b innerhalb `limit` eine Fläche aus dem Baum liegt, die in Richtung b zeigt (n·b > 0)."""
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
    """Entscheidet für beliebige Punkte eines Körpers: liegt der Punkt in der massiven Hülle?"""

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
        # Abtastabstand: ein Drittel der dünnsten Schicht, höchstens ~3 Mio. Randpunkte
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
    """Hülle/Füllung einer Körper-Elementmenge `tets` (Tet10).

    Rückgabe (frac, mixed, skin_q):
      frac   – Hüllanteil je Element (0…1),
      mixed  – Indizes der Elemente, die die Grenze Hülle/Füllung schneiden,
      skin_q – für diese Elemente je Integrationspunkt qp (natürliche Koordinaten) True = Hülle.
    Erst 11 Prüfpunkte je Element; Elemente mit gemischtem Ergebnis werden an allen Integrationspunkten geprüft.
    So bleibt eine Hüllschicht, die ein Element nur teilweise füllt, an ihrem Ort (statt im Element verschmiert);
    das hält die Hülle entlang der Wand durchgehend steif.
    """
    corners = tets[:, :4]
    cls = SkinClassifier(nodes, corners, build_axis, ps)
    ne = len(tets)
    if cls.empty:
        return np.zeros(ne), np.zeros(0, dtype=np.int64), np.zeros((0, len(qp)), dtype=bool)
    s11 = cls(_points(nodes, corners, BARY)).reshape(ne, len(BARY))
    frac = s11.mean(axis=1)
    mixed = np.flatnonzero((frac > 0) & (frac < 1))
    bq = np.column_stack([1 - qp.sum(axis=1), qp])       # natürliche -> baryzentrische Koordinaten
    skin_q = cls(_points(nodes, corners[mixed], bq)).reshape(len(mixed), len(qp))
    w = qw / qw.sum()
    frac[mixed] = skin_q.astype(float) @ w
    if log:
        log(f"3D-Druck: Rand {cls.n_samples:,} Prüfpunkte (Abstand {cls.spacing:.2f} mm), {len(mixed):,} Elemente "
            f"an der Grenze Hülle/Füllung")
    return frac, mixed, skin_q


# ====================================================================== G-Code
_PERM = {2: (0, 1, 2), 0: (1, 2, 0), 1: (2, 0, 1)}     # Druckrichtung -> Drucker-Z
_ROT = ((1, 0), (0, 1), (-1, 0), (0, -1))                # Drehung um Drucker-Z in 90°-Schritten


class GcodeField:
    """Abgelegtes Material eines G-Codes im Druckerkoordinatensystem.

    Massive Bahnen (Wände, Deck-/Bodenlagen …) sind Quader: Mittellinie × Breite (aus dem Volumen: V / (L·h)) ×
    Schichthöhe. Ein Punkt gehört zur Hülle, wenn er in einer massiven Bahn seiner Schicht liegt (exakt, ohne
    Raster). Füllbahnen werden als Punkte mit Volumen für die örtliche Fülldichte gespeichert.
    """

    ZS = 50.0                  # Z-Streckung für die Suche: Nachbarschichten liegen weit außerhalb des Suchradius

    def __init__(self, tp):
        from scipy.spatial import cKDTree
        from .gcode import SOLID, SPARSE, OUTER
        self.tp = tp
        self.tops = tp.tops
        bot = tp.bottoms
        il_all = np.clip(np.searchsorted(self.tops, tp.a[:, 2] - 1e-6), 0, len(self.tops) - 1)
        h_all = self.tops[il_all] - bot[il_all]
        self.z0 = float(bot[il_all.min()])                        # Unterkante des Bauteils im Drucker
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
        # Stützpunkte entlang der Mittellinien (Abstand ≤ halbe Bahnbreite) für die Nachbarsuche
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
        mid, _ = self._splat(tp.a[out], tp.b[out], tp.vol[out], h_all[out], 0, 0.5)   # gleichmäßig nach Länge
        if len(mid) > 40000:
            mid = mid[np.random.default_rng(0).choice(len(mid), 40000, replace=False)]
        self.outer = mid

    @staticmethod
    def _splat(a, b, vol, h, lateral, step):
        """Punkte entlang der Bahnen mit Volumenanteil; z = Schichtmitte. lateral > 0: zusätzlich quer über die
        Bahnbreite im Abstand `lateral` (gleichmäßig, damit jede Rasterzelle ihren Anteil bekommt)."""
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
        """1, wenn der Punkt (Druckerkoordinaten) in einer massiven Bahn liegt, sonst 0."""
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
    """Summe über 3×3×3 Nachbarzellen (Rand: außerhalb 0). Eigene Umsetzung, scipy.ndimage ist nicht in der EXE."""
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
    """Abstand Punkt–Dreieck (vektorisiert, nächster Punkt nach Ericson, Real-Time Collision Detection 5.1.5)."""
    ab, ac, ap = B - A, C - A, P - A
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    bp = P - B
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    cp = P - C
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    den = np.where(np.abs(va + vb + vc) > 1e-30, va + vb + vc, 1e-30)
    v, w = vb / den, vc / den
    Q = A + v[:, None] * ab + w[:, None] * ac                       # innen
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
    """Lage des Bauteils im Drucker suchen: Druckrichtung (X/Y/Z des CAD) -> Drucker-Z, 4 Drehungen ×
    aufrecht/kopfüber, Verschiebung über die Begrenzungsbox. Maß: Abstand der Außenwand-Bahnen zur Bauteiloberfläche
    (≈ halbe Linienbreite, wenn es passt). Ein Suchbaum im CAD-System; die G-Code-Punkte werden je Lage
    zurücktransformiert. Rückgabe (Median-Abstand, Lage, 90-%-Abstand)."""
    from scipy.spatial import cKDTree
    tri, _ = _boundary(nodes, corners)
    TA, TB, TC = nodes[tri[:, 0]], nodes[tri[:, 1]], nodes[tri[:, 2]]
    tree = cKDTree((TA + TB + TC) / 3)
    rmax = float(np.max(np.linalg.norm(np.stack([TA, TB, TC]) - (TA + TB + TC) / 3, axis=2)))

    def surf_dist(P):
        """Exakter Abstand zur Oberfläche: Dreiecke, deren Schwerpunkt im Umkreis liegt (KD-Baum)."""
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
    for axis in sorted(axes, key=lambda a: a != prefer):          # bei Gleichstand die eingestellte Richtung
        for flip in (False, True):
            for rot in range(4):
                al = _Align(axis, flip, rot, np.zeros(3))
                R = al.rotate(np.eye(3))                         # al.rotate(P) = P @ R
                Qb = box @ R
                qc = 0.5 * (Qb[:, :2].min(axis=0) + Qb[:, :2].max(axis=0))
                al.t = np.array([oc[0] - qc[0], oc[1] - qc[1], field.z0 - Qb[:, 2].min()])
                d = surf_dist((O - al.t) @ R.T)
                fit = float(np.minimum(d, 3.0).mean())  # Auswahl: Mittelwert sieht auch kleine Merkmale (Schrift)
                if best is None or fit < best[0] - 1e-4:
                    best = (fit, al, float(np.median(d)), float(np.percentile(d, 90)))
    return best[2], best[1], best[3]


def gcode_layout(nodes, tets, build_axis, tp, qp, qw, log=None, auto_axis=True):
    """Hülle/Füllung aller gedruckten Elemente aus einem G-Code.

    Rückgabe wie skin_layout, dazu 'infill' (örtliche Fülldichte in % je Element) und 'info'.
    Hüllanteil je Punkt = Dichte der massiven Bahnen (0…1, auf Zehntel gerundet); Fülldichte je Element aus den
    Füllbahnen in Zellen von etwa 2,5 Bahnabständen (geglättet über 3×3×3 Zellen).
    """
    fld = getattr(tp, "_field", None)
    if fld is None:
        fld = tp._field = GcodeField(tp)
    corners = tets[:, :4]
    score, al, p90 = align_gcode(fld, nodes, corners, (0, 1, 2) if auto_axis else (build_axis,), build_axis)
    ne = len(tets)
    # Vorsieben mit 11 Punkten: nur Elemente ganz ohne massive Bahn sind sicher reine Füllung. Alle anderen an den
    # 64 Integrationspunkten prüfen – zwischen echten Bahnen bleiben Lücken (rein „massive“ Elemente sind meist nur
    # zu ~90 % gefüllt).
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
    # örtliche Fülldichte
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
        rr = np.where(denf > 0.05 * R ** 3, numf / denf, r_glob)     # Summen über 27 Zellen
    infill = np.clip(rr.ravel()[cell(C)], 0.0, 1.0) * 100
    info = {"score": score, "p90": p90, "align": al.describe(), "axis": al.axis, "r_glob": 100 * r_glob, "cell": R,
            "vol_gcode": fld.vol_total, "name": tp.name, "describe": tp.describe(),
            "pattern": meta.get("pattern")}
    if log:
        log(f"G-Code {tp.name}: Druckrichtung {'XYZ'[al.axis]}, Lage {al.describe()}, Abstand Außenwand–Oberfläche Median {score:.2f} mm "
            f"(90 % < {p90:.2f} mm); Hülle {100 * (frac @ vol) / vol.sum():.0f} %, Füllung Ø {100 * r_glob:.0f} %")
    return {"frac": frac, "mixed": mixed, "skin_q": skin_q, "infill": infill, "info": info}
