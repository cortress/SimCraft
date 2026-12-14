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
