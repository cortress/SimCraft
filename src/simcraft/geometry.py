"""CAD-Import (STEP/IGES/BREP) und Vernetzung mit gmsh/OpenCASCADE.

Liefert ein quadratisches Tetraedernetz (Tet10) plus die Oberflaechen-
dreiecke (Tri6) jeder CAD-Flaeche, damit Randbedingungen auf Flaechen
gesetzt werden koennen.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import numpy as np

import gmsh

CAD_EXTENSIONS = (".step", ".stp", ".iges", ".igs", ".brep", ".brp")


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
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")  # alles in mm
    gmsh.model.add("simcraft")


def load_cad(path: str) -> Geometry:
    """Liest eine CAD-Datei. Mehrere Koerper werden verschmolzen
    (fragment), damit sie ein zusammenhaengendes Netz bekommen."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in CAD_EXTENSIONS:
        raise ValueError(f"Dateiformat {ext} wird nicht unterstuetzt (STEP, IGES, BREP).")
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


def make_box(lx, ly, lz) -> Geometry:
    """Testgeometrie ohne Datei."""
    _init()
    gmsh.model.occ.addBox(0, 0, 0, lx, ly, lz)
    gmsh.model.occ.synchronize()
    return _describe("<box>")


def export_step(path: str):
    gmsh.write(path)


def face_triangulation(face_tags=None, size=None):
    """Grobe Visualisierungs-Triangulierung jeder Flaeche (vor dem Vernetzen)."""
    gmsh.model.mesh.clear()
    if size:
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", 0)
    gmsh.option.setNumber("Mesh.ElementOrder", 1)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 12)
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
    """
    gmsh.model.mesh.clear()
    gmsh.option.setNumber("Mesh.MeshSizeMax", size)
    gmsh.option.setNumber("Mesh.MeshSizeMin", size_min if size_min else size / 20)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curvature)
    gmsh.option.setNumber("Mesh.Algorithm", 6)       # Frontal-Delaunay 2D
    gmsh.option.setNumber("Mesh.Algorithm3D", 10)    # HXT, parallel
    gmsh.option.setNumber("Mesh.ElementOrder", 2)
    gmsh.option.setNumber("Mesh.SecondOrderLinear", 0)  # Mittelknoten auf CAD-Flaeche
    gmsh.option.setNumber("Mesh.HighOrderOptimize", 1)
    gmsh.option.setNumber("Mesh.Optimize", 1)
    if progress:
        progress("Flaechennetz ...")
    gmsh.model.mesh.generate(2)
    if progress:
        progress("Volumennetz (alle Kerne) ...")
    gmsh.model.mesh.generate(3)
    if progress:
        progress("Quadratische Elemente ...")
    # setOrder wird bei ElementOrder=2 automatisch ausgefuehrt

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
        try:
            up, _ = gmsh.model.getAdjacencies(2, f)
            face_vols[f] = [int(v) for v in up]
        except Exception:
            face_vols[f] = []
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
