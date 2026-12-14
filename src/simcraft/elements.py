"""Element-Kernel (Numba, parallel): Tet10-Volumen und Tri6-Flaechen.

Knotenreihenfolge wie gmsh:
  Tet10: Ecken 0..3, Mitten (0,1) (1,2) (2,0) (3,0) (3,2) (3,1)
  Tri6:  Ecken 0..2, Mitten (0,1) (1,2) (2,0)
"""
from __future__ import annotations

import numpy as np
from numba import njit, prange

TET_EDGES = np.array([[0, 1], [1, 2], [2, 0], [3, 0], [3, 2], [3, 1]], dtype=np.int64)
TRI_EDGES = np.array([[0, 1], [1, 2], [2, 0]], dtype=np.int64)


# ---------------------------------------------------------------- Quadratur
def _gauss01(n):
    x, w = np.polynomial.legendre.leggauss(n)
    return 0.5 * (x + 1.0), 0.5 * w


def tet_rule_collapsed(n):
    """Kollabierte Gauss-Regel auf dem Referenztetraeder (Volumen 1/6)."""
    g, w = _gauss01(n)
    pts, wts = [], []
    for i in range(n):
        for j in range(n):
            for k in range(n):
                u, v, s = g[i], g[j], g[k]
                x = u
                y = v * (1 - u)
                z = s * (1 - u) * (1 - v)
                pts.append((x, y, z))
                wts.append(w[i] * w[j] * w[k] * (1 - u) ** 2 * (1 - v))
    return np.array(pts), np.array(wts)


def tri_rule_collapsed(n):
    g, w = _gauss01(n)
    pts, wts = [], []
    for i in range(n):
        for j in range(n):
            u, v = g[i], g[j]
            pts.append((u, v * (1 - u)))
            wts.append(w[i] * w[j] * (1 - u))
    return np.array(pts), np.array(wts)


_a, _b = 0.5854101966249685, 0.1381966011250105
TET4_P = np.array([[_b, _b, _b], [_a, _b, _b], [_b, _a, _b], [_b, _b, _a]])
TET4_W = np.full(4, 1.0 / 24.0)
TETM_P, TETM_W = tet_rule_collapsed(4)   # exakt bis Grad 7 -> Massenmatrix
TRI_P, TRI_W = tri_rule_collapsed(4)

# Natuerliche Koordinaten der 10 Knoten (fuer Spannungsrueckrechnung)
_corner = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float64)
TET_NODE_P = np.vstack([_corner, 0.5 * (_corner[TET_EDGES[:, 0]] + _corner[TET_EDGES[:, 1]])])


# ------------------------------------------------------------ Ansatzfunktionen
@njit(cache=True)
def tet10_N(p):
    L = np.empty(4)
    L[1], L[2], L[3] = p[0], p[1], p[2]
    L[0] = 1.0 - p[0] - p[1] - p[2]
    N = np.empty(10)
    for i in range(4):
        N[i] = L[i] * (2.0 * L[i] - 1.0)
    e = ((0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1))
    for k in range(6):
        N[4 + k] = 4.0 * L[e[k][0]] * L[e[k][1]]
    return N


@njit(cache=True)
def tet10_dN(p):
    """Ableitungen nach (xi, eta, zeta): (10, 3)."""
    L = np.empty(4)
    L[1], L[2], L[3] = p[0], p[1], p[2]
    L[0] = 1.0 - p[0] - p[1] - p[2]
    dL = np.zeros((4, 3))
    dL[0, 0] = dL[0, 1] = dL[0, 2] = -1.0
    dL[1, 0] = 1.0
    dL[2, 1] = 1.0
    dL[3, 2] = 1.0
    dNL = np.zeros((10, 4))
    for i in range(4):
        dNL[i, i] = 4.0 * L[i] - 1.0
    e = ((0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1))
    for k in range(6):
        a, b = e[k]
        dNL[4 + k, a] = 4.0 * L[b]
        dNL[4 + k, b] = 4.0 * L[a]
    return dNL @ dL


@njit(cache=True)
def tri6_N(p):
    L0 = 1.0 - p[0] - p[1]
    L1, L2 = p[0], p[1]
    N = np.empty(6)
    N[0] = L0 * (2 * L0 - 1)
    N[1] = L1 * (2 * L1 - 1)
    N[2] = L2 * (2 * L2 - 1)
    N[3] = 4 * L0 * L1
    N[4] = 4 * L1 * L2
    N[5] = 4 * L2 * L0
    return N


@njit(cache=True)
def tri6_dN(p):
    L0 = 1.0 - p[0] - p[1]
    L1, L2 = p[0], p[1]
    d = np.empty((6, 2))
    d[0, 0] = d[0, 1] = -(4 * L0 - 1)
    d[1, 0], d[1, 1] = 4 * L1 - 1, 0.0
    d[2, 0], d[2, 1] = 0.0, 4 * L2 - 1
    d[3, 0], d[3, 1] = 4 * (L0 - L1), -4 * L1
    d[4, 0], d[4, 1] = 4 * L2, 4 * L1
    d[5, 0], d[5, 1] = -4 * L2, 4 * (L0 - L2)
    return d


# ------------------------------------------------------------- Hilfsfunktionen
@njit(cache=True)
def _jac(X, dN):
    J = X.T @ dN                      # (3,3): dx/dxi
    det = np.linalg.det(J)
    inv = np.linalg.inv(J)
    return det, dN @ inv              # dN/dx (10,3)


@njit(cache=True)
def elastic_D(E, nu):
    D = np.zeros((6, 6))
    lam = E * nu / ((1 + nu) * (1 - 2 * nu))
    mu = E / (2 * (1 + nu))
    for i in range(3):
        for j in range(3):
            D[i, j] = lam
        D[i, i] = lam + 2 * mu
        D[3 + i, 3 + i] = mu
    return D


@njit(cache=True)
def _B(dNx):
    """Dehnungs-Verschiebungs-Matrix (6, 30), Voigt: xx yy zz xy yz zx."""
    B = np.zeros((6, 30))
    for i in range(10):
        dx, dy, dz = dNx[i, 0], dNx[i, 1], dNx[i, 2]
        c = 3 * i
        B[0, c] = dx
        B[1, c + 1] = dy
        B[2, c + 2] = dz
        B[3, c] = dy
        B[3, c + 1] = dx
        B[4, c + 1] = dz
        B[4, c + 2] = dy
        B[5, c] = dz
        B[5, c + 2] = dx
    return B


# ------------------------------------------------------ Elementmatrizen (Batch)
@njit(parallel=True, cache=True)
def tet10_stiffness_batch(nodes, tets, Dm, mi, qp, qw, out):
    n = tets.shape[0]
    for e in prange(n):
        X = nodes[tets[e]]
        D = Dm[mi[e]]
        K = np.zeros((30, 30))
        for q in range(qp.shape[0]):
            det, dNx = _jac(X, tet10_dN(qp[q]))
            B = _B(dNx)
            K += (B.T @ (D @ B)) * (det * qw[q])
        out[e] = K


@njit(parallel=True, cache=True)
def tet10_stiffness_qp_batch(nodes, tets, Dm, miq, qp, qw, out):
    """Wie tet10_stiffness_batch, aber Werkstoff je Integrationspunkt (miq: (ne, nq)) – für Elemente, die die
    Grenze zweier Werkstoffe schneiden (3D-Druck: Hülle/Füllung)."""
    n = tets.shape[0]
    for e in prange(n):
        X = nodes[tets[e]]
        K = np.zeros((30, 30))
        for q in range(qp.shape[0]):
            det, dNx = _jac(X, tet10_dN(qp[q]))
            B = _B(dNx)
            K += (B.T @ (Dm[miq[e, q]] @ B)) * (det * qw[q])
        out[e] = K


@njit(parallel=True, cache=True)
def tet10_scalar_qp_batch(nodes, tets, coefq, qp, qw, out):
    """Wärmeleitung mit Leitfähigkeit je Integrationspunkt (coefq: (ne, nq)) – 3D-Druck, Grenze Hülle/Füllung."""
    n = tets.shape[0]
    for e in prange(n):
        X = nodes[tets[e]]
        K = np.zeros((10, 10))
        for q in range(qp.shape[0]):
            dN = tet10_dN(qp[q])
            J = X.T @ dN
            det = np.linalg.det(J)
            dNx = dN @ np.linalg.inv(J)
            K += (dNx @ dNx.T) * (coefq[e, q] * det * qw[q])
        out[e] = K


@njit(parallel=True, cache=True)
def tet10_thermal_strain_load_qp(nodes, tets, Dm, miq, alpha, dT, qp, qw):
    """Wie tet10_thermal_strain_load, Werkstoff je Integrationspunkt (passend zu tet10_stiffness_qp_batch)."""
    n = tets.shape[0]
    out = np.zeros((n, 30))
    for e in prange(n):
        X = nodes[tets[e]]
        Te = dT[tets[e]]
        for q in range(qp.shape[0]):
            det, dNx = _jac(X, tet10_dN(qp[q]))
            t = tet10_N(qp[q]) @ Te
            eps = np.zeros(6)
            eps[0] = eps[1] = eps[2] = alpha[e] * t
            out[e] += (_B(dNx).T @ (Dm[miq[e, q]] @ eps)) * (det * qw[q])
    return out


@njit(parallel=True, cache=True)
def tet10_scalar_batch(nodes, tets, coef, kind, qp, qw, out):
    """kind 0: Waermeleitung coef*int(gradN.gradN); kind 1: Masse coef*int(N N)."""
    n = tets.shape[0]
    for e in prange(n):
        X = nodes[tets[e]]
        K = np.zeros((10, 10))
        for q in range(qp.shape[0]):
            dN = tet10_dN(qp[q])
            J = X.T @ dN
            det = np.linalg.det(J)
            if kind == 0:
                dNx = dN @ np.linalg.inv(J)
                K += (dNx @ dNx.T) * (coef[e] * det * qw[q])
            else:
                N = tet10_N(qp[q])
                K += np.outer(N, N) * (coef[e] * det * qw[q])
        out[e] = K


@njit(parallel=True, cache=True)
def tet10_volume_load(nodes, tets, b, qp, qw):
    """Konsistente Knotenlast eines konstanten Volumenwertes je Element,
    b: (ne,) -> Rueckgabe (ne,10) = b*int(N)."""
    n = tets.shape[0]
    out = np.zeros((n, 10))
    for e in prange(n):
        X = nodes[tets[e]]
        for q in range(qp.shape[0]):
            det = np.linalg.det(X.T @ tet10_dN(qp[q]))
            out[e] += tet10_N(qp[q]) * (b[e] * det * qw[q])
    return out


@njit(parallel=True, cache=True)
def tet10_volumes(nodes, tets, qp, qw):
    n = tets.shape[0]
    out = np.zeros(n)
    for e in prange(n):
        X = nodes[tets[e]]
        for q in range(qp.shape[0]):
            out[e] += np.linalg.det(X.T @ tet10_dN(qp[q])) * qw[q]
    return out


@njit(parallel=True, cache=True)
def tet10_thermal_strain_load(nodes, tets, Dm, mi, alpha, dT, qp, qw):
    """Knotenkraefte aus Waermedehnung, dT nodal (nn,) -> (ne, 30)."""
    n = tets.shape[0]
    out = np.zeros((n, 30))
    for e in prange(n):
        X = nodes[tets[e]]
        D = Dm[mi[e]]
        Te = dT[tets[e]]
        for q in range(qp.shape[0]):
            det, dNx = _jac(X, tet10_dN(qp[q]))
            t = tet10_N(qp[q]) @ Te
            eps = np.zeros(6)
            eps[0] = eps[1] = eps[2] = alpha[e] * t
            out[e] += (_B(dNx).T @ (D @ eps)) * (det * qw[q])
    return out


@njit(parallel=True, cache=True)
def tet10_nodal_stress(nodes, tets, u, Dm, mi, alpha, dT, has_dT, npts):
    """Spannung an den 10 Elementknoten: (ne, 10, 6)."""
    n = tets.shape[0]
    out = np.zeros((n, 10, 6))
    for e in prange(n):
        X = nodes[tets[e]]
        D = Dm[mi[e]]
        ue = np.empty(30)
        for i in range(10):
            for c in range(3):
                ue[3 * i + c] = u[3 * tets[e, i] + c]
        for k in range(10):
            det, dNx = _jac(X, tet10_dN(npts[k]))
            eps = _B(dNx) @ ue
            if has_dT:
                th = alpha[e] * dT[tets[e, k]]
                eps[0] -= th
                eps[1] -= th
                eps[2] -= th
            out[e, k] = D @ eps
    return out


# ------------------------------------------------- Große Verformung (Total Lagrange)
# Green-Lagrange-Dehnung E = ½(H + Hᵀ + HᵀH), H = ∂u/∂X; 2. Piola-Kirchhoff S = D (E − αΔT I) (St. Venant–Kirchhoff:
# große Drehungen, kleine Dehnungen – passt zu Werkstoffen, die bei wenigen Prozent Dehnung versagen).
@njit(cache=True)
def _nl_state(dNx, ue):
    H = np.zeros((3, 3))
    for a in range(10):
        for i in range(3):
            for j in range(3):
                H[i, j] += ue[3 * a + i] * dNx[a, j]
    F = H + np.eye(3)
    E = 0.5 * (H + H.T + H.T @ H)
    Ev = np.array([E[0, 0], E[1, 1], E[2, 2], 2 * E[0, 1], 2 * E[1, 2], 2 * E[2, 0]])
    return F, Ev


@njit(cache=True)
def _B_nl(dNx, F):
    """δE (Voigt, Ingenieur-Gleitungen) = B_nl δu."""
    B = np.zeros((6, 30))
    for a in range(10):
        dx, dy, dz = dNx[a, 0], dNx[a, 1], dNx[a, 2]
        for i in range(3):
            c = 3 * a + i
            B[0, c] = F[i, 0] * dx
            B[1, c] = F[i, 1] * dy
            B[2, c] = F[i, 2] * dz
            B[3, c] = F[i, 0] * dy + F[i, 1] * dx
            B[4, c] = F[i, 1] * dz + F[i, 2] * dy
            B[5, c] = F[i, 2] * dx + F[i, 0] * dz
    return B


@njit(parallel=True, cache=True)
def tet10_nl_batch(nodes, tets, u, Dm, miq, alpha, dT, qp, qw, Kout, fout):
    """Tangentensteifigkeit (material + geometrisch) und innere Kräfte; Werkstoff je Integrationspunkt (miq)."""
    n = tets.shape[0]
    for e in prange(n):
        X = nodes[tets[e]]
        ue = np.empty(30)
        for a in range(10):
            for c in range(3):
                ue[3 * a + c] = u[3 * tets[e, a] + c]
        Te = dT[tets[e]]
        K = np.zeros((30, 30))
        fe = np.zeros(30)
        for q in range(qp.shape[0]):
            det, dNx = _jac(X, tet10_dN(qp[q]))
            w = det * qw[q]
            F, Ev = _nl_state(dNx, ue)
            th = alpha[e] * (tet10_N(qp[q]) @ Te)
            Ev[0] -= th
            Ev[1] -= th
            Ev[2] -= th
            D = Dm[miq[e, q]]
            S = D @ Ev
            B = _B_nl(dNx, F)
            fe += (B.T @ S) * w
            K += (B.T @ (D @ B)) * w
            Sm = np.array([[S[0], S[3], S[5]], [S[3], S[1], S[4]], [S[5], S[4], S[2]]])
            G = dNx @ Sm @ dNx.T
            for a in range(10):
                for b in range(10):
                    g = G[a, b] * w
                    for i in range(3):
                        K[3 * a + i, 3 * b + i] += g
        Kout[e] = K
        fout[e] = fe


@njit(parallel=True, cache=True)
def tet10_nodal_stress_nl(nodes, tets, u, Dm, mi, alpha, dT, npts):
    """Cauchy-Spannung σ = F S Fᵀ / det F an den 10 Elementknoten (ne, 10, 6), Voigt xx yy zz xy yz zx."""
    n = tets.shape[0]
    out = np.zeros((n, 10, 6))
    for e in prange(n):
        X = nodes[tets[e]]
        D = Dm[mi[e]]
        ue = np.empty(30)
        for a in range(10):
            for c in range(3):
                ue[3 * a + c] = u[3 * tets[e, a] + c]
        for k in range(10):
            det, dNx = _jac(X, tet10_dN(npts[k]))
            F, Ev = _nl_state(dNx, ue)
            th = alpha[e] * dT[tets[e, k]]
            Ev[0] -= th
            Ev[1] -= th
            Ev[2] -= th
            S = D @ Ev
            Sm = np.array([[S[0], S[3], S[5]], [S[3], S[1], S[4]], [S[5], S[4], S[2]]])
            J = np.linalg.det(F)
            sg = F @ Sm @ F.T / J
            out[e, k, 0] = sg[0, 0]
            out[e, k, 1] = sg[1, 1]
            out[e, k, 2] = sg[2, 2]
            out[e, k, 3] = sg[0, 1]
            out[e, k, 4] = sg[1, 2]
            out[e, k, 5] = sg[2, 0]
    return out


@njit(parallel=True, cache=True)
def tet10_nodal_gradient(nodes, tets, T, npts):
    """Gradient eines Skalarfelds an den Elementknoten: (ne, 10, 3)."""
    n = tets.shape[0]
    out = np.zeros((n, 10, 3))
    for e in prange(n):
        X = nodes[tets[e]]
        Te = T[tets[e]]
        for k in range(10):
            det, dNx = _jac(X, tet10_dN(npts[k]))
            out[e, k] = dNx.T @ Te
    return out


@njit(parallel=True, cache=True)
def tet10_min_jacobian(nodes, tets, npts):
    """Kleinste skalierte Jacobi-Determinante je Element (Netzqualitaet)."""
    n = tets.shape[0]
    out = np.zeros(n)
    for e in prange(n):
        X = nodes[tets[e]]
        mn = 1e300
        mx = -1e300
        for k in range(10):
            d = np.linalg.det(X.T @ tet10_dN(npts[k]))
            mn = min(mn, d)
            mx = max(mx, d)
        out[e] = mn / mx if mx > 0 else -1.0
    return out


# ----------------------------------------------------------- Flaechenintegrale
@njit(parallel=True, cache=True)
def tri6_integrals(nodes, tris, qp, qw):
    """Fuer jedes Tri6: int(N dA) (nt,6), int(N n dA) (nt,6,3),
    int(N N dA) (nt,6,6) und Flaeche (nt,)."""
    n = tris.shape[0]
    iN = np.zeros((n, 6))
    iNn = np.zeros((n, 6, 3))
    iNN = np.zeros((n, 6, 6))
    area = np.zeros(n)
    for t in prange(n):
        X = nodes[tris[t]]
        for q in range(qp.shape[0]):
            N = tri6_N(qp[q])
            G = X.T @ tri6_dN(qp[q])          # (3,2)
            a = G[:, 0]
            b = G[:, 1]
            nv = np.empty(3)
            nv[0] = a[1] * b[2] - a[2] * b[1]
            nv[1] = a[2] * b[0] - a[0] * b[2]
            nv[2] = a[0] * b[1] - a[1] * b[0]
            dA = np.sqrt(nv[0] ** 2 + nv[1] ** 2 + nv[2] ** 2)
            w = qw[q]
            area[t] += dA * w
            iN[t] += N * (dA * w)
            for i in range(6):
                for c in range(3):
                    iNn[t, i, c] += N[i] * nv[c] * w
            iNN[t] += np.outer(N, N) * (dA * w)
    return iN, iNn, iNN, area
