"""Paralleles Assemblieren in Block-CSR und PARDISO-Anbindung."""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from numba import njit, prange

CHUNK = 40000  # Elemente pro Block (begrenzt den Speicher fuer Elementmatrizen)


@njit(parallel=True, cache=True)
def _node_graph_pass(tets, e_ptr, e_idx, n_nodes, indptr, indices, fill):
    k = tets.shape[1]
    for i in prange(n_nodes):
        lo, hi = e_ptr[i], e_ptr[i + 1]
        buf = np.empty((hi - lo) * k, dtype=np.int64)
        m = 0
        for p in range(lo, hi):
            e = e_idx[p]
            for a in range(k):
                buf[m] = tets[e, a]
                m += 1
        buf.sort()
        cnt = 0
        last = -1
        for j in range(m):
            if buf[j] != last:
                last = buf[j]
                if fill:
                    indices[indptr[i] + cnt] = last
                cnt += 1
        if not fill:
            indptr[i + 1] = cnt


def node_graph(tets: np.ndarray, n_nodes: int):
    """Knoten-Nachbarschaft als CSR (indptr, indices), Spalten sortiert.
    Parallel je Knoten ueber die anliegenden Elemente."""
    ne, k = tets.shape
    flat = tets.ravel()
    order = np.argsort(flat, kind="stable")
    e_idx = (order // k).astype(np.int64)
    e_ptr = np.zeros(n_nodes + 1, dtype=np.int64)
    e_ptr[1:] = np.cumsum(np.bincount(flat, minlength=n_nodes))
    indptr = np.zeros(n_nodes + 1, dtype=np.int64)
    dummy = np.empty(0, dtype=np.int64)
    _node_graph_pass(tets, e_ptr, e_idx, n_nodes, indptr, dummy, False)
    np.cumsum(indptr, out=indptr)
    indices = np.empty(indptr[-1], dtype=np.int64)
    _node_graph_pass(tets, e_ptr, e_idx, n_nodes, indptr, indices, True)
    return indptr, indices


@njit(parallel=True, cache=True)
def _block_index(tets, indptr, indices):
    ne, k = tets.shape
    out = np.empty((ne, k * k), dtype=np.int64)
    for e in prange(ne):
        for a in range(k):
            r = tets[e, a]
            lo, hi = indptr[r], indptr[r + 1]
            for b in range(k):
                c = tets[e, b]
                l, h = lo, hi - 1
                while l < h:
                    m = (l + h) // 2
                    if indices[m] < c:
                        l = m + 1
                    else:
                        h = m
                out[e, a * k + b] = l
    return out


@njit(cache=True)
def _scatter_block(data, bidx, Ke, bs, k):
    # data: (nnzb, bs, bs); Ke: (ne, k*bs, k*bs)
    for e in range(Ke.shape[0]):
        for a in range(k):
            for b in range(k):
                p = bidx[e, a * k + b]
                for i in range(bs):
                    for j in range(bs):
                        data[p, i, j] += Ke[e, a * bs + i, b * bs + j]


@njit(cache=True)
def _scatter_scalar_expand(data, bidx, Ke, bs, k):
    # skalare Elementmatrix (z.B. Masse) auf bs-Bloecke als Diagonale verteilen
    for e in range(Ke.shape[0]):
        for a in range(k):
            for b in range(k):
                p = bidx[e, a * k + b]
                v = Ke[e, a, b]
                for i in range(bs):
                    data[p, i, i] += v


class Assembler:
    """Haelt das Sparsity-Muster eines Netzes; baut Matrizen damit schnell."""

    def __init__(self, tets: np.ndarray, n_nodes: int):
        self.tets = tets
        self.n_nodes = n_nodes
        self.indptr, self.indices = node_graph(tets, n_nodes)
        self._bidx = []
        for s in range(0, tets.shape[0], CHUNK):
            self._bidx.append(_block_index(tets[s:s + CHUNK], self.indptr, self.indices))

    def assemble(self, kernel, bs: int, scalar_expand: bool = False) -> sp.csr_matrix:
        """kernel(start, stop) -> Elementmatrizen (m, k*bs', k*bs')."""
        k = self.tets.shape[1]
        data = np.zeros((self.indices.size, bs, bs))
        for i, s in enumerate(range(0, self.tets.shape[0], CHUNK)):
            Ke = kernel(s, min(s + CHUNK, self.tets.shape[0]))
            if scalar_expand:
                _scatter_scalar_expand(data, self._bidx[i], Ke, bs, k)
            else:
                _scatter_block(data, self._bidx[i], Ke, bs, k)
        n = self.n_nodes * bs
        if bs == 1:
            A = sp.csr_matrix((data.ravel(), self.indices, self.indptr), shape=(n, n))
        else:
            A = sp.bsr_matrix((data, self.indices, self.indptr), shape=(n, n)).tocsr()
        A.sort_indices()
        return A


# ------------------------------------------------------------------ PARDISO
class Pardiso:
    """Direkter Loeser (Intel MKL PARDISO, mehrkernig) fuer symmetrische
    Matrizen. Haelt die Faktorisierung fuer wiederholte Loesungen."""

    def __init__(self, A: sp.csr_matrix, positive_definite: bool = True):
        from pypardiso.pardiso_wrapper import PyPardisoSolver
        self._s = PyPardisoSolver(mtype=2 if positive_definite else -2)
        self._s.set_iparm(1, 1)     # eigene iparm-Werte
        self._s.set_iparm(2, 3)     # Nested Dissection, parallel (OpenMP)
        self._s.set_iparm(10, 8)    # Pivot-Stoerung 1e-8
        self._s.set_iparm(11, 0)
        self._s.set_iparm(13, 0)
        self._s.set_iparm(21, 1)    # Bunch-Kaufman (nur bei indefinit relevant)
        self._s.set_iparm(24, 1)    # parallele Faktorisierung
        self._s.set_iparm(25, 2)    # parallele Vorwaerts/Rueckwaertssubstitution
        self._s.set_iparm(35, 0)
        self.A = sp.triu(A, format="csr")
        self.A.sort_indices()
        if not np.diff(self.A.indptr).all():
            raise ValueError("Matrix singulaer (leere Zeile) - fehlen Lagerungen?")
        self._s._check_A(self.A)
        self._s.set_phase(12)
        self._s._call_pardiso(self.A, np.zeros((self.A.shape[0], 1)))

    def solve(self, b: np.ndarray) -> np.ndarray:
        b = np.asarray(b, dtype=np.float64)
        one_d = b.ndim == 1
        b2 = np.asfortranarray(b.reshape(b.shape[0], -1))
        self._s.set_phase(33)
        x = self._s._call_pardiso(self.A, b2)
        return x[:, 0] if one_d else x

    def free(self):
        try:
            self._s.free_memory(everything=True)
        except Exception:
            pass

    @property
    def n_negative_eigenvalues(self) -> int:
        return int(self._s.get_iparm(23))
