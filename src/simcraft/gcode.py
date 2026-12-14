"""3D-Druck-G-Code einlesen: Extrusionsbahnen mit Bahntyp und Volumen.

Unterstützt die Kommentare der gängigen Slicer:
  PrusaSlicer / SuperSlicer / OrcaSlicer:  ;TYPE:External perimeter, ;TYPE:Internal infill, ;TYPE:Outer wall …
  Bambu Studio:                             ; FEATURE: Outer wall, ; FEATURE: Sparse infill …
  Cura:                                     ;TYPE:WALL-OUTER, ;TYPE:FILL, ;TYPE:SKIN …
Bewegungen G0/G1 (auch G2/G3-Bögen), absolute/relative Extrusion (M82/M83, G92), G90/G91.

Bahntypen: SOLID (Wände, massive Lagen, Brücken, Spaltfüllung), SPARSE (Füllung), OUTER (Außenwand, zählt
massiv und dient zum Ausrichten). Schürze, Rand, Stützen, Reinigungsturm usw. werden nicht berücksichtigt.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

import numpy as np

SOLID, SPARSE, OUTER, SKIP = 0, 1, 2, -1

_SKIP_WORDS = ("skirt", "brim", "support", "wipe", "prime", "tower", "custom", "ironing", "purge", "raft",
               "flush", "wall-tower")
_OUTER_WORDS = ("external perimeter", "outer wall", "wall-outer", "outer perimeter")
_SPARSE_NAMES = ("internal infill", "sparse infill", "fill", "infill", "sparse")

# Füllmuster der Slicer -> SimCraft-Muster (materials.INFILL_PATTERNS)
_PATTERN_MAP = {
    "gyroid": "Gyroid", "tpmsd": "Gyroid", "tpmsfk": "Gyroid",
    "grid": "Gitter", "rectilinear": "Gitter", "alignedrectilinear": "Gitter", "line": "Gitter", "lines": "Gitter",
    "zigzag": "Gitter", "zig_zag": "Gitter", "monotonic": "Gitter", "monotonicline": "Gitter", "crosshatch": "Gitter",
    "concentric": "Gitter", "honeycomb": "Gitter", "hilbertcurve": "Gitter", "archimedeanchords": "Gitter",
    "octagramspiral": "Gitter",
    "triangles": "Dreiecke", "stars": "Dreiecke", "trihexagon": "Dreiecke", "tri_hexagon": "Dreiecke",
    "cubic": "Kubisch", "adaptivecubic": "Kubisch", "supportcubic": "Kubisch", "quartercubic": "Kubisch",
    "quarter_cubic": "Kubisch", "3dhoneycomb": "Kubisch", "octet": "Kubisch", "cubicsubdiv": "Kubisch",
    "cross": "Kubisch", "cross_3d": "Kubisch", "lightning": "Kubisch",
}


def classify(name: str) -> int:
    n = name.strip().lower()
    if any(w in n for w in _SKIP_WORDS):
        return SKIP
    if any(w in n for w in _OUTER_WORDS):
        return OUTER
    if n in _SPARSE_NAMES or "internal infill" in n or "sparse infill" in n:
        return SPARSE
    return SOLID


@dataclass
class Toolpath:
    path: str
    a: np.ndarray            # (n, 3) Bahnanfang, mm
    b: np.ndarray            # (n, 3) Bahnende
    vol: np.ndarray          # (n,) abgelegtes Volumen, mm³
    kind: np.ndarray         # (n,) SOLID / SPARSE / OUTER
    tops: np.ndarray         # Oberkanten der Schichten (aufsteigend), mm
    meta: dict = field(default_factory=dict)

    @property
    def bottoms(self):
        return np.r_[0.0, self.tops[:-1]]

    @property
    def name(self):
        return os.path.basename(self.path)

    def describe(self) -> str:
        m = self.meta
        parts = [m.get("slicer", "Slicer unbekannt")]
        if m.get("layer_height"):
            parts.append(f"Schicht {m['layer_height']:g} mm")
        if m.get("density") is not None:
            parts.append(f"Füllung {m['density']:g} %")
        if m.get("pattern_raw"):
            parts.append(m["pattern_raw"])
        parts.append(f"{len(self.tops)} Schichten")
        return ", ".join(parts)


def _header_value(text: str, keys) -> str | None:
    for k in keys:
        mm = re.search(r"(?:^|[;\s\\n])" + re.escape(k) + r"\s*[=:]\s*([^\r\n\\;]+)", text, re.IGNORECASE)
        if mm:
            return mm.group(1).strip()
    return None


def _num(s):
    if s is None:
        return None
    mm = re.match(r"\s*([-+]?\d*\.?\d+)", s)
    return float(mm.group(1)) if mm else None


_CACHE: dict = {}


def load(path: str) -> Toolpath:
    """G-Code einlesen (zwischengespeichert je Datei und Änderungszeit)."""
    key = (os.path.abspath(path), os.path.getmtime(path))
    if key not in _CACHE:
        _CACHE.clear()
        _CACHE[key] = parse(path)
    return _CACHE[key]


def _open_text(path: str):
    """G-Code als Textstrom; Bambu Studio / OrcaSlicer speichern als .gcode.3mf (ZIP mit Metadata/plate_N.gcode)."""
    import io
    import zipfile
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        names = sorted(n for n in z.namelist() if n.lower().endswith(".gcode"))
        if not names:
            raise ValueError("Die 3MF-Datei enthält keinen G-Code (nur ein Projekt?). Bitte in Bambu Studio / "
                             "OrcaSlicer „Druckplatte exportieren“ bzw. die .gcode.3mf nach dem Slicen verwenden.")
        return io.TextIOWrapper(z.open(names[0]), encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8", errors="replace")


def parse(path: str) -> Toolpath:
    x = y = z = e = 0.0
    rel_e = False
    rel_xyz = False
    kind = SKIP
    typed = False
    A, B, V, K = [], [], [], []           # Bahnen: Anfang (x,y), Ende (x,y), z, dE, Typ
    header = []
    with _open_text(path) as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            if line[0] == ";":
                c = line[1:].strip()
                cl = c[:8].lower()
                if cl.startswith("type:"):
                    kind = classify(c[5:])
                    typed = True
                elif cl.startswith("feature:"):
                    kind = classify(c[8:])
                    typed = True
                elif cl.startswith("feature "):
                    kind = classify(c[8:])
                    typed = True
                elif "=" in c or ":" in c or "generated" in c[:30].lower() or "slicer" in c[:30].lower() \
                        or "studio" in c[:30].lower():
                    if len(header) < 20000:
                        header.append(c)
                continue
            if ";" in line:
                line = line.split(";", 1)[0].strip()
                if not line:
                    continue
            tok = line.split()
            cmd = tok[0].upper()
            if cmd in ("G1", "G0", "G01", "G00", "G2", "G3", "G02", "G03"):
                nx, ny, nz, ne = x, y, z, None
                ii = jj = 0.0
                for t in tok[1:]:
                    c0 = t[0].upper()
                    try:
                        v = float(t[1:])
                    except ValueError:
                        continue
                    if c0 == "X":
                        nx = x + v if rel_xyz else v
                    elif c0 == "Y":
                        ny = y + v if rel_xyz else v
                    elif c0 == "Z":
                        nz = z + v if rel_xyz else v
                    elif c0 == "E":
                        ne = v
                    elif c0 == "I":
                        ii = v
                    elif c0 == "J":
                        jj = v
                de = 0.0
                if ne is not None:
                    de = ne if rel_e else ne - e
                    e = e + ne if rel_e else ne
                if de > 0 and kind != SKIP and (nx != x or ny != y):
                    if cmd in ("G2", "G3", "G02", "G03"):
                        cx, cy = x + ii, y + jj
                        r = math.hypot(x - cx, y - cy)
                        a0 = math.atan2(y - cy, x - cx)
                        a1 = math.atan2(ny - cy, nx - cx)
                        cw = cmd in ("G2", "G02")
                        da = a1 - a0
                        if cw and da >= 0:
                            da -= 2 * math.pi
                        elif not cw and da <= 0:
                            da += 2 * math.pi
                        n = max(1, int(abs(da) * r / 0.5) + 1)
                        px, py = x, y
                        for k in range(1, n + 1):
                            ang = a0 + da * k / n
                            qx, qy = (cx + r * math.cos(ang), cy + r * math.sin(ang)) if k < n else (nx, ny)
                            A.append((px, py)); B.append((qx, qy)); V.append((nz, de / n)); K.append(kind)
                            px, py = qx, qy
                    else:
                        A.append((x, y)); B.append((nx, ny)); V.append((nz, de)); K.append(kind)
                x, y, z = nx, ny, nz
            elif cmd == "G92":
                for t in tok[1:]:
                    if t[0].upper() == "E":
                        try:
                            e = float(t[1:])
                        except ValueError:
                            e = 0.0
            elif cmd == "M82":
                rel_e = False
            elif cmd == "M83":
                rel_e = True
            elif cmd == "G90":
                rel_xyz = False
            elif cmd == "G91":
                rel_xyz = True
    if not typed:
        raise ValueError("Der G-Code enthält keine Bahntypen (;TYPE: bzw. ; FEATURE:). Bitte im Slicer die "
                         "ausführlichen G-Code-Kommentare einschalten.")
    if not A:
        raise ValueError("Im G-Code wurden keine Extrusionsbahnen des Bauteils gefunden.")
    text = "\n".join(header)
    d_fil = _num(_header_value(text, ("filament_diameter", "material_diameter"))) or 1.75
    meta = {"filament_diameter": d_fil}
    if "Cura" in text or "FLAVOR" in text:
        meta["slicer"] = "Cura"
    for name in ("OrcaSlicer", "BambuStudio", "Bambu Studio", "PrusaSlicer", "SuperSlicer", "Cura"):
        if name.lower() in text.lower():
            meta["slicer"] = name
            break
    lh = _num(_header_value(text, ("layer_height", "Layer height")))
    if lh:
        meta["layer_height"] = lh
    dens = _num(_header_value(text, ("sparse_infill_density", "fill_density", "infill_sparse_density")))
    if dens is not None:
        meta["density"] = dens
    pat = _header_value(text, ("sparse_infill_pattern", "fill_pattern", "infill_pattern"))
    if pat:
        p = pat.strip().lower().replace(" ", "").replace("-", "")
        meta["pattern_raw"] = pat.strip()
        meta["pattern"] = _PATTERN_MAP.get(p)
    A = np.array(A, dtype=float)
    B = np.array(B, dtype=float)
    V = np.array(V, dtype=float)
    zz = np.round(V[:, 0], 4)
    area = math.pi * (d_fil / 2) ** 2
    a3 = np.column_stack([A, zz])
    b3 = np.column_stack([B, zz])
    K = np.array(K, dtype=np.int8)
    if not meta.get("pattern"):
        sp = K == SPARSE
        guess = guess_pattern(np.column_stack([A[sp], zz[sp]]), np.column_stack([B[sp], zz[sp]]))
        if guess:
            meta["pattern"] = guess
            meta["pattern_raw"] = f"{guess} (aus den Bahnen erkannt)"
    return Toolpath(path, a3, b3, V[:, 1] * area, K, np.unique(zz), meta)


def guess_pattern(a, b) -> str | None:
    """Füllmuster aus den Füllbahnen erkennen (wenn der Slicer es nicht in den Kopf schreibt, z. B. Cura-Standard).

    Richtungen (Länge gewichtet, modulo 180°, 5°-Klassen, je ±5° zusammengefasst): zwei Hauptrichtungen -> Gitter
    (Linien/Raster), drei -> Dreiecke, wenn die Bahnen in jeder Schicht gleich liegen, sonst Kubisch (die Linien
    wandern mit der Höhe); ohne ausgeprägte Richtungen -> Gyroid.
    """
    if len(a) < 20:
        return None
    d = b[:, :2] - a[:, :2]
    L = np.hypot(d[:, 0], d[:, 1])
    ang = np.degrees(np.arctan2(d[:, 1], d[:, 0])) % 180
    h, _ = np.histogram(ang, bins=36, range=(0, 180), weights=L)
    h = h / max(h.sum(), 1e-12)
    win = h + np.roll(h, 1) + np.roll(h, -1)
    peaks = []
    w = win.copy()
    for _ in range(3):
        i = int(np.argmax(w))
        peaks.append(w[i])
        for k in range(-2, 3):
            w[(i + k) % 36] = 0
    if sum(peaks[:2]) > 0.85:
        return "Gitter"
    if sum(peaks[:3]) > 0.85:
        return "Kubisch" if _shifts_with_height(a, b) else "Dreiecke"
    return "Gyroid"


def _shifts_with_height(a, b) -> bool:
    """True, wenn die Füllbahnen zweier ~2 mm auseinanderliegender Schichten (gerader Abstand) nicht übereinander
    liegen (räumliche Muster wie Kubisch), False bei prismatischen Mustern."""
    from scipy.spatial import cKDTree
    z = np.unique(a[:, 2]) if a.shape[1] > 2 else None
    if z is None or len(z) < 6:
        return False
    dz = np.median(np.diff(z))
    i = len(z) // 2
    j = min(len(z) - 1, i + 2 * max(1, int(round(1.0 / max(dz, 1e-3)))))

    def pts(zz):
        m = a[:, 2] == zz
        t = np.linspace(0, 1, 6)[:, None, None]
        return (a[m, None, :2] + t.transpose(1, 0, 2) * (b[m, None, :2] - a[m, None, :2])).reshape(-1, 2)

    p, q = pts(z[i]), pts(z[j])
    if len(p) < 10 or len(q) < 10:
        return False
    d, _ = cKDTree(p).query(q)
    return float(np.median(d)) > 0.3
