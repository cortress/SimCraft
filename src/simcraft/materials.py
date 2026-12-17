"""Material library. Input/display in usual units, internally
mm-N-s-t: E [MPa], rho [t/mm^3], k [mW/(mm K)] == W/(m K), alpha [1/K].

3D printing (FDM): transversely isotropic. In the layer plane E and
yield_strength apply, in the print direction (across the layers) E_z, the layer
tensile strength strength_z and the layer shear strength shear_z. These values apply
to solid material (100 % infill). Walls, top and bottom layers are solid, the
core has the infill (PrintSettings, simcraft/printing.py).
"""
from __future__ import annotations

from dataclasses import dataclass, asdict, fields

import numpy as np


@dataclass
class Material:
    name: str
    E: float              # MPa (for 3D printing: in the layer plane)
    nu: float             # -
    rho: float            # kg/m^3 (display); internally *1e-12 -> t/mm^3
    yield_strength: float  # MPa (yield strength or tensile strength in the layer plane)
    k: float              # W/(m K)
    alpha: float          # 1/K
    cp: float = 0.0       # J/(kg K) (information only)
    printed: bool = False  # 3D-printed (layer evaluation)
    E_z: float = 0.0      # MPa across the layers (0 = same as E)
    strength_z: float = 0.0  # MPa layer tensile strength (adhesion between the layers)
    shear_z: float = 0.0     # MPa layer shear strength

    @property
    def rho_internal(self) -> float:
        return self.rho * 1e-12

    @property
    def Ez(self) -> float:
        return self.E_z if (self.printed and self.E_z > 0) else self.E

    def D(self, build_axis: int = 2) -> np.ndarray:
        """Elasticity matrix (Voigt xx yy zz xy yz zx) in the global system.
        build_axis: 0/1/2 = print direction X/Y/Z (transversely isotropic)."""
        E = np.full(3, float(self.E))
        if self.printed:
            E[build_axis] = self.Ez
        nu = self.nu
        S = np.zeros((6, 6))
        for i in range(3):
            S[i, i] = 1.0 / E[i]
            for j in range(3):
                if i != j:
                    S[i, j] = -nu / max(E[i], E[j])   # symmetric, nu referred to the stiffer direction
        for v, (a, b) in zip(range(3, 6), ((0, 1), (1, 2), (2, 0))):
            Eab = min(E[a], E[b])                      # shear with layer share -> softer
            S[v, v] = 2 * (1 + nu) / Eab
        return np.linalg.inv(S)

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        names = {f.name for f in fields(Material)}
        return Material(**{k: v for k, v in d.items() if k in names})


# ------------------------------------------------------------------ print settings
# infill pattern -> (c, n) for stiffness in layer, across, strength in layer, across. Relative value at density r:
#   f(r) = c · r^n · (1 − r⁴) + r⁴      (r⁴ leads to solid material at 100 %)
# Guide values after Gibson/Ashby: prismatic patterns (grid, triangles) are continuous walls across the layers
# (∝ r), reduced in the plane depending on direction; gyroid is bending-dominated (∝ r^1.5…1.6).
INFILL_PATTERNS = {
    "Gyroid":   ((1.0, 1.6), (1.0, 1.6), (1.0, 1.5), (1.0, 1.5)),
    "Gitter":   ((0.4, 1.0), (1.0, 1.0), (0.4, 1.0), (1.0, 1.0)),
    "Dreiecke": ((1 / 3, 1.0), (1.0, 1.0), (1 / 3, 1.0), (1.0, 1.0)),
    "Kubisch":  ((0.2, 1.0), (0.2, 1.0), (0.2, 1.0), (0.2, 1.0)),
}


def infill_factors(pattern: str, infill_pct: float) -> tuple[float, float, float, float]:
    """Relative values of the infill compared with solid material: (E in layer, E across, strength in layer, across)."""
    r = min(max(float(infill_pct) / 100.0, 0.0), 1.0)
    out = []
    for c, n in INFILL_PATTERNS.get(pattern, INFILL_PATTERNS["Gyroid"]):
        out.append(c * r ** n * (1 - r ** 4) + r ** 4)
    return tuple(out)


@dataclass
class PrintSettings:
    """Slicer settings for 3D-printed materials (apply to all printed bodies of the study)."""
    wall: float = 0.8          # mm wall thickness (number of walls × line width)
    infill: float = 15.0       # % infill density
    pattern: str = "Gyroid"
    top_layers: int = 5
    bottom_layers: int = 3
    layer_height: float = 0.2  # mm
    gcode: str = ""            # G-code file: replaces wall/infill/layers by the real paths

    @property
    def solid(self) -> bool:
        return self.infill >= 99.999 and not self.gcode

    @property
    def top(self) -> float:
        return self.top_layers * self.layer_height

    @property
    def bottom(self) -> float:
        return self.bottom_layers * self.layer_height

    def key(self):
        import os
        g = (self.gcode, os.path.getmtime(self.gcode) if self.gcode and os.path.exists(self.gcode) else 0)
        return (round(self.wall, 6), round(self.infill, 6), self.pattern, self.top_layers, self.bottom_layers,
                round(self.layer_height, 6), g)

    def describe(self) -> str:
        if self.gcode:
            import os
            return f"G-Code {os.path.basename(self.gcode)}"
        return (f"Wand {self.wall:g} mm, Füllung {self.infill:g} % {self.pattern}, "
                f"{self.top_layers} oben / {self.bottom_layers} unten × {self.layer_height:g} mm")

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        names = {f.name for f in fields(PrintSettings)}
        return PrintSettings(**{k: v for k, v in (d or {}).items() if k in names})


K_AIR = 0.026          # W/(m K), still air in the infill cells (cells ~mm: no convection)


def infill_conductivity(k: float, r: float) -> float:
    """Heat conduction of the infill core: walls (Lemlich: 2/3 for open-cell foam, continuous in print direction) in parallel
    with the air. r·(2+r)/3 becomes solid at 100 %. Air is not negligible for plastics (0.026 vs. 0.13–0.2)."""
    return (1.0 - r) * K_AIR + r * (2.0 + r) / 3.0 * k


def infill_material(m: "Material", ps: PrintSettings) -> "Material":
    """Material of the infill core (homogenised): stiffness, strength, density and heat conduction reduced.
    Thermal expansion stays (a lattice of the same material expands freely the same way)."""
    fe_xy, fe_z, fs_xy, fs_z = infill_factors(ps.pattern, ps.infill)
    r = min(max(ps.infill / 100.0, 0.0), 1.0)
    return Material(m.name + " (Füllung)", m.E * fe_xy, m.nu, m.rho * r, m.yield_strength * fs_xy,
                    infill_conductivity(m.k, r), m.alpha, m.cp, printed=True, E_z=m.Ez * fe_z,
                    strength_z=m.strength_z * fs_z, shear_z=m.shear_z * fs_z)


def _p(name, E, Ez, nu, rho, s_xy, s_z, t_z, k, alpha, cp):
    return Material(name, E, nu, rho, s_xy, k, alpha, cp, printed=True, E_z=Ez, strength_z=s_z, shear_z=t_z)


# guide values FDM, 100 % infill, 0.2 mm layer, well-dried filament.
# Real values depend strongly on nozzle, temperature, cooling and manufacturer.
PRINTED = [
    _p("PLA (3D-Druck)",     3500, 3100, 0.36, 1240, 55, 30, 25, 0.13, 68e-6, 1800),
    _p("PETG (3D-Druck)",    2000, 1800, 0.38, 1270, 45, 30, 24, 0.20, 60e-6, 1200),
    _p("PLA-CF (3D-Druck)",  5000, 3000, 0.33, 1290, 50, 22, 18, 0.20, 45e-6, 1500),
    _p("PETG-CF (3D-Druck)", 4000, 2400, 0.35, 1300, 50, 25, 20, 0.25, 40e-6, 1200),
    _p("ASA (3D-Druck)",     2100, 1800, 0.35, 1070, 40, 25, 20, 0.17, 95e-6, 1300),
    _p("ABS (3D-Druck)",     2100, 1800, 0.35, 1040, 38, 22, 18, 0.17, 90e-6, 1400),
]

SOLID = [
    Material("Baustahl S235", 210000, 0.30, 7850, 235, 50, 12e-6, 460),
    Material("Baustahl S355", 210000, 0.30, 7850, 355, 50, 12e-6, 460),
    Material("Vergütungsstahl 42CrMo4", 210000, 0.30, 7850, 750, 42, 11.5e-6, 460),
    Material("Edelstahl 1.4301", 200000, 0.29, 7900, 210, 15, 16e-6, 500),
    Material("Aluminium EN AW-6061 T6", 69000, 0.33, 2700, 240, 167, 23.6e-6, 896),
    Material("Aluminium EN AW-7075 T6", 71700, 0.33, 2810, 455, 130, 23.4e-6, 960),
    Material("Aluminium EN AW-5083", 71000, 0.33, 2660, 125, 117, 23.8e-6, 900),
    Material("Grauguss EN-GJL-250", 110000, 0.26, 7200, 165, 48, 10e-6, 460),
    Material("Sphäroguss EN-GJS-400-15", 169000, 0.275, 7100, 250, 36.2, 12.5e-6, 515),   # EN 1563, wall ≤ 60 mm
    Material("Titan Ti-6Al-4V", 114000, 0.34, 4430, 880, 6.7, 8.6e-6, 526),
    Material("Kupfer Cu-ETP", 117000, 0.34, 8940, 70, 390, 17e-6, 385),
    Material("Messing CuZn39Pb3", 97000, 0.34, 8470, 250, 120, 20.5e-6, 380),
    Material("PA6 (Polyamid, gespritzt)", 2800, 0.39, 1140, 70, 0.25, 90e-6, 1700),
    Material("POM (Polyacetal, gespritzt)", 2900, 0.35, 1410, 65, 0.31, 110e-6, 1500),
]

LIBRARY: dict[str, Material] = {m.name: m for m in PRINTED + SOLID}

DEFAULT = "Baustahl S235"
AXES = ("X", "Y", "Z")
