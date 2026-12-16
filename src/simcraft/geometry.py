"""CAD-Import (STEP/IGES/BREP, STL) und Vernetzung mit gmsh/OpenCASCADE.

Liefert ein quadratisches Tetraedernetz (Tet10) plus die Oberflaechen-
dreiecke (Tri6) jeder CAD-Flaeche, damit Randbedingungen auf Flaechen
gesetzt werden koennen.

STL: Beim Laden wird das Dreiecksnetz nach Knickwinkel (40 Grad) in Flaechen eingeteilt
(gmsh classifySurfaces ohne Reparametrisierung) - das sind die anklickbaren Flaechen.
Beim Vernetzen parametrisiert gmsh die Oberflaeche neu (classifySurfaces mit Reparametrisierung,
createGeometry) und vernetzt sie in der gewuenschten Groesse; die dabei entstehenden Flaechenstuecke
werden den Flaechen wieder zugeordnet. Wichtig: das Netz der STL vor createGeometry nicht loeschen
(mesh.clear) - daran haengt die Parametrisierung.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import numpy as np

import gmsh

from . import mesh_repair

OCC_EXTENSIONS = (".step", ".stp", ".iges", ".igs", ".brep", ".brp")
STL_EXTENSIONS = (".stl",)
CAD_EXTENSIONS = OCC_EXTENSIONS + STL_EXTENSIONS
STL_FEATURE_ANGLE = 40.0      # Grad: Knick zwischen Nachbardreiecken, ab dem eine neue Flaeche beginnt

_stl = None                   # (P, T, L, comps) der zuletzt geladenen STL, sonst None


@dataclass
class Mesh:
    nodes: np.ndarray                 # (nn, 3) float64, mm
    tets: np.ndarray                  # (ne, 10) int64, gmsh-Knotenreihenfolge
    tet_volume: np.ndarray            # (ne,) int32: CAD-Volumen-Tag je Element
    face_tris: dict[int, np.ndarray]  # Flaechen-Tag -> (nt, 6) int64
    volumes: list[int] = field(default_factory=list)
    faces: list[int] = field(default_factory=list)
    face_vols: dict[int, list[int]] = field(default_factory=dict)   # Flaeche -> angrenzende Volumen

    def interface_faces(self, va: int, vb: int) -> list[int]:
        """Gemeinsame Flaechen zweier Koerper (verschmolzene Kontaktflaechen)."""
        return [f for f, vs in self.face_vols.items() if va in vs and vb in vs and f in self.face_tris]

    @property
    def n_nodes(self) -> int:
        return self.nodes.shape[0]

    @property
    def n_elements(self) -> int:
        return self.tets.shape[0]


@dataclass
class Geometry:
    path: str
    volumes: list[int]
    faces: list[int]
    bbox: tuple[float, float, float, float, float, float]
    face_area: dict[int, float]
    volume_size: dict[int, float]
    face_vols: dict[int, list[int]] = field(default_factory=dict)
    kind: str = "cad"                 # "cad" (OpenCASCADE) oder "stl" (Dreiecksnetz)
    note: str = ""                    # Hinweis zum Import (z. B. STL ausgedünnt)
    preview_missing: list[int] = field(default_factory=list)   # Flächen ohne Vorschau (gmsh gescheitert)

    def touching_pairs(self) -> list[tuple[int, int]]:
        """Koerperpaare mit gemeinsamer Flaeche (fuer Schweissnaehte)."""
        out = set()
        for vs in self.face_vols.values():
            if len(vs) >= 2:
                out.add(tuple(sorted(vs[:2])))
        return sorted(out)

    @property
    def diagonal(self) -> float:
        x0, y0, z0, x1, y1, z1 = self.bbox
        return float(np.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2))


def _init():
    if gmsh.isInitialized():
        gmsh.finalize()
    gmsh.initialize(interruptible=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.Verbosity", 2)
    gmsh.option.setNumber("General.NumThreads", os.cpu_count() or 1)
    # Flächennetz nur mit einem Thread: parallel scheitert/abstürzt gmsh 4.15 an großen Baugruppen (Issue 1:
    # 37 Körper, 2746 BSpline-Flächen – 16 Threads "unable to find"/Zugriffsverletzung, 1 Thread fehlerfrei).
    gmsh.option.setNumber("Mesh.MaxNumThreads2D", 1)
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")  # alles in mm
    gmsh.model.add("simcraft")


def load_cad(path: str) -> Geometry:
    """Liest eine CAD-Datei. Mehrere Koerper werden verschmolzen
    (fragment), damit sie ein zusammenhaengendes Netz bekommen."""
    global _stl
    ext = os.path.splitext(path)[1].lower()
    if ext not in CAD_EXTENSIONS:
        raise ValueError(f"Dateiformat {ext} wird nicht unterstuetzt (STEP, IGES, BREP, STL).")
    _stl = None
    if ext in STL_EXTENSIONS:
        return _load_stl(path)
    _init()
    gmsh.model.occ.importShapes(path, highestDimOnly=True)
    gmsh.model.occ.synchronize()
    vols = gmsh.model.getEntities(3)
    if not vols:
        raise ValueError("Die Datei enthaelt keine Volumenkoerper (nur Flaechen/Kurven).")
    if len(vols) > 1:
        gmsh.model.occ.fragment(vols[:1], vols[1:])
        gmsh.model.occ.removeAllDuplicates()
        gmsh.model.occ.synchronize()
    return _describe(path)


def _describe(path: str) -> Geometry:
    vols = [t for _, t in gmsh.model.getEntities(3)]
    faces = [t for _, t in gmsh.model.getEntities(2)]
    bb = gmsh.model.getBoundingBox(-1, -1)
    face_area = {t: gmsh.model.occ.getMass(2, t) for t in faces}
    vol_size = {t: gmsh.model.occ.getMass(3, t) for t in vols}
    face_vols = {}
    for t in faces:
        try:
            face_vols[t] = [int(v) for v in gmsh.model.getAdjacencies(2, t)[0]]
        except Exception:
            face_vols[t] = []
    return Geometry(path, vols, faces, tuple(bb), face_area, vol_size, face_vols)


# ----------------------------------------------------------------------------- STL
# STL-Oberflaeche: gmsh vernetzt sie neu (Reparametrisierung). Robust auch bei Splitterdreiecken aus CAD-Exporten
# (Faecher auf Deckeln, lange Streifen) - das eigene Verfeinern der Dreiecke (refine_triangles) haengt/stuerzt
# dort ab. Verfeinern nur noch als Rueckfall, falls die Neuvernetzung scheitert.
STL_FINE_TRIS = int(os.environ.get("SIMCRAFT_STL_FINE", 0))


def _read_stl(path: str):
    """STL lesen (ASCII/binaer, gmsh), doppelte Punkte verschmelzen, nach Knickwinkel in Flaechen teilen.
    Rueckgabe: Punkte (n,3) mm, Dreiecke (m,3), Flaechennummer je Dreieck (m,), Info-Text."""
    _init()
    try:
        gmsh.merge(path)
    except Exception as ex:  # noqa: BLE001
        raise ValueError(f"STL-Datei nicht lesbar: {ex}") from ex
    gmsh.model.mesh.removeDuplicateNodes()
    tags, coords, _ = gmsh.model.mesh.getNodes()
    if len(tags) == 0:
        raise ValueError("Die STL-Datei enthaelt keine Dreiecke.")
    info = ""
    gmsh.model.mesh.classifySurfaces(STL_FEATURE_ANGLE * math.pi / 180, True, False, math.pi)
    tags, coords, _ = gmsh.model.mesh.getNodes()
    lut = _lookup(tags)
    T, L = [], []
    for _, s in gmsh.model.getEntities(2):
        types, _, enodes = gmsh.model.mesh.getElements(2, s)
        for t, en in zip(types, enodes):
            if t == 2:
                tri = lut[np.asarray(en, dtype=np.int64)].reshape(-1, 3)
                T.append(tri)
                L.append(np.full(len(tri), s, dtype=np.int64))
    if not T:
        raise ValueError("Die STL-Datei enthaelt keine Dreiecke.")
    T, L = np.vstack(T), np.concatenate(L)
    P = coords.reshape(-1, 3)
    # entartete Dreiecke (Flaeche 0) weglassen
    a = np.linalg.norm(np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]), axis=1)
    keep = a > 1e-12 * max(a.max(), 1e-30)
    T, L = T[keep], L[keep]
    used = np.unique(T)
    remap = np.full(P.shape[0], -1, dtype=np.int64)
    remap[used] = np.arange(used.size)
    return P[used].copy(), remap[T], L, info


def _stl_edges(T):
    e = np.sort(np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    key, inv, cnt = np.unique(e, axis=0, return_inverse=True, return_counts=True)
    return key, inv.ravel(), cnt


def _stl_components(T, L):
    """Zusammenhaengende Schalen (je eine Liste von Flaechennummern)."""
    labs = np.unique(L)
    idx = {int(s): i for i, s in enumerate(labs)}
    parent = list(range(len(labs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    # Flaechen, die einen Punkt teilen, gehoeren zur selben Schale
    pts, lab = T.ravel(), np.repeat(L, 3)
    owner = np.full(T.max() + 1, -1, dtype=np.int64)
    owner[pts] = lab
    pairs = np.unique(np.stack([lab, owner[pts]], 1), axis=0)
    for s, o in pairs[pairs[:, 0] != pairs[:, 1]]:
        a, b = find(idx[int(s)]), find(idx[int(o)])
        if a != b:
            parent[a] = b
    groups = {}
    for s in labs:
        groups.setdefault(find(idx[int(s)]), []).append(int(s))
    return list(groups.values())


def _stl_volume(P, T):
    """Eingeschlossenes Volumen (Gauss), Vorzeichen zeigt die Orientierung."""
    return float(np.einsum("ij,ij->i", P[T[:, 0]], np.cross(P[T[:, 1]], P[T[:, 2]])).sum() / 6.0)


def refine_triangles(P, T, L, h: float, max_tris: int = 3_000_000):
    """Konforme Verfeinerung: jede Kante > h wird halbiert (Rot-Gruen-Muster), bis alle Kanten <= h sind.
    Ebene Flaechen bleiben eben, Flaechennummern (L) werden vererbt."""
    for _ in range(40):
        key, inv, _ = _stl_edges(T)
        ln = np.linalg.norm(P[key[:, 0]] - P[key[:, 1]], axis=1)
        split = ln > h
        if not split.any() or len(T) > max_tris:
            break
        mid = np.full(len(key), -1, dtype=np.int64)
        mid[split] = np.arange(int(split.sum())) + P.shape[0]
        P = np.vstack([P, 0.5 * (P[key[split, 0]] + P[key[split, 1]])])
        n = len(T)
        m = mid[inv].reshape(3, n).T            # Mittelpunkt der Kanten 0-1, 1-2, 2-0
        s = m >= 0
        cnt = s.sum(1)
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        m01, m12, m20 = m[:, 0], m[:, 1], m[:, 2]
        out, lab = [T[cnt == 0]], [L[cnt == 0]]
        k = cnt == 3
        for tri in ((a, m01, m20), (m01, b, m12), (m20, m12, c), (m01, m12, m20)):
            out.append(np.stack([x[k] for x in tri], 1))
            lab.append(L[k])
        for j, (p, q, r, mm) in enumerate(((a, b, c, m01), (b, c, a, m12), (c, a, b, m20))):
            k = (cnt == 1) & s[:, j]
            out += [np.stack([p[k], mm[k], r[k]], 1), np.stack([mm[k], q[k], r[k]], 1)]
            lab += [L[k], L[k]]
        for j, (p, q, r, mpq, mqr) in enumerate(((a, b, c, m01, m12), (b, c, a, m12, m20), (c, a, b, m20, m01))):
            k = (cnt == 2) & ~s[:, (j + 2) % 3]    # Kante r-p bleibt ganz
            out += [np.stack([p[k], mpq[k], r[k]], 1), np.stack([mpq[k], q[k], mqr[k]], 1),
                    np.stack([mpq[k], mqr[k], r[k]], 1)]
            lab += [L[k]] * 3
        T, L = np.vstack(out), np.concatenate(lab)
    return P, T, L


def _build_stl_model(P, T, L, comps):
    """Diskretes gmsh-Modell: eine Flaeche je Flaechennummer, ein Volumen je geschlossener Schale."""
    _init()
    labs = [int(s) for s in np.unique(L)]
    for s in labs:
        gmsh.model.addDiscreteEntity(2, s)
    gmsh.model.mesh.addNodes(2, labs[0], np.arange(1, P.shape[0] + 1), P.ravel())
    for s in labs:
        gmsh.model.mesh.addElementsByType(s, 2, [], (T[L == s] + 1).ravel())
    gmsh.model.mesh.createTopology()
    for comp in comps:
        sl = gmsh.model.geo.addSurfaceLoop(comp)
        gmsh.model.geo.addVolume([sl])
    gmsh.model.geo.synchronize()


def _write_stl(path, P, T):
    """Binaere STL schreiben (fuer die Neuvernetzung feiner STL)."""
    rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["v"] = P[T]
    with open(path, "wb") as f:
        f.write(b"SimCraft".ljust(80, b" "))
        f.write(np.uint32(len(T)).tobytes())
        f.write(rec.tobytes())


def _build_stl_remesh(P, T, L, comps):
    """Feine STL: gmsh parametrisiert die Flaechenstuecke neu (classifySurfaces + createGeometry) und vernetzt die
    Oberflaeche selbst. Das ist bei feinen, gleichmaessigen STL robust (Verfeinern der Dreiecke wuerde ein riesiges
    Netz ergeben, Ausduennen erzeugt Splitter, an denen der Vernetzer abstuerzt). gmsh teilt dabei Flaechen in
    Stuecke; Rueckgabe: Stueck -> Flaechennummer der Geometrie."""
    import tempfile
    from scipy.spatial import cKDTree
    tmp = os.path.join(tempfile.mkdtemp(prefix="simcraft_stl_"), "fein.stl")
    _write_stl(tmp, P, T)
    _init()
    gmsh.merge(tmp)
    gmsh.model.mesh.removeDuplicateNodes()
    gmsh.model.mesh.classifySurfaces(STL_FEATURE_ANGLE * math.pi / 180, True, True, math.pi)
    tree = cKDTree(P[T].mean(axis=1))
    tags, coords, _ = gmsh.model.mesh.getNodes()
    lut, X = _lookup(tags), coords.reshape(-1, 3)
    patch = {}
    for _, s in gmsh.model.getEntities(2):
        types, _, enodes = gmsh.model.mesh.getElements(2, s)
        tri = np.vstack([lut[np.asarray(e, dtype=np.int64)].reshape(-1, 3) for t, e in zip(types, enodes) if t == 2])
        lab = L[tree.query(X[tri].mean(axis=1))[1]]
        patch[s] = int(np.bincount(lab).argmax())
    gmsh.model.mesh.createGeometry()
    for comp in comps:
        sl = gmsh.model.geo.addSurfaceLoop([s for s, lab in patch.items() if lab in comp])
        gmsh.model.geo.addVolume([sl])
    gmsh.model.geo.synchronize()
    try:
        os.remove(tmp)
    except OSError:
        pass
    return patch


def _load_stl(path: str) -> Geometry:
    global _stl
    P, T, L, info = _read_stl(path)
    from .i18n import grp
    info = f"{grp(len(T))} Dreiecke, Oberfläche wird beim Vernetzen neu aufgebaut"
    _, _, cnt = _stl_edges(T)
    if (cnt != 2).any():
        n_open, n_multi = int((cnt == 1).sum()), int((cnt > 2).sum())
        raise ValueError(
            "Die STL-Datei ist kein geschlossener Volumenkoerper "
            f"({n_open} offene Kanten, {n_multi} Kanten mit mehr als zwei Dreiecken).\n\n"
            "Bitte das Netz im CAD- oder Slicer-Programm reparieren (Loecher schliessen, "
            "Ueberschneidungen entfernen) oder das Modell als STEP exportieren.")
    comps = _stl_components(T, L)
    _stl = (P, T, L, comps)
    _build_stl_model(P, T, L, comps)
    vols = [t for _, t in gmsh.model.getEntities(3)]
    faces = [int(s) for s in np.unique(L)]
    tri_area = 0.5 * np.linalg.norm(np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]), axis=1)
    face_area = {s: float(tri_area[L == s].sum()) for s in faces}
    vol_size, face_vols = {}, {}
    for v, comp in zip(vols, comps):
        m = np.isin(L, comp)
        vol_size[v] = abs(_stl_volume(P, T[m]))
        for s in comp:
            face_vols[s] = [v]
    lo, hi = P.min(0), P.max(0)
    return Geometry(path, vols, faces, (*lo, *hi), face_area, vol_size, face_vols, kind="stl", note=info)


def make_box(lx, ly, lz) -> Geometry:
    """Testgeometrie ohne Datei."""
    global _stl
    _stl = None
    _init()
    gmsh.model.occ.addBox(0, 0, 0, lx, ly, lz)
    gmsh.model.occ.synchronize()
    return _describe("<box>")


def export_step(path: str):
    gmsh.write(path)


def face_triangulation(face_tags=None, size=None, curvature=12, size_min=0.0):
    """Grobe Visualisierungs-Triangulierung jeder Flaeche (vor dem Vernetzen)."""
    if _stl is not None:                      # STL: die Dreiecke der Datei selbst
        P, T, L, _ = _stl
        return P.copy(), {int(s): T[L == s] for s in np.unique(L) if face_tags is None or int(s) in face_tags}
    gmsh.model.mesh.clear()
    if size:
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size_min)
    gmsh.option.setNumber("Mesh.ElementOrder", 1)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curvature)
    gmsh.model.mesh.generate(2)
    out = {}
    node_tags, coords, _ = gmsh.model.mesh.getNodes()
    lookup = _lookup(node_tags)
    coords = coords.reshape(-1, 3)
    for _, tag in gmsh.model.getEntities(2):
        if face_tags is not None and tag not in face_tags:
            continue
        types, _, enodes = gmsh.model.mesh.getElements(2, tag)
        for t, en in zip(types, enodes):
            if t == 2:
                out[tag] = lookup[np.asarray(en, dtype=np.int64)].reshape(-1, 3)
    gmsh.model.mesh.clear()
    return coords, out


def _lookup(node_tags):
    node_tags = np.asarray(node_tags, dtype=np.int64)
    lut = np.full(int(node_tags.max()) + 1, -1, dtype=np.int64)
    lut[node_tags] = np.arange(node_tags.size)
    return lut


def generate_mesh(size: float, size_min: float | None = None,
                  curvature: int = 12, progress=None) -> Mesh:
    """Erzeugt das Tet10-Netz auf dem aktuell geladenen Modell.

    size: maximale Elementkantenlaenge [mm]; curvature: Elemente pro 2*pi
    an gekruemmten Flaechen (0 = aus).
    STL: Oberflaeche neu vernetzt (Rueckfall: Dreiecke der Datei verfeinert), Mittelknoten gerade.
    """
    stl = _stl is not None
    patch = None                                   # feine STL: gmsh-Flächenstück -> Fläche der Geometrie
    if stl:
        P, T, L, comps = _stl
        if len(T) > STL_FINE_TRIS:
            if progress:
                progress("STL-Oberfläche neu aufbauen ...")
            try:
                patch = _build_stl_remesh(P, T, L, comps)
            except Exception:  # noqa: BLE001  -> Rückfall: Dreiecke der Datei verfeinern
                patch = None
        if patch is None:
            if progress:
                progress("STL-Oberfläche verfeinern ...")
            P, T, L = refine_triangles(P, T, L, size)
            _build_stl_model(P, T, L, comps)
    else:
        gmsh.model.mesh.clear()

    def opts(alg3d=10):
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size_min if size_min else size / 20)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0 if stl else curvature)
        gmsh.option.setNumber("Mesh.Algorithm", 6)       # Frontal-Delaunay 2D
        gmsh.option.setNumber("Mesh.Algorithm3D", alg3d)  # 10 = HXT, parallel; 1 = Delaunay
        # linear vernetzen, erst das fertige Volumennetz wird quadratisch (setOrder unten): gmsh optimiert sonst
        # schon das Flächennetz quadratisch und kommt an Gussteilen damit nicht zu Ende
        # (STL bleibt wie bis 0.10.1 direkt quadratisch, die Umstellung betrifft nur CAD-Teile)
        gmsh.option.setNumber("Mesh.ElementOrder", 2 if stl else 1)
        gmsh.option.setNumber("Mesh.SecondOrderLinear", 1 if stl else 0)  # Mittelknoten auf CAD-Flaeche
        gmsh.option.setNumber("Mesh.HighOrderOptimize", 0)  # dafür mesh_repair.straighten
        gmsh.option.setNumber("Mesh.Optimize", 1)
    opts()
    cad_faces = [t for _, t in gmsh.model.getEntities(2)]
    cad_model, hull = gmsh.model.getCurrent(), False
    cad_vols = {} if stl else {f: [int(v) for v in gmsh.model.getAdjacencies(2, f)[0]] for f in cad_faces}
    try:
        if progress:
            progress("Flaechennetz ...")
        if stl:
            gmsh.model.mesh.generate(2)
        else:
            mesh_repair.mesh_surfaces(progress)
            hull = mesh_repair.untangle_model(progress)
        if progress:
            progress("Volumennetz (alle Kerne) ...")
        gmsh.model.mesh.generate(3)
    except Exception as ex:  # noqa: BLE001
        if not stl:
            mesh_repair.drop_hull(cad_model)
            raise
        raise ValueError("Die STL-Oberfläche lässt sich nicht mit Tetraedern füllen (vermutlich überschneiden sich "
                         "Dreiecke). Bitte das Netz reparieren oder das Modell als STEP exportieren.\n\n"
                         f"gmsh: {ex}") from ex
    finally:
        gmsh.option.setNumber("Mesh.MeshOnlyEmpty", 0)
    if progress:
        progress("Quadratische Elemente ...")
    if not stl:
        gmsh.model.mesh.setOrder(2)

    node_tags, coords, _ = gmsh.model.mesh.getNodes()
    coords = coords.reshape(-1, 3)
    lut = _lookup(node_tags)

    tets, tet_vol = [], []
    vols = [t for _, t in gmsh.model.getEntities(3)]
    for v in vols:
        types, _, enodes = gmsh.model.mesh.getElements(3, v)
        for t, en in zip(types, enodes):
            if t != 11:  # 11 = Tet10
                raise RuntimeError(f"Unerwarteter Elementtyp {t} im Volumen {v}")
            c = lut[np.asarray(en, dtype=np.int64)].reshape(-1, 10)
            tets.append(c)
            tet_vol.append(np.full(c.shape[0], v, dtype=np.int32))
    if not tets:
        raise RuntimeError("Vernetzung hat keine Tetraeder erzeugt.")
    tets = np.vstack(tets)
    tet_vol = np.concatenate(tet_vol)

    faces = [t for _, t in gmsh.model.getEntities(2)]
    face_tris = {}
    for f in faces:
        types, _, enodes = gmsh.model.mesh.getElements(2, f)
        for t, en in zip(types, enodes):
            if t == 9:  # Tri6
                face_tris[f] = lut[np.asarray(en, dtype=np.int64)].reshape(-1, 6)
    if hull:
        mesh_repair.drop_hull(cad_model)
        faces = cad_faces
        mesh_repair.curve_midnodes(coords, face_tris)
    if not stl:
        n_flat, left = mesh_repair.lift_slivers(coords, tets)
        mesh_repair.straighten(coords, tets)
        if n_flat and progress:
            progress(f"Netz: {n_flat} sehr flache Elemente aufgerichtet, {left} bleiben flach.")

    # unbenutzte Knoten (z.B. von Kurven/Punkten) entfernen und neu nummerieren
    used = np.zeros(coords.shape[0], dtype=bool)
    used[tets.ravel()] = True
    remap = np.cumsum(used) - 1
    nodes = coords[used].copy()
    tets = remap[tets]
    face_tris = {f: remap[t] for f, t in face_tris.items()}
    _orient_face_tris(nodes, tets, face_tris)
    face_vols = {}
    for f in faces:
        if not stl:
            face_vols[f] = cad_vols[f]
            continue
        try:
            up, _ = gmsh.model.getAdjacencies(2, f)
            face_vols[f] = [int(v) for v in up]
        except Exception:
            face_vols[f] = []
    if patch is not None:                          # Flächenstücke wieder zu den Flächen der Geometrie
        merged, fv = {}, {}
        for f, tri in face_tris.items():
            merged.setdefault(patch.get(f, f), []).append(tri)
        for f in faces:
            fv[patch.get(f, f)] = face_vols.get(f, [])
        face_tris = {f: np.vstack(t) for f, t in merged.items()}
        faces, face_vols = sorted(face_tris), fv
    return Mesh(nodes, tets, tet_vol, face_tris, vols, faces, face_vols)


def _orient_face_tris(nodes, tets, face_tris):
    """Dreht die Oberflaechendreiecke so, dass ihre Normale aus dem Material
    zeigt (wichtig fuer Druck). Innenflaechen zwischen zwei Koerpern bleiben
    wie sie sind."""
    if not face_tris:
        return
    # Tet-Flaechen (Ecken) -> gegenueberliegender Knoten
    tf = np.array([[0, 1, 2, 3], [0, 1, 3, 2], [0, 2, 3, 1], [1, 2, 3, 0]])
    corners = tets[:, :4]
    keys, opp = [], []
    for a, b, c, d in tf:
        k = np.sort(corners[:, [a, b, c]], axis=1)
        keys.append(k)
        opp.append(corners[:, d])
    keys = np.vstack(keys)
    opp = np.concatenate(opp)
    nn = np.int64(nodes.shape[0])
    code = (keys[:, 0] * nn + keys[:, 1]) * nn + keys[:, 2]
    order = np.argsort(code)
    code_s = code[order]
    for f, tri in face_tris.items():
        k = np.sort(tri[:, :3], axis=1)
        q = (k[:, 0] * nn + k[:, 1]) * nn + k[:, 2]
        pos = np.searchsorted(code_s, q)
        pos = np.clip(pos, 0, code_s.size - 1)
        ok = code_s[pos] == q
        o = opp[order[pos]]
        p0, p1, p2 = nodes[tri[:, 0]], nodes[tri[:, 1]], nodes[tri[:, 2]]
        n = np.cross(p1 - p0, p2 - p0)
        inward = np.einsum("ij,ij->i", n, nodes[o] - p0) > 0
        flip = ok & inward
        if flip.any():
            t = tri[flip]
            # Ecken 1<->2 tauschen, Mittelknoten: (0,1)->(0,2), (1,2) bleibt, (2,0)->(1,0)
            tri[flip] = t[:, [0, 2, 1, 5, 4, 3]]
