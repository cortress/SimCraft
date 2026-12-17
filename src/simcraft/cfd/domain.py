"""Flow domain (phase 2): create the fluid volume from the CAD part and classify its boundary faces.

AERO  – virtual wind tunnel: box around the part (distances in part lengths L), part cut out.
        Boundaries: inlet (in front of the part), outlet (behind it), far (sides/top, frictionless), ground (floor,
        optional), body (part faces = no-slip wall).
FLUID – internal flow: either the part itself is the fluid body ("solid"), or the cavity in the part
        ("cavity"). In cavity mode SimCraft closes every opening with a cap: the user clicks the
        planar end face (e.g. annular face at the pipe end), the cap is the largest inner contour of that face.
        "Discharge into open space" (nozzles, sprinklers): only the inlets get caps; upstream of them a plug
        (cap extruded outwards) fills the supply. The fluid is then the cavity plus an ambient box around the part,
        whose outer faces are the outlet (outlet_free, ambient pressure). The jet discharges freely – also from
        slots on curved faces that cannot be closed with a planar cap.

Gap widths (face_gaps): for every wall face of the domain the distance to the opposite wall (ray from the wall
into the fluid). The mesh is then refined face by face (narrow slots, small orifices) instead of equally fine
everywhere – but only where a coarse potential flow (inlet -> outlet) actually shows flow. Dead grooves (threads,
knurls, fit gaps between parts) stay coarse and without wall layers (quiet_faces).

The domain is stored as BREP (mm) and created in a separate gmsh model; the part model
("simcraft") stays active unchanged. After re-reading, faces are classified geometrically
(position on the channel planes, cap centroids, matching centroid + area with the CAD faces).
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
    brep: str                                           # path of the domain BREP (mm)
    groups: dict[str, list[int]]                        # marker -> face tags in the BREP
    face_origin: dict[int, int] = field(default_factory=dict)   # domain face -> CAD face (part walls)
    bbox: tuple = ()                                    # domain (mm)
    body_bbox: tuple = ()                               # part (mm)
    ref_length: float = 0.0                             # L [mm]
    ref_area: float = 0.0                               # frontal area across the flow [mm²] (AERO)
    volume: float = 0.0                                 # fluid volume [mm³]
    flow_axis: int = 0
    flow_sign: int = 1
    warnings: list[str] = field(default_factory=list)
    areas: dict[str, float] = field(default_factory=dict)       # marker -> area [mm²]
    # FLUID: outlet extension per marker: [(centre of the part opening [mm], outward normal, radius [mm],
    # length [mm])]. Evaluation is at the part opening, not at the end of the extension.
    outlet_planes: dict = field(default_factory=dict)
    face_gaps: dict[int, float] = field(default_factory=dict)    # domain face -> gap width [mm] (FLUID)
    min_gap: float = 0.0                                # narrowest gap [mm] (FLUID)
    gap_between: dict[int, list] = field(default_factory=dict)  # face -> [body, body] for a gap between parts
    n_bodies: int = 1                                   # bodies in the CAD model
    free_outlet: bool = False                           # discharge into open space (ambient box)
    face_flow: dict[int, float] = field(default_factory=dict)   # face -> |v|/v_inlet from potential flow
    quiet_faces: list[int] = field(default_factory=list)  # hardly flowed through: not refined, without wall layers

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


# ------------------------------------------------------------------ gmsh helpers
class _Model:
    """Separate gmsh model; restores the previous model afterwards."""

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
    """Centroid and area of all CAD faces (same numbering as geometry.load_cad)."""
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
    """Re-read the BREP, classify faces (classify(tag, center, area) -> group or None = part wall)."""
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
    """CAD face -> marker for wall boundary conditions (frictionless, symmetry)."""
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
            blo[2] = lo[2]                                     # floor at the underside of the part
        area = _frontal_area(vols, ax)                         # frontal area across the flow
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
    """Projected area of the part surface across axis ax (rasterising the silhouette)."""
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
    """Fills triangles (raster cell centres) into grid."""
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
            for d, t in gmsh.model.getEntities(2):           # loose cap remnants outside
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

        def classify(t, c, a, _cl=classify):                 # outer faces of the ambient box: outlet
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
        if n_cad > 1:                                    # mark a gap between two parts (fit)
            body = _cad_face_bodies(cad_path)
            for f, o in partner.items():
                b1, b2 = body.get(dom.face_origin.get(f)), body.get(dom.face_origin.get(o))
                if b1 is not None and b2 is not None and b1 != b2:
                    dom.gap_between[f] = [int(b1), int(b2)]
    except Exception as e:                               # mesh control only – the domain stays valid
        dom.warnings.append(f"Spaltweiten nicht bestimmbar ({e}) – Netz überall gleich fein.")
    return dom


QUIET_FLOW = 0.1          # face "hardly flowed through": potential flow there < 10 % of the inlet velocity
PLUG_RADIUS = 3.0         # Zuleitungs-Stopfen: Radius in Einlassradien
FREE_PAD = 0.25           # ambient box: margin around the part in part diagonals


def _cad_face_bodies(path) -> dict[int, int]:
    """CAD face -> body (numbering as _import_cad / geometry.load_cad)."""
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
    """Discharge into open space: inlet caps, plug upstream, ambient box minus part. Returns (lids, planes)."""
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
        # plug = supply including connection (hose, fitting): cylinder with 3 times the inlet radius upstream
        # of the cap plane. Threads and free spaces behind the inlet do not belong to the fluid.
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
    """Normal of the end face pointing away from the material (for a pipe end: outwards, upstream)."""
    mdl = gmsh.model
    uv = mdl.getParametrization(2, face, list(c_lid))
    n = np.array(mdl.getNormal(face, uv))[:3]
    n /= np.linalg.norm(n)
    vols = mdl.getAdjacencies(2, face)[0]
    # point on the end face itself: a little outwards from the inner contour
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


OUTLET_EXT = 5.0          # outlet extension in hydraulic diameters


def _extend_outlets(lids: dict, diag: float) -> dict:
    """Extends every outlet by OUTLET_EXT · D_h as a straight pipe piece (no-slip wall).

    Reason (phase 4): if the outlet lies close behind a bend or a change of cross-section, fluid flows back at the
    pressure outlet; SU2 becomes unstable there (pipe bend 10 l/min: peaks of 25–40 m/s, field unusable,
    laminar as well as turbulent). The extension lets vortices decay before the boundary. Updates the signatures in
    `lids` to the new end; returns: marker -> [(centre, outward normal, radius, length)] of the part opening."""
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
                n = -n                                     # the normal pointed into the fluid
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
    """Cap = planar face from the largest inner contour of a planar end face."""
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
        if _encloses(s, face) or a <= best_a:        # outer contour or smaller than the best so far
            occ.remove([(2, s)], recursive=True)
            continue
        if best is not None:
            occ.remove([(2, best)], recursive=True)
        best, best_a = s, a
    occ.synchronize()
    return best


def _encloses(s, face) -> bool:
    """True if the contour area s encloses the end face (outer contour)."""
    bs = np.array(gmsh.model.occ.getBoundingBox(2, s))
    bf = np.array(gmsh.model.occ.getBoundingBox(2, face))
    tol = 1e-6 * (np.linalg.norm(bf[3:] - bf[:3]) + 1)
    return bool(np.all(bs[:3] <= bf[:3] + tol) and np.all(bs[3:] >= bf[3:] - tol))


# ------------------------------------------------------------------ common
def build(cad_path: str, study: Study, out_dir: str) -> FlowDomain:
    os.makedirs(out_dir, exist_ok=True)
    dom = (build_aero if study.kind == AERO else build_fluid)(cad_path, study, out_dir)
    dom.save(os.path.join(out_dir, "domain.json"))
    return dom


def preview(dom: FlowDomain, size: float | None = None):
    """Coarse triangulation of the domain boundaries for the display: (points, {group: (n,3) triangles})."""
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
