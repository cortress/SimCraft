"""Flächen schließen, die gmsh nicht vernetzen kann (Gussteile mit winzigen Restflächen).

Eine einzige Zylinder-Restfläche von 1 mm² lässt sonst das Netz des ganzen Teils scheitern: gmsh bricht bei der
ersten fehlerhaften Fläche ab. Hier wird eine solche Fläche aus ihren Randknoten mit Dreiecken kleinster
Gesamtfläche geschlossen; die Nachbarflächen und damit die Hülle bleiben unverändert passend.
"""
from __future__ import annotations

import re

import gmsh
import numpy as np

MAX_REPAIRS = 200
MAX_LOOP = 300              # Randknoten je Fläche (Aufwand wächst mit n³)
AREA_TOL = 0.05             # zulässige Abweichung der Ersatzfläche ...
AREA_SMALL = 1e-4           # ... außer die Fläche ist kleiner als dieser Anteil der Gesamtoberfläche

TET10_EDGES = ((4, 0, 1), (5, 1, 2), (6, 2, 0), (7, 3, 0), (8, 2, 3), (9, 1, 3))


def _tri_area(a, b, c):
    return 0.5 * float(np.linalg.norm(np.cross(b - a, c - a)))


def fill_polygon(P) -> tuple[float, list[tuple[int, int, int]]]:
    """Geschlossenes räumliches Vieleck mit n-2 Dreiecken kleinster Gesamtfläche füllen: (Fläche, Dreiecke)."""
    n = len(P)
    size2 = float(np.ptp(P, axis=0).max()) ** 2
    W = np.zeros((n, n))
    K = np.zeros((n, n), dtype=int)
    for d in range(2, n):
        for i in range(n - d):
            k = i + d
            j = np.arange(i + 1, k)
            area = 0.5 * np.linalg.norm(np.cross(P[j] - P[i], P[k] - P[i]), axis=1)
            long2 = np.maximum(np.maximum(((P[j] - P[i]) ** 2).sum(axis=1), ((P[k] - P[j]) ** 2).sum(axis=1)),
                               ((P[k] - P[i]) ** 2).sum())
            # Dreiecke ohne Höhe überspringen Randknoten (Kante liegt auf dem Rand) -> nur im Notfall;
            # bei gleicher Fläche gedrungene Dreiecke bevorzugen
            cost = W[i, j] + W[j, k] + area + 1e-7 * long2 + 10 * n * size2 * (area < 1e-6 * long2)
            m = int(np.argmin(cost))
            W[i, k], K[i, k] = cost[m], j[m]
    tris, stack = [], [(0, n - 1)]
    while stack:
        i, k = stack.pop()
        if k - i >= 2:
            j = int(K[i, k])
            tris.append((i, j, k))
            stack += [(i, j), (j, k)]
    return sum(_tri_area(P[i], P[j], P[k]) for i, j, k in tris), tris


def edge_loops(edges) -> list[list[int]] | None:
    """Kanten (Knotenpaare) zu geschlossenen Schleifen verketten; None, wenn das nicht eindeutig geht."""
    adj: dict[int, list[int]] = {}
    for a, b in edges:
        adj.setdefault(int(a), []).append(int(b))
        adj.setdefault(int(b), []).append(int(a))
    if any(len(v) != 2 for v in adj.values()):
        return None
    loops, left = [], set(adj)
    while left:
        cur = min(left)
        loop = [cur]
        left.discard(cur)
        while True:
            nxt = [x for x in adj[cur] if x in left]
            if not nxt:
                break
            cur = nxt[0]
            loop.append(cur)
            left.discard(cur)
        if len(loop) < 3:
            return None
        loops.append(loop)
    return loops


def fill_loops(loops, xyz) -> tuple[float, list[list[int]]] | None:
    """Eine Schleife (Fleck) oder zwei (Ring, z. B. Zylindermantel) mit Dreiecken füllen."""
    if not loops or len(loops) > 2 or sum(map(len, loops)) > MAX_LOOP:
        return None
    if len(loops) == 1:
        cand = [loops[0]]
    else:                                   # Ring an der engsten Stelle auftrennen -> ein Vieleck
        a, b = loops
        A, B = np.array([xyz[t] for t in a]), np.array([xyz[t] for t in b])
        i, j = np.unravel_index(np.argmin(np.linalg.norm(A[:, None] - B[None], axis=2)), (len(a), len(b)))
        a, b = a[i:] + a[:i], b[j:] + b[:j]
        cand = [a + [a[0]] + c + [c[0]] for c in (b, [b[0]] + b[:0:-1])]
    best = None
    for c in cand:
        area, tris = fill_polygon(np.array([xyz[t] for t in c]))
        if best is None or area < best[0]:
            best = (area, [[c[i], c[j], c[k]] for i, j, k in tris if len({c[i], c[j], c[k]}) == 3])
    return best


def _node_xyz(tags):
    return {t: np.array(gmsh.model.mesh.getNode(t)[0]) for t in tags}


def _patch_face(f, total_area) -> bool:
    mesh = gmsh.model.mesh
    edges = []
    for _, c in gmsh.model.getBoundary([(2, f)], oriented=False):
        up, _ = gmsh.model.getAdjacencies(1, c)
        if len(up) < 2:                     # Naht: gehört nur zu dieser Fläche, kein Rand
            continue
        for en in mesh.getElements(1, c)[2]:
            edges += np.asarray(en, dtype=np.int64).reshape(-1, 2).tolist()
    loops = edge_loops(edges)
    if not loops:
        return False
    res = fill_loops(loops, _node_xyz({t for lp in loops for t in lp}))
    if res is None or not res[1]:
        return False
    cad = gmsh.model.occ.getMass(2, f)
    if abs(res[0] - cad) > AREA_TOL * cad and max(res[0], cad) > AREA_SMALL * total_area:
        return False                        # große gekrümmte Fläche: Ersatz wäre eine andere Geometrie
    mesh.clear([(2, f)])
    mesh.addElementsByType(f, 2, [], np.array(res[1], dtype=np.int64).ravel())
    return True


def mesh_surfaces(progress=None) -> list[int]:
    """Lineares Flächennetz; nicht vernetzbare Flächen aus ihrem Rand schließen. Rückgabe: geschlossene Flächen.

    Danach bleibt Mesh.MeshOnlyEmpty gesetzt, wenn repariert wurde – sonst vernetzt generate(3) die Flächen neu
    und scheitert wieder. Der Aufrufer setzt es zurück."""
    mesh = gmsh.model.mesh
    opt = gmsh.option
    verb = opt.getNumber("General.Verbosity")
    opt.setNumber("General.Verbosity", 4)    # nur so steht die gerade vernetzte Fläche im Protokoll
    opt.setNumber("Mesh.MeshOnlyEmpty", 0)
    fixed: list[int] = []
    total = None
    try:
        while True:
            gmsh.logger.start()
            try:
                mesh.generate(2)
                break
            except Exception:  # noqa: BLE001
                m = None
                for line in reversed(gmsh.logger.get()):
                    m = re.search(r"Meshing surface (\d+)", line)
                    if m:
                        break
                f = int(m.group(1)) if m else None
                if f is None or f in fixed or len(fixed) >= MAX_REPAIRS:
                    raise
                if total is None:
                    total = sum(gmsh.model.occ.getMass(2, t) for _, t in gmsh.model.getEntities(2))
                if not _patch_face(f, total):
                    raise
                fixed.append(f)
                opt.setNumber("Mesh.MeshOnlyEmpty", 1)
            finally:
                gmsh.logger.stop()
        have = _mesh_areas()
        for _, f in gmsh.model.getEntities(2):               # von gmsh stillschweigend leer gelassen
            if f not in have:
                if total is None:
                    total = sum(gmsh.model.occ.getMass(2, t) for _, t in gmsh.model.getEntities(2))
                if _patch_face(f, total):
                    fixed.append(f)
        wrong = _fix_wrong_faces(progress)
    finally:
        opt.setNumber("General.Verbosity", verb)
    n = _clean_shell(bool(fixed or wrong))
    if (fixed or n) and progress:
        progress(f"Netz: {len(fixed)} fehlerhafte Flächen aus ihrem Rand geschlossen, "
                 f"{n} Stellen der Oberfläche bereinigt.")
    if n or wrong:
        opt.setNumber("Mesh.MeshOnlyEmpty", 1)
    return fixed


def _mesh_areas() -> dict[int, float]:
    from .geometry import _lookup
    A, own = _surface_triangles()
    tags, xyz, _ = gmsh.model.mesh.getNodes()
    p = np.asarray(xyz).reshape(-1, 3)[_lookup(tags)[A[:, 1:]]]
    a = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    return {int(f): float(s) for f, s in enumerate(np.bincount(own, weights=a)) if s > 0}


def _fix_wrong_faces(progress=None) -> list[int]:
    """Flächen neu vernetzen, deren Netz nicht zur CAD-Fläche passt.

    Frontal-Delaunay füllt manche stark berandete Zylinderfläche ohne Fehlermeldung auf der falschen Seite des
    Randes (Gussteil: 9510 statt 2398 mm²); MeshAdapt macht es richtig. Größer als im CAD darf das Netz nicht
    sein, kleiner schon: ein grobes Netz schneidet Rundungen ab."""
    mesh = gmsh.model.mesh
    before = _mesh_areas()
    cad = {f: gmsh.model.occ.getMass(2, f) for f in before}
    small = 1e-6 * sum(cad.values())

    def off(f, a):
        return a > 1.05 * cad[f] + small or a < 0.6 * cad[f] - small
    wrong = [f for f, a in before.items() if off(f, a)]
    if not wrong:
        return []
    for f in wrong:
        mesh.setAlgorithm(2, f, 1)
    gmsh.option.setNumber("Mesh.MeshOnlyEmpty", 1)
    total = sum(cad.values())
    mesh.clear([(2, f) for f in wrong])
    for _ in wrong:                         # bricht an der ersten fehlerhaften Fläche ab -> diese schließen, weiter
        try:
            mesh.generate(2)
            break
        except Exception:  # noqa: BLE001
            have = _mesh_areas()
            f = next((f for f in wrong if f not in have), None)
            if f is None:
                break
            if not _patch_face(f, total):
                raise ValueError(f"Fläche {f} lässt sich nicht vernetzen.") from None
    have = _mesh_areas()
    for f in wrong:
        if off(f, have.get(f, 0.0)):
            _patch_face(f, total)           # nur wenn der Ersatz zur CAD-Fläche passt
    after = _mesh_areas()
    left = [f for f in wrong if off(f, after.get(f, 0.0)) and abs(after.get(f, 0.0) - cad[f]) > 1e-4 * total]
    if progress:
        progress(f"Netz: {len(wrong)} falsch vernetzte Flächen neu vernetzt.")
        if left:
            shown = ", ".join(map(str, left[:20]))
            progress(f"Achtung: Das Netz dieser Flächen weicht vom CAD ab, Ergebnisse dort prüfen: {shown}")
    return wrong


def _surface_triangles():
    rows, own = [], []
    for _, f in gmsh.model.getEntities(2):
        types, tags, nodes = gmsh.model.mesh.getElements(2, f)
        for t, ta, en in zip(types, tags, nodes):
            if t == 2 and len(ta):
                rows.append(np.c_[ta.astype(np.int64), en.astype(np.int64).reshape(-1, 3)])
                own.append(np.full(len(ta), f))
    return (np.vstack(rows), np.concatenate(own)) if rows else (np.zeros((0, 4), dtype=np.int64), np.zeros(0, int))


def _clean_shell(close_holes) -> int:
    """Deckungsgleiche Dreieckspaare (Spalt ohne Dicke) entfernen, nach einer Reparatur Restlöcher schließen."""
    mesh = gmsh.model.mesh
    A, own = _surface_triangles()
    if not len(A):
        return 0
    n = 0
    _, inv, cnt = np.unique(np.sort(A[:, 1:], axis=1), axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    drop = np.zeros(len(A), dtype=bool)
    for g in np.where(cnt == 2)[0]:
        i, j = np.where(inv == g)[0]
        vi, vj = (tuple(gmsh.model.getAdjacencies(2, int(own[k]))[0]) for k in (i, j))
        if len(vi) == 1 and tuple(vi) == tuple(vj):              # beide Seiten desselben Körpers
            drop[[i, j]] = True
            n += 1
    for f in np.unique(own[drop]):
        mesh.removeElements(2, int(f), A[drop & (own == f), 0])
    if not close_holes:
        return n
    A, own = A[~drop], own[~drop]
    E = np.sort(np.vstack([A[:, [1, 2]], A[:, [2, 3]], A[:, [3, 1]]]), axis=1)
    eo = np.tile(own, 3)
    U, first, cnt = np.unique(E, axis=0, return_index=True, return_counts=True)
    free = cnt == 1
    loops = edge_loops(U[free]) if free.any() else None
    face_of = {tuple(e): int(eo[k]) for e, k in zip(U[free].tolist(), first[free])}
    for lp in loops or []:
        res = fill_loops([lp], _node_xyz(lp))
        if res and res[1]:
            f = face_of.get(tuple(sorted(lp[:2])), int(own[0]))
            mesh.addElementsByType(f, 2, [], np.array(res[1], dtype=np.int64).ravel())
            n += 1
    return n


def _jacobians(X):
    """det J von Tet10-Elementen an Ecken und Kantenmitten, Form (10, n)."""
    dL = np.array([[-1, -1, -1], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
    pts = list(np.eye(4)) + [0.5 * (np.eye(4)[a] + np.eye(4)[b]) for _, a, b in TET10_EDGES]
    out = []
    for L in pts:
        G = np.zeros((10, 3))
        G[:4] = (4 * L - 1)[:, None] * dL
        for m, a, b in TET10_EDGES:
            G[m] = 4 * (L[a] * dL[b] + L[b] * dL[a])
        out.append(np.linalg.det(np.einsum("eni,nj->eij", X, G)))
    return np.array(out)


def straighten(coords, tets, limit=0.1, ratio=0.2, rounds=30) -> int:
    """Elemente mit (fast) umgestülpter oder stark verzerrter Krümmung begradigen: Mittelknoten in die
    Kantenmitte (ändert coords).

    Ersetzt die gmsh-Optimierung quadratischer Netze, die an Gussteilen nicht endet oder abstürzt. ratio: kleinste
    / größte Jacobi-Determinante; darunter liefert das Element Scheinspannungen (Spitzen um ein Vielfaches über den
    Nachbarn). Da sich Nachbarn Mittelknoten teilen, in Runden, bis nichts mehr auffällig ist."""
    todo = np.arange(len(tets))
    fixed = np.zeros(len(tets), dtype=bool)
    for _ in range(rounds):
        bad = []
        for part in np.array_split(todo, max(1, len(todo) // 200_000)):
            X = coords[tets[part]]
            lin = np.abs(np.linalg.det(X[:, 1:4] - X[:, :1]))
            J = _jacobians(X)
            jmin = J.min(axis=0)
            bad.append(part[(jmin < limit * lin) | (jmin < ratio * J.max(axis=0))])
        bad = np.concatenate(bad)
        bad = bad[~fixed[bad]]
        if not len(bad):
            break
        E = tets[bad]
        for m, a, b in TET10_EDGES:
            coords[E[:, m]] = 0.5 * (coords[E[:, a]] + coords[E[:, b]])
        fixed[bad] = True
        touched = np.zeros(len(coords), dtype=bool)
        touched[E[:, 4:]] = True
        todo = np.where(touched[tets[:, 4:]].any(axis=1))[0]
    return int(fixed.sum())


_FACE_OF = np.array([[1, 3, 2], [0, 2, 3], [0, 3, 1], [0, 1, 2]])     # Gegenfläche der Ecke, Normale nach innen


def _flatness(X):
    """Kleinste Höhe / kürzeste Kante je Tetraeder (X: n x 4 x 3); negativ = umgestülpt."""
    det = np.einsum("ij,ij->i", X[:, 1] - X[:, 0], np.cross(X[:, 2] - X[:, 0], X[:, 3] - X[:, 0]))
    area2 = np.max([np.linalg.norm(np.cross(X[:, b] - X[:, a], X[:, c] - X[:, a]), axis=1)
                    for a, b, c in _FACE_OF], axis=0)
    short = np.min([np.linalg.norm(X[:, a] - X[:, b], axis=1) for _, a, b in TET10_EDGES], axis=0)
    return det / np.maximum(area2 * short, 1e-300)


def lift_slivers(coords, tets, limit=0.03, rounds=12) -> tuple[int, int]:
    """Fast volumenlose Tetraeder aufrichten (ändert coords): sonst ist das Gleichungssystem singulär.

    Je Element wird die Ecke um höchstens limit * kürzeste Kante senkrecht zur Gegenfläche verschoben, bei der
    die angrenzenden Elemente danach am besten dastehen. Rückgabe: (behandelte Elemente, übrige flache)."""
    from scipy.sparse import csr_matrix
    corner = tets[:, :4]
    q = _flatness(coords[corner])
    start = np.where(q < limit)[0]
    if not len(start):
        return 0, 0
    near = np.unique(corner[start])
    is_near = np.zeros(len(coords), dtype=bool)
    is_near[near] = True
    el = np.where(is_near[corner].any(axis=1))[0]
    inc = csr_matrix((np.ones(4 * len(el), dtype=np.int8), (corner[el].ravel(), np.repeat(el, 4))),
                     shape=(len(coords), len(tets)))
    origin = coords[near].copy()
    for _ in range(rounds):
        bad = start[_flatness(coords[corner[start]]) < limit]
        moved = False
        for e in bad[np.argsort(_flatness(coords[corner[bad]]))] if len(bad) else []:
            X = coords[corner[e]]
            short = min(np.linalg.norm(X[a] - X[b]) for _, a, b in TET10_EDGES)
            best = None
            for k, (a, b, c) in enumerate(_FACE_OF):
                nrm = np.cross(X[b] - X[a], X[c] - X[a])
                ln = np.linalg.norm(nrm)
                if ln < 1e-14 * max(short, 1e-30) ** 2:
                    continue
                nrm /= ln
                step = 1.05 * limit * short - float(np.dot(X[k] - X[a], nrm))
                v = int(corner[e, k])
                star = inc.indices[inc.indptr[v]:inc.indptr[v + 1]]
                old = coords[v].copy()
                was = _flatness(coords[corner[star]]).min()
                coords[v] = old + step * nrm
                now = _flatness(coords[corner[star]]).min()
                coords[v] = old
                if now > was + 1e-9 and (best is None or now > best[0]):
                    best = (now, v, old + step * nrm)
            if best is not None:
                coords[best[1]] = best[2]
                moved = True
        if not moved:
            break
    # Mittelknoten mitnehmen: um das Mittel der Verschiebungen ihrer beiden Ecken
    shift = np.zeros_like(coords)
    shift[near] = coords[near] - origin
    done = np.zeros(len(coords), dtype=bool)
    for m, a, b in TET10_EDGES:
        mid, first = np.unique(tets[el, m], return_index=True)
        new = ~done[mid]
        mid, first = mid[new], first[new]
        coords[mid] += 0.5 * (shift[tets[el[first], a]] + shift[tets[el[first], b]])
        done[mid] = True
    left = int((_flatness(coords[corner[start]]) < 0.1 * limit).sum())
    return len(start), left


# ---------------------------------------------------------------- Durchdringungen im Flächennetz
NEAR = 2e-5                 # Abstand / Dreiecksgröße, unter dem eine Berührung als Durchdringung zählt
FOLD = 1.0                  # Grad: kleinerer Winkel zwischen Nachbardreiecken = Falte


def _candidates(P, focus=None):
    """Dreieckspaare mit (fast) überlappenden Hüllquadern (P: n x 3 x 3) als (i, j), i < j.
    focus: nur Paare, an denen mindestens eines dieser Dreiecke (Maske) beteiligt ist.

    Nach Größe in Klassen eingeteilt: ein großes Dreieck soll nicht den Suchradius aller kleinen bestimmen."""
    from scipy.spatial import cKDTree
    cen = P.mean(axis=1)
    rad = np.linalg.norm(P - cen[:, None], axis=2).max(axis=1)
    pad = NEAR * rad[:, None]
    lo, hi = P.min(axis=1) - pad, P.max(axis=1) + pad
    cls = np.floor(np.log2(np.maximum(rad, 1e-9))).astype(int)
    groups = [np.where(cls == c)[0] for c in np.unique(cls)]
    trees = [cKDTree(cen[g]) for g in groups]
    out = []
    for a, ga in enumerate(groups):
        if focus is not None:
            ga = ga[focus[ga]]
        for b in range(a + 1 if focus is None else len(groups)):
            gb = groups[b]
            for part in np.array_split(ga, max(1, len(ga) // 20_000)) if len(ga) else ():
                hits = trees[b].query_ball_point(cen[part], rad[part] + rad[gb].max(), return_sorted=False)
                n = np.fromiter(map(len, hits), dtype=np.int64, count=len(hits))
                if not n.sum():
                    continue
                i = np.repeat(part, n)
                j = gb[np.concatenate([np.asarray(h, dtype=np.int64) for h in hits if len(h)])]
                keep = (i > j) if a == b and focus is None else (i != j)
                i, j = i[keep], j[keep]
                ok = (lo[i] <= hi[j]).all(axis=1) & (lo[j] <= hi[i]).all(axis=1)
                out.append(np.c_[i[ok], j[ok]])
    if not out:
        return np.zeros((0, 2), dtype=np.int64)
    pairs = np.sort(np.vstack(out), axis=1)
    return pairs if focus is None else np.unique(pairs, axis=0)


def _cross2(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def intersecting(X, T, focus=None) -> np.ndarray:
    """Nummern der Dreiecke, die ein anderes durchdringen, (fast) berühren oder auf dem Nachbarn liegen."""
    P = X[T]
    pairs = _candidates(P, focus)
    if not len(pairs):
        return np.zeros(0, dtype=int)
    i, j = pairs.T
    same = T[i][:, :, None] == T[j][:, None, :]
    shared = same.any(axis=2).sum(axis=1)
    hit = shared == 3
    # gemeinsame Kante: Falte, wenn beide dritten Ecken auf derselben Seite liegen und die Ebenen zusammenfallen
    s = np.where(shared == 2)[0]
    if len(s):
        fi, fj = ~same[s].any(axis=2), ~same[s].any(axis=1)
        ci, cj = P[i[s]][fi], P[j[s]][fj]
        ed = P[i[s]][~fi].reshape(-1, 2, 3)
        u = ed[:, 1] - ed[:, 0]
        u /= np.maximum(np.linalg.norm(u, axis=1), 1e-300)[:, None]
        w = []
        for c in (ci, cj):
            d = c - ed[:, 0]
            d = d - np.einsum("ij,ij->i", d, u)[:, None] * u
            w.append(d / np.maximum(np.linalg.norm(d, axis=1), 1e-300)[:, None])
        hit[s] = np.einsum("ij,ij->i", *w) > np.cos(np.radians(FOLD))
    # sonst: Kante des einen durch das andere Dreieck (gemeinsame Ecke: nur die gegenüberliegende Kante)
    s = np.where(shared < 2)[0]
    for part in np.array_split(s, max(1, len(s) // 500_000)):
        for a, b, sm in ((i[part], j[part], same[part]), (j[part], i[part], same[part].transpose(0, 2, 1))):
            A, B = P[a], P[b]
            nrm = np.cross(B[:, 1] - B[:, 0], B[:, 2] - B[:, 0])
            ln = np.linalg.norm(nrm, axis=1)
            nrm = nrm / np.maximum(ln, 1e-300)[:, None]
            size = np.maximum(np.ptp(A, axis=1).max(axis=1), np.ptp(B, axis=1).max(axis=1))
            h = np.einsum("nkj,nj->nk", A - B[:, :1], nrm)
            flat = np.abs(h).max(axis=1) < 1e-7 * size
            touch = sm.any(axis=2)                           # Ecken von A, die auch Ecken von B sind
            ax = np.argmax(np.abs(nrm), axis=1)              # zum Vergleich in der Ebene größte Komponente weglassen
            keep2 = np.array([[1, 2], [0, 2], [0, 1]])[ax]
            B2 = np.take_along_axis(B, keep2[:, None, :], axis=2)
            A2 = np.take_along_axis(A, keep2[:, None, :], axis=2)
            found = np.zeros(len(part), dtype=bool)
            area2 = np.abs(_cross2(B2[:, 1] - B2[:, 0], B2[:, 2] - B2[:, 0]))
            for p in range(3):                               # Ecke liegt (fast) auf dem Dreieck
                sg = np.stack([_cross2(B2[:, (k + 1) % 3] - B2[:, k], A2[:, p] - B2[:, k]) for k in range(3)], axis=1)
                e = 1e-6 * area2[:, None]
                found |= ~touch[:, p] & (np.abs(h[:, p]) < NEAR * size) & ((sg > -e).all(axis=1) | (sg < e).all(axis=1))
            for p, q in ((0, 1), (1, 2), (2, 0)):
                use = ~touch[:, p] & ~touch[:, q]
                cross = use & ~flat & (h[:, p] * h[:, q] <= 0) & (h[:, p] != h[:, q])
                t = h[:, p] / np.where(cross, h[:, p] - h[:, q], 1.0)
                Q = A2[:, p] + t[:, None] * (A2[:, q] - A2[:, p])
                sg = np.stack([_cross2(B2[:, (k + 1) % 3] - B2[:, k], Q - B2[:, k]) for k in range(3)], axis=1)
                found |= cross & ((sg >= 0).all(axis=1) | (sg <= 0).all(axis=1))
                if flat.any():                               # in einer Ebene: Kanten kreuzen sich echt
                    for k in range(3):
                        m = (k + 1) % 3
                        d1, d2 = A2[:, q] - A2[:, p], B2[:, m] - B2[:, k]
                        s1, s2 = _cross2(d1, B2[:, k] - A2[:, p]), _cross2(d1, B2[:, m] - A2[:, p])
                        s3, s4 = _cross2(d2, A2[:, p] - B2[:, k]), _cross2(d2, A2[:, q] - B2[:, k])
                        e = 1e-12 * size ** 2
                        found |= flat & (s1 * s2 < 0) & (s3 * s4 < 0) & \
                            (np.minimum(np.abs(s1), np.abs(s2)) > e) & (np.minimum(np.abs(s3), np.abs(s4)) > e)
            hit[part] |= found
    return np.unique(pairs[hit])


def _edges(T):
    """Kanten aller Dreiecke: (sortierte Kanten eindeutig, Anzahl, Kantennummer je Dreieck n x 3)."""
    E = np.sort(np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    U, inv, cnt = np.unique(E, axis=0, return_inverse=True, return_counts=True)
    return U, cnt, inv.ravel().reshape(3, -1).T


def _cancel_pairs(T, key):
    """Deckungsgleiche Dreiecke derselben Hülle heben sich paarweise auf: Maske der verbleibenden."""
    K = np.c_[np.sort(T, axis=1), key]
    _, first, inv, cnt = np.unique(K, axis=0, return_index=True, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    keep = cnt[inv] == 1
    keep[first[cnt % 2 == 1]] = True
    return keep


def untangle(X, T, own, key=None, rounds=40, log=None):
    """Durchdringungen beseitigen: betroffene Dreiecke samt Nachbarn entfernen und die Löcher neu schließen.

    Bleibt eine Stelle hartnäckig, wächst der Ausschnitt. key: Nummer der angrenzenden Körper je Dreieck; jede Gruppe
    wird für sich geschlossen, so bleiben auch Hüllen mit gemeinsamen Kontaktflächen dicht.
    Rückgabe: (T, own, ersetzte Dreiecke, übrige)."""
    key = np.zeros(len(T), dtype=int) if key is None else np.asarray(key)
    changed, focus = 0, None
    grow = np.zeros(len(X), dtype=int)                       # je Knoten: wie oft die Stelle schon auffiel
    bad = intersecting(X, T)
    for it in range(rounds):
        if log:
            log(it, len(T), len(bad))
        if not len(bad):
            break
        grow[np.unique(T[bad])] += 1
        sel = np.zeros(len(T), dtype=bool)
        sel[bad] = True
        level = grow[T[bad]].max(axis=1)
        for ring in range(1, int(level.max()) + 1):          # so viele Ringe, wie die Stelle schon auffiel
            seed = np.zeros(len(X), dtype=bool)
            src = np.zeros(len(T), dtype=bool)
            src[bad[level >= ring]] = True
            for _ in range(ring):
                seed[T[src]] = True
                src |= seed[T].any(axis=1)
            sel |= src
        loops = []
        for k in np.unique(key[sel]):
            mine = key == k
            for _ in range(60):                              # Rand ohne Verzweigung, sonst nicht eindeutig füllbar
                S = T[sel & mine]
                U, cs, te = _edges(S)
                rim = U[cs % 2 == 1]
                fork = np.bincount(rim.ravel(), minlength=len(X)) > 2
                if not fork.any():
                    break
                before = sel.sum()
                sel |= mine & fork[T].any(axis=1)
                if sel.sum() == before:
                    break
            got = edge_loops(rim)
            if got is None or any(len(lp) > MAX_LOOP for lp in got):
                return T, own, changed, len(bad)
            owner = {}
            for e, f in zip(te.ravel().tolist(), np.repeat(own[sel & mine], 3).tolist()):
                owner.setdefault(tuple(U[e].tolist()), f)
            loops += [(k, lp, owner) for lp in got]
        nt, no, nk = [T[~sel]], [own[~sel]], [key[~sel]]
        for k, lp, owner in loops:
            _, tris = fill_polygon(X[lp])
            faces = [owner[min(a, b), max(a, b)] for a, b in zip(lp, lp[1:] + lp[:1])]
            nt.append(np.array([[lp[a], lp[b], lp[c]] for a, b, c in tris]))
            # zur Fläche der Randkante, an der das Dreieck liegt
            no.append(np.array([faces[a] if b == a + 1 else faces[b] if c == b + 1 else faces[a] for a, b, c in tris]))
            nk.append(np.full(len(tris), k))
        n_old = int((~sel).sum())
        changed += int(sel.sum())
        T, own, key = np.vstack(nt), np.concatenate(no), np.concatenate(nk)
        focus = np.arange(len(T)) >= n_old
        keep = _cancel_pairs(T, key)
        T, own, key, focus = T[keep], own[keep], key[keep], focus[keep]
        bad = intersecting(X, T, focus) if focus.any() else np.zeros(0, dtype=int)
    return T, own, changed, len(bad)


HULL = "simcraft_hull"


def untangle_model(progress=None) -> bool:
    """Durchdringungen im Flächennetz beseitigen. True: die geschlossene Hülle liegt jetzt als eigenes diskretes
    Modell HULL vor (gleiche Flächen- und Körpernummern) und ist das aktuelle Modell; danach generate(3).

    Eigenes Modell, weil gmsh beim Volumennetz des CAD-Modells alle leeren Kanten und Flächen neu vernetzt und die
    Hülle so wieder aufreißt. Der Aufrufer wechselt mit drop_hull() zurück."""
    from .geometry import _lookup
    mesh = gmsh.model.mesh
    if progress:
        progress("Oberfläche auf Durchdringungen prüfen ...")
    faces = [f for _, f in gmsh.model.getEntities(2)]
    A, own = _surface_triangles()
    ids: dict[tuple, int] = {}
    vols = {f: ids.setdefault(tuple(sorted(gmsh.model.getAdjacencies(2, f)[0].tolist())), len(ids)) for f in faces}
    key = np.array([vols[int(f)] for f in own], dtype=int)
    tags, xyz, _ = mesh.getNodes()
    X = np.asarray(xyz).reshape(-1, 3)
    T, own, n, left = untangle(X, _lookup(tags)[A[:, 1:]], own, key)
    if not n:
        return False
    if progress:
        progress(f"Netz: {n} Dreiecke an sich durchdringenden Stellen ersetzt, {left} bleiben auffällig.")
    used = np.unique(T)
    num = np.zeros(len(X), dtype=np.int64)
    num[used] = np.arange(1, len(used) + 1)
    bound = {v: [t for _, t in gmsh.model.getBoundary([(3, v)], oriented=False)] for _, v in gmsh.model.getEntities(3)}
    gmsh.model.add(HULL)
    have = [int(f) for f in np.unique(own)]
    for f in have:
        gmsh.model.addDiscreteEntity(2, f)
    mesh.addNodes(2, have[0], num[used], X[used].ravel())
    for f in have:
        mesh.addElementsByType(f, 2, [], num[T[own == f]].ravel())
    mesh.reclassifyNodes()
    for v, fs in bound.items():
        loop = gmsh.model.geo.addSurfaceLoop([f for f in fs if f in set(have)])
        gmsh.model.geo.addVolume([loop], tag=v)
    gmsh.model.geo.synchronize()
    gmsh.option.setNumber("Mesh.MeshOnlyEmpty", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
    return True


def drop_hull(cad_model):
    """Hüllenmodell entfernen, CAD-Modell wieder aktiv."""
    if HULL in gmsh.model.list():
        gmsh.model.setCurrent(HULL)
        gmsh.model.remove()
    gmsh.model.setCurrent(cad_model)


def curve_midnodes(coords, face_tris):
    """Mittelknoten der Oberfläche (gerade Elemente aus dem Hüllenmodell) auf die CAD-Fläche legen (ändert coords)."""
    for f, tri in face_tris.items():
        if gmsh.model.getType(2, f) == "Plane":
            continue
        mid, first = np.unique(tri[:, 3:].ravel(), return_index=True)
        a = tri[:, [0, 1, 2]].ravel()[first]
        b = tri[:, [1, 2, 0]].ravel()[first]
        try:
            q = np.asarray(gmsh.model.getClosestPoint(2, f, coords[mid].ravel())[0]).reshape(-1, 3)
        except Exception:  # noqa: BLE001  -> Fläche bleibt facettiert
            continue
        if len(q) != len(mid):
            continue
        # weit entfernt: Projektion auf der falschen Seite oder ersetztes Dreieck -> gerade lassen
        ok = np.linalg.norm(q - coords[mid], axis=1) < 0.2 * np.linalg.norm(coords[a] - coords[b], axis=1)
        coords[mid[ok]] = q[ok]
