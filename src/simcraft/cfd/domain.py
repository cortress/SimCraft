"""Strömungsgebiet (Phase 2): aus dem CAD-Bauteil das Fluidvolumen erzeugen und dessen Randflächen einteilen.

AERO  – virtueller Windkanal: Quader um das Bauteil (Abstände in Bauteillängen L), Bauteil ausgeschnitten.
        Ränder: inlet (vor dem Bauteil), outlet (dahinter), far (Seiten/oben, reibungsfrei), ground (Boden, optional),
        body (Bauteilflächen = haftende Wand).
FLUID – Durchströmung: entweder ist das Bauteil selbst der Fluidkörper ("solid"), oder der Hohlraum im Bauteil
        ("cavity"). Im Hohlraum-Modus schließt SimCraft jede Öffnung mit einem Deckel: Der Nutzer klickt die
        ebene Stirnfläche (z. B. Ringfläche am Rohrende) an, der Deckel ist die größte innere Kontur dieser Fläche.
        „Austritt ins Freie“ (Düsen, Sprinkler): nur die Einlässe bekommen Deckel; stromauf davon füllt ein Stopfen
        (Deckel nach außen extrudiert) die Zuleitung. Fluid ist dann der Hohlraum samt Umgebungsquader um das Bauteil,
        dessen Außenflächen sind der Auslass (outlet_free, Umgebungsdruck). Der Strahl tritt frei aus – auch aus
        Schlitzen auf gekrümmten Flächen, die sich nicht mit einem ebenen Deckel schließen lassen.

Spaltweiten (face_gaps): für jede Wandfläche des Gebiets der Abstand zur gegenüberliegenden Wand (Strahl von der Wand
ins Fluid). Das Netz wird danach flächenweise verfeinert (enge Schlitze, kleine Blenden), statt überall gleich fein –
aber nur, wo eine grobe Potentialströmung (Einlass -> Auslass) tatsächlich Strömung zeigt. Tote Rillen (Gewinde,
Rändel, Passungsspalte zwischen Teilen) bleiben grob und ohne Wandschichten (quiet_faces).

Das Gebiet wird als BREP gespeichert (mm) und in einem eigenen gmsh-Modell erzeugt; das Bauteil-Modell
("simcraft") bleibt unverändert aktiv. Flächen werden nach dem Wiedereinlesen geometrisch eingeteilt
(Lage auf den Kanalebenen, Deckel-Schwerpunkte, Abgleich Schwerpunkt + Fläche mit den CAD-Flächen).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

import numpy as np

import gmsh

from ..model import Study, AERO, FLUID

AXES = {"X": 0, "Y": 1, "Z": 2}
WALL_KINDS = ("slip_wall", "symmetry")


@dataclass
class FlowDomain:
    kind: str
    brep: str                                           # Pfad der Gebiets-BREP (mm)
    groups: dict[str, list[int]]                        # Marker -> Flächen-Tags in der BREP
    face_origin: dict[int, int] = field(default_factory=dict)   # Gebietsfläche -> CAD-Fläche (Bauteilwände)
    bbox: tuple = ()                                    # Gebiet (mm)
    body_bbox: tuple = ()                               # Bauteil (mm)
    ref_length: float = 0.0                             # L [mm]
    ref_area: float = 0.0                               # Stirnfläche quer zur Strömung [mm²] (AERO)
    volume: float = 0.0                                 # Fluidvolumen [mm³]
    flow_axis: int = 0
    flow_sign: int = 1
    warnings: list[str] = field(default_factory=list)
    areas: dict[str, float] = field(default_factory=dict)       # Marker -> Fläche [mm²]
    # FLUID: Auslass-Verlängerung je Marker: [(Mitte der Bauteil-Öffnung [mm], Normale nach außen, Radius [mm],
    # Länge [mm])]. Ausgewertet wird an der Bauteil-Öffnung, nicht am Ende der Verlängerung.
    outlet_planes: dict = field(default_factory=dict)
    face_gaps: dict[int, float] = field(default_factory=dict)    # Gebietsfläche -> Spaltweite [mm] (FLUID)
    min_gap: float = 0.0                                # engster Spalt [mm] (FLUID)
    gap_between: dict[int, list] = field(default_factory=dict)  # Fläche -> [Körper, Körper] bei Spalt zwischen Teilen
    n_bodies: int = 1                                   # Körper im CAD-Modell
    free_outlet: bool = False                           # Austritt ins Freie (Umgebungsquader)
    face_flow: dict[int, float] = field(default_factory=dict)   # Fläche -> |v|/v_Einlass aus Potentialströmung
    quiet_faces: list[int] = field(default_factory=list)  # kaum durchströmt: nicht verfeinert, ohne Wandschichten

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.__dict__, f, indent=1)

    @staticmethod
    def load(path) -> "FlowDomain":
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        d["groups"] = {k: [int(x) for x in v] for k, v in d["groups"].items()}
        d["face_origin"] = {int(k): int(v) for k, v in d["face_origin"].items()}
        d["face_gaps"] = {int(k): float(v) for k, v in d.get("face_gaps", {}).items()}
        d["gap_between"] = {int(k): v for k, v in d.get("gap_between", {}).items()}
        d["face_flow"] = {int(k): float(v) for k, v in d.get("face_flow", {}).items()}
        known = set(FlowDomain.__dataclass_fields__)
        d = {k: v for k, v in d.items() if k in known}
        return FlowDomain(**d)

    def summary(self) -> str:
        n = {k: len(v) for k, v in self.groups.items() if v}
        return (f"Gebiet {self.bbox[3] - self.bbox[0]:.4g} × {self.bbox[4] - self.bbox[1]:.4g} × "
                f"{self.bbox[5] - self.bbox[2]:.4g} mm, Fluidvolumen {self.volume / 1e6:.4g} l, Ränder: "
                + ", ".join(f"{k} ({v})" for k, v in n.items()))


# ------------------------------------------------------------------ gmsh-Hilfen
class _Model:
    """Eigenes gmsh-Modell; stellt danach das vorherige Modell wieder her."""

    def __init__(self, name):
        self.name = name

    def __enter__(self):
        self.prev = gmsh.model.getCurrent() if gmsh.isInitialized() else None
        if not gmsh.isInitialized():
            gmsh.initialize(interruptible=False)
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.model.add(self.name)
        return self

    def __exit__(self, *exc):
        gmsh.model.setCurrent(self.name)
        gmsh.model.remove()
        if self.prev:
            gmsh.model.setCurrent(self.prev)


def _import_cad(path):
    if path.lower().endswith(".stl"):
        raise ValueError("Strömungsstudien brauchen ein CAD-Modell (STEP, IGES oder BREP). Eine STL-Datei ist nur ein "
                         "Dreiecksnetz ohne Volumenbeschreibung – bitte das Modell als STEP exportieren.")
    gmsh.model.occ.importShapes(path, highestDimOnly=True)
    gmsh.model.occ.synchronize()
    vols = gmsh.model.getEntities(3)
    if len(vols) > 1:
        gmsh.model.occ.fragment(vols[:1], vols[1:])
        gmsh.model.occ.removeAllDuplicates()
        gmsh.model.occ.synchronize()
    return [t for _, t in gmsh.model.getEntities(3)]


def _face_sig(tag):
    occ = gmsh.model.occ
    return np.array(occ.getCenterOfMass(2, tag)), occ.getMass(2, tag)


def _cad_signatures(path):
    """Schwerpunkt und Fläche aller CAD-Flächen (gleiche Nummerierung wie geometry.load_cad)."""
    with _Model("cfd_sig"):
        _import_cad(path)
        return {t: _face_sig(t) for _, t in gmsh.model.getEntities(2)}


def _match(sig, cad_sigs, tol):
    c, a = sig
    best, bd = None, tol
    for t, (c2, a2) in cad_sigs.items():
        d = np.linalg.norm(c - c2)
        if d < bd and abs(a - a2) <= 1e-3 * max(a, a2) + 1e-9:
            best, bd = t, d
    return best


def _finish(brep, kind, classify, cad_sigs, diag, bcs_faces) -> FlowDomain:
    """BREP neu einlesen, Flächen einteilen (classify(tag, center, area) -> Gruppe oder None = Bauteilwand)."""
    with _Model("cfd_read"):
        gmsh.model.occ.importShapes(brep)
        gmsh.model.occ.synchronize()
        vols = [t for _, t in gmsh.model.getEntities(3)]
        groups: dict[str, list[int]] = {}
        areas: dict[str, float] = {}
        origin = {}
        tol = 1e-4 * diag + 1e-6
        for _, t in gmsh.model.getEntities(2):
            c, a = _face_sig(t)
            g = classify(t, c, a)
            if g is None:
                o = _match((c, a), cad_sigs, tol)
                g = "wall"
                if o is not None:
                    origin[t] = o
                    g = bcs_faces.get(o, "wall")
            groups.setdefault(g, []).append(t)
            areas[g] = areas.get(g, 0.0) + a
        bb = gmsh.model.getBoundingBox(-1, -1)
        vol = sum(gmsh.model.occ.getMass(3, v) for v in vols)
    return FlowDomain(kind, brep, groups, origin, tuple(bb), volume=vol, areas=areas)


def _bc_face_groups(study: Study) -> dict[int, str]:
    """CAD-Fläche -> Marker für Wand-Randbedingungen (reibungsfrei, Symmetrie)."""
    out = {}
    for i, b in enumerate(study.bcs):
        if b.enabled and b.kind in WALL_KINDS:
            for f in b.faces:
                out[f] = f"{b.kind}_{i}"
    return out


# ------------------------------------------------------------------ AERO
def build_aero(cad_path: str, study: Study, out_dir: str) -> FlowDomain:
    fs = study.flow
    ax, sg = AXES[fs.direction[1]], (1 if fs.direction[0] == "+" else -1)
    cad_sigs = _cad_signatures(cad_path)
    brep = os.path.join(out_dir, "domain.brep")
    with _Model("cfd_aero"):
        vols = _import_cad(cad_path)
        bb = np.array(gmsh.model.getBoundingBox(-1, -1))
        lo, hi = bb[:3], bb[3:]
        L = float((hi - lo).max())
        blo, bhi = lo - fs.side * L, hi + fs.side * L
        if sg > 0:
            blo[ax], bhi[ax] = lo[ax] - fs.upstream * L, hi[ax] + fs.downstream * L
        else:
            blo[ax], bhi[ax] = lo[ax] - fs.downstream * L, hi[ax] + fs.upstream * L
        ground = fs.ground != "none" and ax != 2
        if ground:
            blo[2] = lo[2]                                     # Boden an der Bauteil-Unterseite
        area = _frontal_area(vols, ax)                         # Stirnfläche quer zur Strömung
        box = gmsh.model.occ.addBox(*blo, *(bhi - blo))
        fluid, _ = gmsh.model.occ.cut([(3, box)], [(3, v) for v in vols])
        gmsh.model.occ.synchronize()
        if not fluid:
            raise RuntimeError("Windkanal: Ausschneiden des Bauteils ist fehlgeschlagen.")
        gmsh.write(brep)
    diag = float(np.linalg.norm(bhi - blo))
    tol = 1e-6 * diag

    def classify(t, c, a):
        for k in range(3):
            if abs(c[k] - blo[k]) < tol or abs(c[k] - bhi[k]) < tol:
                if k == ax:
                    up = (abs(c[k] - blo[k]) < tol) == (sg > 0)
                    return "inlet" if up else "outlet"
                if k == 2 and ground and abs(c[k] - blo[k]) < tol:
                    return "ground"
                return "far"
        return None

    dom = _finish(brep, AERO, classify, cad_sigs, diag, _bc_face_groups(study))
    dom.body_bbox, dom.ref_length, dom.ref_area = tuple(bb), L, area
    dom.flow_axis, dom.flow_sign = ax, sg
    if ground and dom.groups.get("ground") is None:
        dom.warnings.append("Boden wurde nicht erkannt.")
    return dom


def _frontal_area(vols, ax) -> float:
    """Projizierte Fläche der Bauteiloberfläche quer zur Achse ax (Rasterung der Silhouette)."""
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 16)
    bb = np.array(gmsh.model.getBoundingBox(-1, -1))
    L = float((bb[3:] - bb[:3]).max())
    gmsh.option.setNumber("Mesh.MeshSizeMax", L / 40)
    faces = set()
    for v in vols:
        faces |= {t for _, t in gmsh.model.getBoundary([(3, v)], oriented=False)}
    gmsh.model.mesh.generate(2)
    tags, xyz, _ = gmsh.model.mesh.getNodes()
    xyz = xyz.reshape(-1, 3)
    lut = np.full(int(tags.max()) + 1, -1)
    lut[tags.astype(np.int64)] = np.arange(len(tags))
    k1, k2 = [k for k in range(3) if k != ax]
    n = 400
    lo1, lo2 = bb[k1], bb[k2]
    s = max(bb[3 + k1] - lo1, bb[3 + k2] - lo2) / n
    grid = np.zeros((n + 2, n + 2), dtype=bool)
    for f in faces:
        types, _, en = gmsh.model.mesh.getElements(2, f)
        for ty, e in zip(types, en):
            if ty != 2:
                continue
            tri = lut[np.asarray(e, dtype=np.int64)].reshape(-1, 3)
            P = xyz[tri][:, :, [k1, k2]]
            _raster(grid, (P[..., 0] - lo1) / s, (P[..., 1] - lo2) / s)
    gmsh.model.mesh.clear()
    return float(grid.sum() * s * s)


def _raster(grid, u, v):
    """Füllt Dreiecke (Rasterzellen-Mittelpunkte) in grid."""
    for (a, b, c), (d, e, f) in zip(u, v):
        x0, x1 = int(max(min(a, b, c), 0)), int(min(max(a, b, c), grid.shape[0] - 2)) + 1
        y0, y1 = int(max(min(d, e, f), 0)), int(min(max(d, e, f), grid.shape[1] - 2)) + 1
        if x1 <= x0 or y1 <= y0:
            continue
        X, Y = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5, indexing="ij")
        den = (e - f) * (a - c) + (c - b) * (d - f)
        if abs(den) < 1e-12:
            continue
        l1 = ((e - f) * (X - c) + (c - b) * (Y - f)) / den
        l2 = ((f - d) * (X - c) + (a - c) * (Y - f)) / den
        inside = (l1 >= -1e-9) & (l2 >= -1e-9) & (l1 + l2 <= 1 + 1e-9)
        grid[x0:x1, y0:y1] |= inside


# ------------------------------------------------------------------ FLUID
def build_fluid(cad_path: str, study: Study, out_dir: str) -> FlowDomain:
    fs = study.flow
    cad_sigs = _cad_signatures(cad_path)
    brep = os.path.join(out_dir, "domain.brep")
    openings = [(f"{b.kind}_{i}", f) for i, b in enumerate(study.bcs)
                if b.enabled and b.kind in ("inlet", "outlet") for f in b.faces]
    if not any(k.startswith("inlet") for k, _ in openings):
        raise ValueError("Kein Einlass festgelegt.")
    free = fs.free_outlet and fs.domain == "cavity"
    warnings = []
    if free:
        if any(k.startswith("outlet") for k, _ in openings):
            warnings.append("Austritt ins Freie: Die gewählten Auslassflächen werden nicht verwendet – Auslass ist der "
                            "Umgebungsraum.")
            openings = [(k, f) for k, f in openings if k.startswith("inlet")]
    elif not any(k.startswith("outlet") for k, _ in openings):
        raise ValueError("Kein Auslass festgelegt. Spritzt das Bauteil ins Freie (Düse, Sprinkler), "
                         "„Austritt ins Freie“ einschalten.")
    with _Model("cfd_fluid"):
        n_cad = len(_cad_volumes(cad_path))
        vols = _import_cad(cad_path)
        bb = np.array(gmsh.model.getBoundingBox(-1, -1))
        diag = float(np.linalg.norm(bb[3:] - bb[:3]))
        if free:
            lids, planes = _build_free(openings, vols, bb, diag, warnings)
            gmsh.write(brep)
        elif fs.domain == "solid":
            lids = {}
            for name, f in openings:
                lids.setdefault(name, []).append(_face_sig(f))
            planes = _extend_outlets(lids, diag)
            gmsh.write(brep)
        else:
            lids, lid_tags = {}, []
            for name, f in openings:
                lt = _lid_from_face(f)
                if lt is None:
                    raise ValueError(f"Fläche {f} hat keine innere Kontur (Öffnung). Bitte die ebene Stirnfläche "
                                     "rund um die Öffnung anklicken, z. B. die Ringfläche am Rohrende.")
                lid_tags.append(lt)
                lids.setdefault(name, []).append(_face_sig(lt))
            pad = 0.1 * diag
            box = gmsh.model.occ.addBox(*(bb[:3] - pad), *(bb[3:] - bb[:3] + 2 * pad))
            air, _ = gmsh.model.occ.cut([(3, box)], [(3, v) for v in vols])
            parts, _ = gmsh.model.occ.fragment(air, [(2, t) for t in lid_tags])
            gmsh.model.occ.synchronize()
            outer = bb[:3] - pad, bb[3:] + pad
            inner = []
            for d, t in parts:
                if d != 3:
                    continue
                pb = np.array(gmsh.model.getBoundingBox(3, t))
                touches = np.any(np.abs(pb[:3] - outer[0]) < 1e-6 * diag) or \
                    np.any(np.abs(pb[3:] - outer[1]) < 1e-6 * diag)
                if not touches:
                    inner.append(t)
            if not inner:
                raise ValueError("Kein geschlossener Innenraum gefunden. Sind alle Öffnungen als Einlass oder "
                                 "Auslass festgelegt?")
            rest = [(d, t) for d, t in gmsh.model.getEntities(3) if t not in inner]
            gmsh.model.occ.remove(rest, recursive=True)
            gmsh.model.occ.synchronize()
            for d, t in gmsh.model.getEntities(2):           # lose Deckelreste außerhalb
                if not gmsh.model.getAdjacencies(2, t)[0].size:
                    gmsh.model.occ.remove([(2, t)], recursive=True)
            gmsh.model.occ.synchronize()
            planes = _extend_outlets(lids, diag)
            gmsh.write(brep)
    tol = 1e-4 * diag + 1e-6

    def classify(t, c, a):
        for name, sigs in lids.items():
            for c2, a2 in sigs:
                if np.linalg.norm(c - c2) < tol and abs(a - a2) <= 1e-3 * max(a, a2):
                    return name
        return None

    if free:
        box_lo, box_hi = bb[:3] - FREE_PAD * diag, bb[3:] + FREE_PAD * diag

        def classify(t, c, a, _cl=classify):                 # Außenflächen des Umgebungsquaders: Auslass
            g = _cl(t, c, a)
            if g is None:
                fb = np.array(gmsh.model.getBoundingBox(2, t))
                on = (np.abs(fb[:3] - box_lo) < tol) & (np.abs(fb[3:] - box_lo) < tol) | \
                     (np.abs(fb[:3] - box_hi) < tol) & (np.abs(fb[3:] - box_hi) < tol)
                if on.any():
                    return "outlet_free"
            return g

    dom = _finish(brep, FLUID, classify, cad_sigs, diag, _bc_face_groups(study))
    dom.body_bbox, dom.ref_length = tuple(bb), float((bb[3:] - bb[:3]).max())
    dom.warnings = warnings
    dom.outlet_planes = planes
    dom.n_bodies, dom.free_outlet = n_cad, free
    if n_cad > 1:
        dom.warnings.append(f"Baugruppe aus {n_cad} Körpern: Sie werden zu einem Festkörper vereinigt, Berührflächen "
                            "gelten als dicht.")
    for name in lids:
        if name not in dom.groups:
            dom.warnings.append(f"Öffnung {name} wurde im Gebiet nicht gefunden.")
    if free and "outlet_free" not in dom.groups:
        dom.warnings.append("Umgebungsraum ohne Außenflächen gefunden – Gebiet prüfen.")
    try:
        from .mesh import face_gaps
        walls = [t for g, ts in dom.groups.items() if not g.startswith(("inlet", "outlet")) for t in ts]
        ins = [t for g, ts in dom.groups.items() if g.startswith("inlet") for t in ts]
        outs = [t for g, ts in dom.groups.items() if g.startswith("outlet") for t in ts]
        dom.face_gaps, partner, flow = face_gaps(brep, walls, dom.ref_length, ins, outs)
        dom.face_flow = flow
        dom.quiet_faces = sorted(f for f, v in flow.items() if v < QUIET_FLOW)
        if dom.face_gaps:
            dom.min_gap = float(min(dom.face_gaps.values()))
        if n_cad > 1:                                    # Spalt zwischen zwei Teilen (Passung) kennzeichnen
            body = _cad_face_bodies(cad_path)
            for f, o in partner.items():
                b1, b2 = body.get(dom.face_origin.get(f)), body.get(dom.face_origin.get(o))
                if b1 is not None and b2 is not None and b1 != b2:
                    dom.gap_between[f] = [int(b1), int(b2)]
    except Exception as e:                               # nur Netzsteuerung – Gebiet bleibt gültig
        dom.warnings.append(f"Spaltweiten nicht bestimmbar ({e}) – Netz überall gleich fein.")
    return dom


QUIET_FLOW = 0.1          # Fläche „kaum durchströmt“: Potentialströmung dort < 10 % der Einlassgeschwindigkeit
PLUG_RADIUS = 3.0         # Zuleitungs-Stopfen: Radius in Einlassradien
FREE_PAD = 0.25           # Umgebungsquader: Abstand um das Bauteil in Bauteil-Diagonalen


def _cad_face_bodies(path) -> dict[int, int]:
    """CAD-Fläche -> Körper (Nummerierung wie _import_cad / geometry.load_cad)."""
    with _Model("cfd_bodies"):
        _import_cad(path)
        out = {}
        for _, v in gmsh.model.getEntities(3):
            for f in gmsh.model.getAdjacencies(3, v)[1]:
                out.setdefault(int(f), int(v))
        return out


def _cad_volumes(path):
    with _Model("cfd_count"):
        gmsh.model.occ.importShapes(path, highestDimOnly=True)
        gmsh.model.occ.synchronize()
        return gmsh.model.getEntities(3)


def _build_free(openings, vols, bb, diag, warnings):
    """Austritt ins Freie: Einlass-Deckel, Stopfen stromauf, Umgebungsquader minus Bauteil. Rückgabe (lids, planes)."""
    occ, mdl = gmsh.model.occ, gmsh.model
    lids, plugs, inside_pts = {}, [], []
    for name, f in openings:
        lt = _lid_from_face(f)
        if lt is None:
            raise ValueError(f"Fläche {f} hat keine innere Kontur (Öffnung). Bitte die ebene Stirnfläche rund um den "
                             "Einlass anklicken, z. B. die Ringfläche am Anschluss.")
        c, a = _face_sig(lt)
        n = _outward_normal(f, c)
        lids.setdefault(name, []).append((c, a))
        r = (a / np.pi) ** 0.5
        inside_pts.append(c - n * min(0.2 * r, 0.01 * diag))
        # Stopfen = Zuleitung samt Anschluss (Schlauch, Verschraubung): Zylinder mit 3-fachem Einlassradius stromauf
        # der Deckelebene. Gewinde und Freiräume hinter dem Einlass gehören nicht zum Fluid.
        occ.remove([(2, lt)], recursive=True)
        plugs.append((3, occ.addCylinder(*c, *(n * 3 * diag), PLUG_RADIUS * r)))
    pad = FREE_PAD * diag
    box = occ.addBox(*(bb[:3] - pad), *(bb[3:] - bb[:3] + 2 * pad))
    occ.cut([(3, box)], [(3, v) for v in vols] + plugs)
    occ.synchronize()
    keep = set()
    for p in inside_pts:
        for _, t in mdl.getEntities(3):
            if mdl.isInside(3, t, list(p)):
                keep.add(t)
    if not keep:
        raise ValueError("Hinter dem Einlass liegt kein Fluidraum – ist die richtige Stirnfläche gewählt?")
    rest = [(3, t) for _, t in mdl.getEntities(3) if t not in keep]
    if rest:
        pv = sum(occ.getMass(*e) for e in rest)
        warnings.append(f"{len(rest)} abgeschlossene Tasche(n) zwischen den Teilen ({pv:.3g} mm³) verworfen.")
        occ.remove(rest, recursive=True)
        occ.synchronize()
    return lids, {}


def _outward_normal(face, c_lid):
    """Normale der Stirnfläche, die vom Werkstoff weg zeigt (bei einem Rohrende: nach außen, stromauf)."""
    mdl = gmsh.model
    uv = mdl.getParametrization(2, face, list(c_lid))
    n = np.array(mdl.getNormal(face, uv))[:3]
    n /= np.linalg.norm(n)
    vols = mdl.getAdjacencies(2, face)[0]
    # Punkt auf der Stirnfläche selbst: von der inneren Kontur ein Stück nach außen
    bnd = [abs(t) for _, t in mdl.getBoundary([(2, face)], oriented=False)]
    best = None
    for cv in bnd:
        lo, hi = mdl.getParametrizationBounds(1, cv)
        q = np.array(mdl.getValue(1, cv, [(lo[0] + hi[0]) / 2]))
        dq = np.linalg.norm(q - c_lid)
        if best is None or dq < best[0]:
            best = (dq, q)
    if best is not None and len(vols):
        q = best[1] + 0.05 * (best[1] - c_lid)
        q = np.array(mdl.getClosestPoint(2, face, list(q))[0])
        eps = 1e-3 * max(best[0], 1e-3)
        if any(mdl.isInside(3, v, list(q + eps * n)) for v in vols):
            n = -n
    return n


OUTLET_EXT = 5.0          # Auslass-Verlängerung in hydraulischen Durchmessern


def _extend_outlets(lids: dict, diag: float) -> dict:
    """Verlängert jeden Auslass um OUTLET_EXT · D_h als gerades Rohrstück (haftende Wand).

    Grund (Phase 4): Liegt der Auslass dicht hinter einem Bogen oder einer Querschnittsänderung, strömt am
    Druckauslass Fluid zurück; SU2 wird dort instabil (Rohrbogen 10 l/min: Spitzen 25–40 m/s, Feld unbrauchbar,
    laminar wie turbulent). Die Verlängerung lässt Wirbel vor dem Rand abklingen. Aktualisiert die Signaturen in
    `lids` auf das neue Ende; Rückgabe: Marker -> [(Mitte, Normale außen, Radius, Länge)] der Bauteil-Öffnung."""
    occ, mdl = gmsh.model.occ, gmsh.model
    vols = [(3, t) for _, t in mdl.getEntities(3)]
    planes, ext = {}, []
    for name, sigs in lids.items():
        if not name.startswith("outlet"):
            continue
        new = []
        for c0, a0 in sigs:
            face = None
            for _, t in mdl.getEntities(2):
                c, a = _face_sig(t)
                if np.linalg.norm(c - c0) < 1e-4 * diag + 1e-6 and abs(a - a0) <= 1e-3 * max(a, a0):
                    face = t
                    break
            if face is None:
                new.append((c0, a0))
                continue
            uv = mdl.getParametrization(2, face, list(c0))
            n = np.array(mdl.getNormal(face, uv))[:3]
            n /= np.linalg.norm(n)
            perim = sum(occ.getMass(1, abs(c)) for _, c in mdl.getBoundary([(2, face)], oriented=False))
            dh = 4 * a0 / perim if perim > 0 else 2 * np.sqrt(a0 / np.pi)
            bf = np.array(mdl.getBoundingBox(2, face))
            R = 0.5 * float(np.linalg.norm(bf[3:] - bf[:3]))
            eps = 1e-3 * R
            if any(mdl.isInside(3, v, list(c0 + eps * n)) for _, v in vols):
                n = -n                                     # Normale zeigte ins Fluid
            L = min(OUTLET_EXT * dh, 2 * diag)
            out = occ.extrude([(2, face)], *(n * L))
            ext += [e for e in out if e[0] == 3]
            planes.setdefault(name, []).append((c0.tolist(), n.tolist(), R, L))
            new.append((c0 + n * L, a0))
        lids[name] = new
    if ext:
        occ.fuse(vols, ext)
        occ.synchronize()
    return planes


def _lid_from_face(face: int) -> int | None:
    """Deckel = ebene Fläche aus der größten inneren Kontur einer ebenen Stirnfläche."""
    occ = gmsh.model.occ
    try:
        loops, curves = occ.getCurveLoops(face)
    except Exception:
        return None
    if len(loops) < 2:
        return None
    best, best_a = None, 0.0
    for cl in curves:
        try:
            w = occ.addCurveLoop([abs(int(c)) for c in cl])
            s = occ.addPlaneSurface([w])
        except Exception:
            continue
        a = occ.getMass(2, s)
        if _encloses(s, face) or a <= best_a:        # äußere Kontur oder kleiner als bisher beste
            occ.remove([(2, s)], recursive=True)
            continue
        if best is not None:
            occ.remove([(2, best)], recursive=True)
        best, best_a = s, a
    occ.synchronize()
    return best


def _encloses(s, face) -> bool:
    """True, wenn die Konturfläche s die Stirnfläche umschließt (äußere Kontur)."""
    bs = np.array(gmsh.model.occ.getBoundingBox(2, s))
    bf = np.array(gmsh.model.occ.getBoundingBox(2, face))
    tol = 1e-6 * (np.linalg.norm(bf[3:] - bf[:3]) + 1)
    return bool(np.all(bs[:3] <= bf[:3] + tol) and np.all(bs[3:] >= bf[3:] - tol))


# ------------------------------------------------------------------ gemeinsam
def build(cad_path: str, study: Study, out_dir: str) -> FlowDomain:
    os.makedirs(out_dir, exist_ok=True)
    dom = (build_aero if study.kind == AERO else build_fluid)(cad_path, study, out_dir)
    dom.save(os.path.join(out_dir, "domain.json"))
    return dom


def preview(dom: FlowDomain, size: float | None = None):
    """Grobe Triangulierung der Gebietsränder für die Anzeige: (Punkte, {Gruppe: (n,3) Dreiecke})."""
    with _Model("cfd_prev"):
        gmsh.model.occ.importShapes(dom.brep)
        gmsh.model.occ.synchronize()
        bb = np.array(gmsh.model.getBoundingBox(-1, -1))
        size = size or float(np.linalg.norm(bb[3:] - bb[:3])) / 60
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 12)
        gmsh.option.setNumber("Mesh.ElementOrder", 1)
        gmsh.model.mesh.generate(2)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        lut = np.full(int(tags.max()) + 1, -1, dtype=np.int64)
        lut[tags.astype(np.int64)] = np.arange(len(tags))
        g_of = {t: g for g, ts in dom.groups.items() for t in ts}
        out: dict[str, list] = {}
        for _, t in gmsh.model.getEntities(2):
            types, _, en = gmsh.model.mesh.getElements(2, t)
            for ty, e in zip(types, en):
                if ty == 2:
                    out.setdefault(g_of.get(t, "wall"), []).append(lut[np.asarray(e, dtype=np.int64)].reshape(-1, 3))
        return xyz.reshape(-1, 3), {g: np.vstack(v) for g, v in out.items()}
