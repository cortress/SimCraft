"""Strömungsnetz (Phase 3): Tetraeder im Kern, Prismenschichten an den haftenden Wänden, Ausgabe als .su2.

Ablauf
1. Gebiets-BREP (Phase 2) in gmsh/OpenCASCADE einlesen, Größenfelder setzen (fein an Wänden, Nachlauf-Box bei
   AERO), Oberfläche vernetzen. Dreiecke je Fläche nach außen (aus dem Fluid heraus) ausrichten.
2. Prismenschichten selbst erzeugen (gmsh kann Wandschichten in 3D nur über die geo-Extrusion, die an den Nähten
   von OCC-Flächen scheitert): Knotennormalen (winkelgewichtet), an Kanten zu Öffnungen/Boden in deren Ebene
   gedreht, Schichtdicke je Knoten begrenzt durch den Abstand zur Gegenwand (Spalt) und geglättet, jedes Prisma
   auf positives Volumen geprüft.
3. Flächen, die an Schichtwände grenzen (Einlass, Auslass, Boden, Symmetrie), werden in ihrer Ebene mitgezogen:
   Randknoten auf die oberste Schicht, ein Band dahinter gleitend gestaucht – so bleibt ihr Netz gültig.
4. Der Kern (begrenzt von oberster Schicht + Öffnungen + übrigen Rändern) wird von gmsh mit Tetraedern gefüllt
   (geo-Volumen aus diskreten Flächen, gleiche Größenfelder).
5. Prismen + Tetraeder + Randmarker (= Gruppennamen des Gebiets) als .su2 in Metern schreiben.

Erste Zellhöhe: bei turbulenter Strömung aus y⁺ ≈ 1 (Wandschubspannung aus Reibungsbeiwert-Korrelation),
laminar aus der Netzgröße. Netzstufen grob / mittel / fein skalieren alle Größen.
Einheiten intern mm (wie das Gebiet), Ausgabe für SU2 in m.
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field, asdict

import numpy as np

import gmsh

from ..model import Study, AERO
from .domain import FlowDomain, _Model

LEVELS = {"coarse": ("Grob", 1.6), "medium": ("Mittel", 1.0), "fine": ("Fein", 0.65)}
LAYER_GROUPS = ("wall",)                 # haftende Wände bekommen Prismenschichten
# Fester Boden (Aero) ebenfalls: SST braucht an jeder haftenden Wand y⁺ ≈ 1. Ohne Schichten liegt die erste
# Bodenzelle ~50 mm hoch, ω an der Wand wird winzig, die Wirbelviskosität riesig und die Bodengrenzschicht
# verstopft den Kanal (Körper 30 m/s: Kern 30 -> 40 m/s, 600 Pa Druckabfall). SU2-Wandfunktionen stürzen ab.


# ================================================================== Kennzahlen, y⁺
def flow_reference(study: Study, dom: FlowDomain | None) -> tuple[float, float] | None:
    """(Geschwindigkeit U [m/s], Bezugslänge L [m]) – Aero: Anströmung und Bauteillänge; Fluid: mittlere
    Einlassgeschwindigkeit und Kreis-Ø der (ersten) Einlassfläche. None, wenn nicht bestimmbar."""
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
    """Gesamter Zufluss Q [m³/s] über alle Einlässe (FLUID), 0 wenn unbekannt."""
    if dom is None or study.kind == AERO:
        return 0.0
    fl, q = study.flow.fluid, 0.0
    for i, b in enumerate(study.bcs):
        if b.enabled and b.kind == "inlet":
            A = dom.areas.get(f"inlet_{i}", 0.0) * 1e-6
            q += {"velocity": b.value * A, "volume": b.value / 60000, "mass": b.value / fl.rho}[b.flow_spec]
    return q


def opening_velocities(study: Study, dom: FlowDomain | None) -> dict[str, float]:
    """Mittlere Geschwindigkeit je Öffnung [m/s] aus dem Zufluss (Auslässe: Zufluss anteilig nach Fläche).
    Der Umgebungsraum (Austritt ins Freie) zählt nicht."""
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
    """Bezugsgeschwindigkeit der Wandschichten: höchste zu erwartende Geschwindigkeit. Vorgabe (v_wall) oder
    die schnellste Öffnung, mindestens U. Bei einer Düse ist der Mund schneller als der Einlass – Schichten nach
    der Einlassgeschwindigkeit ergäben dort y⁺ ≫ 1."""
    if study.flow.v_wall > 0:
        return max(study.flow.v_wall, U)
    return max([U] + list(opening_velocities(study, dom).values()))


def is_turbulent(study: Study, Re: float) -> bool:
    t = study.flow.turbulence
    if t != "auto":
        return t == "sst"
    return Re >= (1000 if study.kind == AERO else 2300)


def skin_friction(Re: float, internal: bool) -> float:
    """Reibungsbeiwert c_f = τ_w / (½ ρ U²) turbulent: Rohr nach Blasius (Fanning), Platte 0,026 Re^(−1/7)."""
    Re = max(Re, 1e3)
    return 0.079 * Re ** -0.25 if internal else 0.026 * Re ** (-1 / 7)


def first_cell_height(U: float, L: float, nu: float, y_plus: float = 1.0, internal: bool = False) -> float:
    """Erste Zellhöhe [m] für den Ziel-y⁺: y = y⁺ ν / u_τ, u_τ = U √(c_f/2)."""
    cf = skin_friction(U * L / nu, internal)
    u_tau = U * math.sqrt(cf / 2)
    return y_plus * nu / max(u_tau, 1e-12)


def y_plus_of(y1_m: float, U: float, L: float, nu: float, internal: bool = False) -> float:
    cf = skin_friction(U * L / nu, internal)
    return y1_m * U * math.sqrt(cf / 2) / nu


@dataclass
class LayerSpec:
    n: int = 0                  # Anzahl Schichten (0 = keine)
    first: float = 0.0          # erste Zellhöhe [mm]
    ratio: float = 1.2          # Wachstum
    turbulent: bool = False
    y_plus: float = 0.0         # Ziel/Schätzung y⁺ der ersten Zelle

    @property
    def total(self) -> float:
        r = self.ratio
        return self.first * self.n if abs(r - 1) < 1e-9 else self.first * (r ** self.n - 1) / (r - 1)

    def fractions(self) -> np.ndarray:
        """Kumulierte Höhen der Schichtgrenzen 0 … 1 (Länge n+1)."""
        s = np.cumsum([0.0] + [self.first * self.ratio ** k for k in range(self.n)])
        return s / s[-1]


def layer_spec(h_wall: float, turbulent: bool, U: float, L: float, nu: float, internal: bool,
               y_plus: float = 1.0, max_layers: int = 30) -> LayerSpec:
    """Schichtaufbau zur Oberflächen-Netzgröße h_wall [mm]: oberste Schicht ≈ 0,4 h_wall (glatter Übergang zu den
    Tetraedern). Turbulent: erste Zelle aus y⁺, Anzahl daraus. Laminar: 6 Schichten, Wachstum 1,25."""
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


# ================================================================== Ergebnis
@dataclass
class FlowMesh:
    su2: str                                    # Pfad der .su2-Datei (m)
    level: str = "medium"
    n_nodes: int = 0
    n_tets: int = 0
    n_prisms: int = 0
    n_pyramids: int = 0                         # Auslauf der Schichten (Spalte, Berührstellen)
    h_wall: float = 0.0                         # mm
    h_far: float = 0.0                          # mm
    layers: dict = field(default_factory=dict)  # LayerSpec als dict
    U_wall: float = 0.0                         # Bezugsgeschwindigkeit der Schichten [m/s]
    h_min: float = 0.0                          # feinste Netzweite (enge Spalte) [mm]
    layer_scale_min: float = 1.0                # kleinste Schichtdicke relativ zur Vorgabe (Spalte, Ecken)
    layer_collapsed: float = 0.0                # Anteil der Wandknoten ohne Schicht (ausgelaufen)
    volume: float = 0.0                         # Summe Elementvolumen [mm³]
    min_volume: float = 0.0                     # kleinstes Elementvolumen [mm³]
    max_aspect: float = 0.0                     # größtes Seitenverhältnis Prisma (Kante / Höhe)
    markers: dict[str, int] = field(default_factory=dict)   # Marker -> Randelemente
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
        n = f"{self.n_nodes:,}".replace(",", ".")
        c = f"{self.n_cells:,}".replace(",", ".")
        s = f"Netz {LEVELS[self.level][0].lower()}: {n} Knoten, {c} Zellen"
        ly = self.layers
        if ly.get("n"):
            s += (f" · {ly['n']} Wandschichten, erste {ly['first'] * 1000:.3g} µm"
                  + (f" (y⁺ ≈ {ly['y_plus']:.2g})" if ly.get("turbulent") else "") + f", Wachstum {ly['ratio']:.3g}")
        return s


# ================================================================== Hilfen Geometrie
def _tri_normals(P, T):
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    return np.cross(b - a, c - a)                      # Länge = 2 × Fläche


def _vertex_normals(P, T, n_nodes):
    """Winkelgewichtete Knotennormalen (Einheitsvektoren) aus Dreiecken T."""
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
    """Signierte Teilvolumen eines Prismas (Boden B, Deckel U je (n,3,3)), Boden nach außen orientiert:
    gültig, wenn alle drei Teiltetraeder negativ sind (Bodennormale zeigt vom Deckel weg)."""
    a0, b0, c0 = B[:, 0], B[:, 1], B[:, 2]
    a1, b1, c1 = U[:, 0], U[:, 1], U[:, 2]
    return np.c_[_tet_vol(a0, b0, c0, a1), _tet_vol(b0, c0, a1, b1), _tet_vol(c0, a1, b1, c1)]


# ================================================================== Netzgrößen
def hydraulic_diameter(dom: FlowDomain) -> float:
    """Kleinster Kreis-Ø der Öffnungen [mm] (FLUID), sonst L/10."""
    ins = [a for g, a in dom.areas.items() if g.startswith(("inlet", "outlet"))]
    return min((4 * a / math.pi) ** 0.5 for a in ins) if ins else dom.ref_length / 10


GAP_CELLS = 8.0            # Zellen über einem engen Spalt (Stufe Mittel; grob 5, fein 12)
GAP_CLASSES = 5            # Feinstufen h, h/2, … h/16


def face_gaps(brep: str, faces, ref_length: float, inlet_faces=(), outlet_faces=()) -> tuple[dict, dict, dict]:
    """Geometrie-Analyse der Wandflächen vor dem eigentlichen Netz (grobe Vorvernetzung des Gebiets).

    Spaltweite [mm]: von Dreiecksmitten senkrecht ins Fluid bis zur nächsten Wand (20-%-Quantil je Fläche).
    Bohrung: Durchmesser; Schlitz: Schlitzhöhe; freie Außenfläche: groß.
    Gegenfläche: Fläche, die der Strahl trifft (zeigt, ob der Spalt zwischen zwei Teilen liegt).
    Durchströmung: zähe Ersatzströmung auf dem groben Netz (Darcy/Hele-Shaw: ∇·(k ∇φ) = 0 mit k = Wandabstand²,
    φ = 1 an den Einlässen, 0 an den Auslässen). u = k |∇φ| an der Fläche bezogen auf den Einlass. In Engstellen
    des Strömungswegs gilt u ≈ Q/A wie in der echten Strömung; tote Rillen (Gewinde, Rändel) und dünne Leckspalte
    zwischen Teilen bleiben nahe 0 (reibungsfreie Potentialströmung würde dort hohe Geschwindigkeiten zeigen).
    Rückgabe (Spaltweite, Gegenfläche, Durchströmung)."""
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
            except Exception:                              # ohne Potentialströmung: nur Spaltweiten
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
        d = -nrm[ok] / ln[ok, None]                       # ins Fluid (Dreiecke zeigen nach außen)
        o = (a[ok] + b[ok] + c[ok]) / 3 + d * 1e-6 * ref_length
        hits = []
        for oi, di in zip(o, d):
            if loc.IntersectWithLine(oi.tolist(), (oi + di * cap).tolist(), 1e-9, tt, x, pc, sub, cid, cell) \
                    and int(owner[int(cid)]) in faces:               # Öffnungen (Einlass, Umgebung) sind keine Wand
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
    """u = k|∇φ| je Wandfläche relativ zum Einlass (lineare Tetraeder, k = Wandabstand², φ = 1 Einlass, 0 Auslass,
    sonst ∂φ/∂n = 0)."""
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
    Ginv = np.linalg.inv(J)                                   # Zeilen: Ableitungen der Formfunktionen 1..3
    G = np.concatenate([-Ginv.sum(axis=2, keepdims=True), Ginv], axis=2).transpose(0, 2, 1)  # (n,4,3)
    V = np.abs(det) / 6
    wt = np.vstack([tri[f] for f in wall_faces if f in tri])  # Wandabstand der Tetraedermitten (Wand fein abgetastet)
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
    except TypeError:                                          # ältere SciPy
        sol, _ = cg(Kff, rhs, M=M, tol=1e-6, maxiter=3000)
    phi[free] = sol
    g = k * np.linalg.norm(np.einsum("nik,ni->nk", G, phi[T]), axis=1)    # u = k|∇φ| je Tetraeder
    gs, cnt = np.zeros(n), np.zeros(n)                        # Knotenwert: Mittel der angrenzenden Tetraeder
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
    """Netzweite [mm] für einen Spalt: GAP_CELLS Zellen über der Spaltweite (je Netzstufe skaliert)."""
    return gap / GAP_CELLS * LEVELS[level][1]


def mesh_sizes(dom: FlowDomain, level: str) -> tuple[float, float, float]:
    """(h_wall, h_far, h_wake) [mm] je Netzstufe. AERO: Wand L/50, außen L/3, Nachlauf L/15.
    FLUID: h = D_h/12 im ganzen Kanal, erst in großen Räumen (> D_h/2 von jeder Wand) bis 3 h."""
    f = LEVELS[level][1]
    L = dom.ref_length
    if dom.kind == AERO:
        return L / 50 * f, L / 3 * f, L / 15 * f
    h = min(hydraulic_diameter(dom) / 12, L / 30) * f
    return h, 3 * h, h


def _gap_classes(dom: FlowDomain, wall_faces, h_wall, level) -> dict[int, list[int]]:
    """Wandflächen nach Feinstufe k (Netzweite h_wall / 2^k) aus den Spaltweiten. Ohne Spaltweiten alle k = 0."""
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
            if k == 0:                                     # Kanal bis zur Mitte gleich fein
                d0, d1 = 0.5 * dh, 2 * dh
            else:                                          # enger Spalt: bis zur Spaltmitte, dann sanft gröber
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
        else:                                              # Kanal bis zur Mitte gleich fein
            dh = hydraulic_diameter(dom)
            d0, d1 = 0.5 * dh, 2 * dh
        for k, v in (("SizeMin", h_wall), ("SizeMax", h_far), ("DistMin", d0), ("DistMax", d1)):
            fld.setNumber(ft, k, v)
        fl.append(ft)
    if dom.kind == AERO:                                   # Nachlauf hinter dem Bauteil (2 L)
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
    # Krümmung: AERO 20 Elemente je Vollkreis. FLUID mit Spaltweiten ohne – Bohrungen sind über die Spaltweite
    # (Ø) aufgelöst, und kleine Radien an Außenflächen (Rändel, Gewinde im Umgebungsraum) bliebe sonst unnötig fein.
    curv = 0 if (dom.kind != AERO and getattr(dom, "face_gaps", None)) else 20
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curv)
    gmsh.option.setNumber("Mesh.MeshSizeMin", 0.25 * h_min)
    gmsh.option.setNumber("Mesh.MeshSizeMax", h_far)


# ================================================================== Hauptfunktion
def build(dom: FlowDomain, study: Study, out_dir: str, level: str = "medium", layers: bool = True,
          log=print) -> FlowMesh:
    """Vernetzt das Strömungsgebiet und schreibt out_dir/mesh.su2 (+ mesh.json, mesh_view.npz für die Anzeige)."""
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
    # Rückfallstufen: 1. Schichten überall; 2. ohne Schichten in den feinsten Spalten (Schlitze: dort schneiden sich
    # die Schichtoberflächen in engen Rundungen leicht); 3. ganz ohne Schichten (unten)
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
    if spec.n:                                             # Schätzung y⁺ der ersten Zelle (Vorgabedicke)
        res.layers["y_plus"] = y_plus_of(spec.first / 1000, Uw, L, fl.nu, dom.kind != AERO)
    res.seconds = time.perf_counter() - t0
    res.save(os.path.join(out_dir, "mesh.json"))
    return res


class _LayerError(RuntimeError):
    def __init__(self, msg, points=()):
        super().__init__(msg)
        self.points = list(points)                  # Schnittpunkte aus der Kernvernetzung (mm) – dort reparieren


REPAIR_ROUNDS = 4          # Schichten an gemeldeten Schnittpunkten auslaufen lassen, dann erneut vernetzen


def _intersection_points(lines) -> list[tuple[float, float, float]]:
    """Koordinaten aus gmsh-Meldungen „… intersect at point (x,y,z)“."""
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
    _runs[0] += 1                                          # eigener Modellname je Versuch (nach HXT-Fehlern
    with _Model(f"cfd_mesh_{_runs[0]}"):                   # blieb ein gleichnamiges Modell leer)
        gmsh.option.setNumber("Mesh.ElementOrder", 1)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.model.occ.importShapes(dom.brep)
        gmsh.model.occ.synchronize()
        vols = [t for _, t in gmsh.model.getEntities(3)]
        group_of = {t: g for g, ts in dom.groups.items() for t in ts}
        # Randflächen des Fluids mit Orientierung (innere Trennflächen zweier Fluidvolumen entfallen)
        sign: dict[int, int] = {}
        count: dict[int, int] = {}
        for v in vols:
            for _, t in gmsh.model.getBoundary([(3, v)], oriented=True, combined=False):
                sign[abs(t)] = 1 if t > 0 else -1
                count[abs(t)] = count.get(abs(t), 0) + 1
        faces = [f for f in sign if count[f] == 1]
        # keine Schichten an kaum durchströmten Flächen (tote Rillen, Gewinde, Passungsspalte, Außenflächen)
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

        # ---- Kern-Begrenzung: oberste Schicht, mitgezogene Nachbarflächen, übrige Flächen
        loop = []
        cap_tri: dict[int, np.ndarray] = {}
        lat_quads: dict[int, np.ndarray] = {}
        if lay is not None:
            coll = lay["collapsed"]                       # ausgelaufene Schicht: oberster Knoten = Wandknoten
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
                # bewegte innere Knoten bekommen neue Tags, Randknoten zur Wand -> oberste Schicht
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
        for f in faces:                                    # übrige Flächen als diskrete Kopie (gleiche Knoten)
            if f in (layered if lay is not None else []) or f in cap_tri:
                continue
            s = gmsh.model.addDiscreteEntity(2)
            gmsh.model.mesh.addElementsByType(s, 2, [], tri[f].ravel())
            loop.append(s)
            cap_tri[f] = tri[f]
        gmsh.model.geo.addVolume([gmsh.model.geo.addSurfaceLoop(loop)])
        gmsh.model.geo.synchronize()
        # HXT scheitert an knapp aneinanderliegenden Kernflächen (Schichten in engen Spalten); Delaunay ist dort
        # nachsichtiger. Wichtig: gmsh steht über die Python-API auf AbortOnError = 2 (Ausnahme). Bricht HXT so ab,
        # vernetzt gmsh danach im ganzen Prozess nichts mehr (selbst ein Würfel bleibt leer) – der Versuch ohne
        # Schichten wäre unmöglich. Mit 1 kehrt generate() ohne Ausnahme zurück, und es geht weiter.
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

    # ---- Zusammenbau: Schichtzellen (Prismen; wo die Schicht ausläuft Pyramiden und Tetraeder)
    lay_cells = {5: [], 6: [], 4: []}
    markers: dict[str, list] = {}
    extra = np.zeros((0, 3))
    if lay is not None:
        wn, wt, pos, coll = lay["nodes"], lay["tri"], lay["layer_pos"], lay["collapsed"]
        n_l = len(pos) - 1
        base = len(P)
        # Ebene k (0 = Wand, n_l = oberste): Tags; Zwischenebenen neu hinter P, ausgelaufene Knoten = Wandknoten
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
            p = cnt == 1                                     # a ausgelaufen: Grundfläche b0 c0 c1 b1, Spitze a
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
                    np.c_[a0, b0, b1][ca & ~cb],                 # Seitenfläche läuft zum Dreieck aus
                    np.c_[a0, b0, a1][cb & ~ca]])
    P = np.vstack([P, extra]) if len(extra) else P
    for f, t in cap_tri.items():
        markers.setdefault(group_of.get(f, "wall"), []).append(t)
    cells = {n: (np.vstack(v) if v else np.zeros((0, n), np.int64)) for n, v in lay_cells.items()}

    # ---- nur benutzte Knoten, Prüfungen, Ausgabe
    used = np.unique(np.concatenate([tets.ravel()] + [c.ravel() for c in cells.values()]))
    idx = np.full(len(P), -1, np.int64)
    idx[used] = np.arange(len(used))
    X = P[used]
    T4 = np.vstack([idx[tets], idx[cells[4]]])
    T5, T6 = idx[cells[5]], idx[cells[6]]
    vt = _tet_vol(X[T4[:, 0]], X[T4[:, 1]], X[T4[:, 2]], X[T4[:, 3]])
    flip = vt < 0                                          # SU2 erwartet positiv orientierte Tetraeder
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
        mk[g] = (mk[g][0][:, ::-1], mk[g][1][:, ::-1])       # SU2 erwartet Randnormalen ins Fluid (geprüft)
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
    """Richtet alle Flächen gleich aus (gemeinsame Kanten gegenläufig) und dann nach außen (Volumen > 0).
    Die Orientierung aus getBoundary passt nicht immer zur Dreiecksreihenfolge der OCC-Flächen."""
    owner: dict[tuple, tuple[int, bool]] = {}
    links: dict[int, list] = {f: [] for f in tri}
    for f, t in tri.items():
        for a, b in np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]):
            k = (a, b) if a < b else (b, a)
            o = owner.get(k)
            if o is None:
                owner[k] = (f, a < b)
            elif o[0] != f:
                same = o[1] == (a < b)                     # gleiche Laufrichtung -> eine Fläche umdrehen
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
    """Gaußscher Satz: Volumen aus den nach außen orientierten Randdreiecken = Gebietsvolumen."""
    T = np.vstack(list(tri.values()))
    v = float(np.einsum("ij,ij->i", P[T[:, 0]], np.cross(P[T[:, 1]], P[T[:, 2]])).sum() / 6)
    if dom.volume and (v <= 0 or abs(v - dom.volume) / dom.volume > 0.05):
        raise RuntimeError(f"Randnetz nicht geschlossen oder falsch orientiert (Volumen {v:.4g} statt "
                           f"{dom.volume:.4g} mm³).")


# ================================================================== Prismenschichten
def _layers(P, tri, layered, spec: LayerSpec, h_wall, log, face_scale=None, stop_faces=(), repair=()) -> dict:
    """Erzeugt die Schichtknoten. Rückgabe: nodes (Wandknoten-Tags), tri (Wanddreiecke), layer_pos
    (n+1, m, 3), neighbors {Fläche: (Dreiecke, (bewegte Knoten, neue Lage))}, lateral {Fläche: (k, 2) Kanten}."""
    from scipy.spatial import cKDTree
    wt = np.vstack([tri[f] for f in layered])
    wn = np.unique(wt)
    nP = len(P)
    loc = np.full(nP, -1, np.int64)
    loc[wn] = np.arange(len(wn))
    lt = loc[wt]
    W = P[wn]
    m = len(wn)
    nrm = -_vertex_normals(W, lt, m)                          # nach innen (ins Fluid)
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-300

    # Nachbarflächen (teilen Knoten mit den Schichtwänden): Normale in deren Ebene drehen
    others = [f for f in tri if f not in set(layered)]
    on_wall = np.zeros(nP, bool)
    on_wall[wn] = True
    touching = {f: np.unique(tri[f][on_wall[tri[f]]]) for f in others}
    touching = {f: v for f, v in touching.items() if len(v)}
    # Wände ohne Schichten (kaum durchströmt, Passungsspalt): werden nicht mitgezogen; die Schicht läuft an der
    # gemeinsamen Kante auf null aus (Dicke 0, danach Steigung begrenzt)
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

    # Spalt: Abstand zur gegenüberliegenden Wand entlang der Normale (Proben gegen alle Randknoten)
    # Für Knoten auf der Kante zu einer Nachbarfläche (Öffnung, Boden) zählen deren Knoten nicht: die Schicht
    # gleitet dort in der Ebene entlang. Alle anderen Wandknoten sehen den vollständigen Rand.
    edge = np.zeros(m, bool)
    edge[list(planes)] = True
    T0 = spec.total
    # Schichtstapel je Knoten: in fein vernetzten Spalten im Verhältnis der örtlichen Netzweite dünner (gleiche
    # Schichtzahl, erste Zelle entsprechend kleiner – dort ist die Strömung ohnehin schneller)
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
    # Dicke: höchstens 20 % des Spalts; wo das unter 15 % der Vorgabe fällt, läuft die Schicht aus (Dicke 0,
    # dort Pyramiden/Tetraeder statt Prismen). Danach Steigung zwischen Nachbarn auf 0,5 begrenzen.
    z_min = 0.15 * T0n
    thick = np.minimum(T0n, 0.2 * gap)
    thick[thick < z_min] = 0.0
    thick[stop_nodes] = 0.0
    if len(repair):                                          # gemeldete Schnittpunkte: Schicht dort auslaufen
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
    for it in range(30):                                     # ungültige Zellen: Dicke lokal verringern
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
    for it in range(12):                                     # auch die Zwischenschichten prüfen; ungültige Zellen
        coll = thick <= 0                                    # lassen die Schicht dort auslaufen statt alles zu
        layer_pos = W[None] + nrm[None] * (thick[None, :, None] * frac[:, None, None])   # verwerfen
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
    if na[coll].sum() > 0.5 * na.sum():                       # nach Fläche, nicht nach Knotenzahl (fein = viele)
        raise _LayerError("an mehr als der Hälfte der Wand ist kein Platz für Schichten")
    scale = thick / T0n

    # Nachbarflächen mitziehen: Randknoten -> oberste Schicht, Band dahinter gleitend gestaucht
    fixed = np.zeros(nP, bool)
    for f in tri:
        if f not in touching and f not in set(layered):
            fixed[tri[f].ravel()] = True                       # Knoten unbeteiligter Flächen bleiben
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
        # Ränder dieser Fläche, die an Schichtwände grenzen -> Seitenflächen der Prismen (Vierecke)
        fe = np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
        q = []
        for a, b in fe:
            k = (min(a, b), max(a, b))
            if k in wall_edges:
                wa, wb = wall_edges[k]
                q.append((wb, wa))                           # Wandkante umgekehrt -> nach außen
        lateral[f] = np.array(q, np.int64).reshape(-1, 2)
        neighbors[f] = (t, moved)
        # Prüfen: gestauchte Dreiecke dürfen nicht umklappen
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
    """Abstand entlang des Strahls O + t·D (D Einheitsvektor) bis zum ersten Randdreieck aus T (Knoten-Tags in P),
    ohne Dreiecke am eigenen Knoten `own`. Kandidaten: nächste Dreiecks-Schwerpunkte an Probenpunkten des
    Strahls bis `reach`. Exakter Schnitt nach Möller-Trumbore. Kein Treffer -> inf."""
    from scipy.spatial import cKDTree
    A, B, C = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    tree = cKDTree((A + B + C) / 3)
    kk = min(k, len(T))
    out = np.full(len(O), np.inf)
    samples = reach * np.array([0.0, 0.03, 0.07, 0.12, 0.2, 0.3, 0.45, 0.65, 0.85, 1.0])
    for i0 in range(0, len(O), batch):
        o, d, me = O[i0:i0 + batch], D[i0:i0 + batch], own[i0:i0 + batch]
        cand = np.hstack([tree.query(o + d * s, k=kk)[1].reshape(len(o), -1) for s in samples])
        cand = np.sort(cand, axis=1)                     # Doppelte entfernen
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
    """Dreht jedes Dreieck (Orientierung bleibt) so, dass ausgelaufene Knoten vorn stehen:
    1 ausgelaufen -> (a*, b, c), 2 ausgelaufen -> (a*, b*, c)."""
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
    """Je Wanddreieck: True, wenn die Schichtzelle zwischen Boden-Lage B und Deckel-Lage U ungültig ist
    (Prisma bzw. Pyramide/Tetraeder im Auslauf). Boden nach außen orientiert -> gültige Teilvolumen < 0."""
    r = _rotate_collapsed(lt, coll)
    cnt = coll[r].sum(axis=1)
    v = _prism_vols(B[r], U[r])
    ref = np.abs(v).max() + 1e-300
    nondeg = np.arange(3)[None, :] >= cnt[:, None]
    bad = np.any(nondeg & (v >= -1e-9 * ref), axis=1)
    tn, bn = _tri_normals(U, r), _tri_normals(B, r)
    flip = np.einsum("ij,ij->i", tn, bn) <= 0.1 * np.einsum("ij,ij->i", bn, bn)
    return bad | (flip & (cnt < 3))


# ================================================================== SU2-Datei
def write_su2(path, X, tets, prisms, markers: dict[str, tuple[np.ndarray, np.ndarray]], pyramids=None):
    """Schreibt ein 3D-SU2-Netz: Tetraeder (10), Prismen (13), Pyramiden (14), Randdreiecke (5) und
    -vierecke (9). Nummerierung 0-basiert, Knotenreihenfolge wie VTK."""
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
