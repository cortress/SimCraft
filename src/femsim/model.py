"""Studiendefinition: Analyseart, Werkstoffe, Randbedingungen, Lasten.
Alles als einfache Datenklassen, speicherbar als JSON."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict

from .materials import Material, LIBRARY, DEFAULT

STATIC, MODAL, THERMAL = "static", "modal", "thermal"
STUDY_NAMES = {STATIC: "Linear-statisch", MODAL: "Modalanalyse", THERMAL: "Thermisch (stationär)"}

# Randbedingungstypen: (Anzeigename, erlaubte Studien, Felder)
BC_TYPES = {
    "fixed":       ("Feste Einspannung", (STATIC, MODAL)),
    "displacement": ("Lager / Verschiebung", (STATIC, MODAL)),
    "force":       ("Kraft", (STATIC,)),
    "pressure":    ("Druck", (STATIC,)),
    "gravity":     ("Schwerkraft / Beschleunigung", (STATIC,)),
    "thermal_strain": ("Temperaturlast (Wärmedehnung)", (STATIC,)),
    "temperature": ("Temperatur", (THERMAL,)),
    "heat_flux":   ("Wärmestromdichte", (THERMAL,)),
    "heat_power":  ("Wärmeleistung (Fläche)", (THERMAL,)),
    "convection":  ("Konvektion", (THERMAL,)),
    "volume_heat": ("Wärmequelle (Volumen)", (THERMAL,)),
    "bolt":        ("Schraube", (STATIC, MODAL)),
    "weld":        ("Schweißnaht", (STATIC,)),
}

# Flaechenbezogene Typen (brauchen eine Flaechenauswahl)
FACE_TYPES = {"fixed", "displacement", "force", "pressure", "temperature",
              "heat_flux", "heat_power", "convection", "bolt"}

FORCE_DIR_MODES = {"components": "Komponenten X/Y/Z", "vector": "Betrag + Richtungsvektor",
                   "normal": "Betrag, senkrecht zur Fläche"}


@dataclass
class BC:
    kind: str
    name: str = ""
    faces: list[int] = field(default_factory=list)
    volumes: list[int] = field(default_factory=list)   # leer = alle
    # Lager/Verschiebung: fix je Richtung (None = frei), Wert in mm
    ux: float | None = 0.0
    uy: float | None = 0.0
    uz: float | None = 0.0
    # Kraft [N] gesamt / Beschleunigung [m/s^2]
    fx: float = 0.0
    fy: float = 0.0
    fz: float = 0.0
    value: float = 0.0      # Druck MPa, Temperatur degC, q W/m^2, P W, h W/(m^2 K)
    value2: float = 20.0    # Umgebungstemperatur bei Konvektion / Referenztemp.
    source: str = "uniform"  # Temperaturlast: "uniform" oder "thermal" (aus Thermik-Studie)
    enabled: bool = True
    # Kraft: Angriff an Flaechen oder an einem Punkt, Richtung frei definierbar
    apply: str = "face"                  # "face" | "point"
    point: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    radius: float = 0.0                  # Einflussradius Punktlast [mm], 0 = automatisch
    dir_mode: str = "components"         # siehe FORCE_DIR_MODES
    magnitude: float = 0.0               # [N]
    dvec: list[float] = field(default_factory=lambda: [0.0, 0.0, -1.0])
    # Schraube: faces = Kopfseite, faces2 = Mutter-/Gewindeseite
    faces2: list[int] = field(default_factory=list)
    bolt_size: str = "M8"
    bolt_grade: str = "8.8"
    preload_on: bool = False
    preload: float = 0.0                 # Vorspannkraft [N]
    # Schweissnaht zwischen volumes[0] und volumes[1]
    weld_type: str = "fillet"            # "fillet" | "butt"
    weld_a: float = 4.0                  # a-Mass bzw. Blechdicke [mm]
    weld_len: float = 0.0                # Nahtlaenge [mm], 0 = Umfang der Kontaktflaeche
    weld_metal: str = "S235"

    def label(self) -> str:
        base = BC_TYPES.get(self.kind, (self.kind,))[0]
        return self.name or base


@dataclass
class MeshSettings:
    size: float = 0.0          # 0 = automatisch (aus Bauteilgroesse)
    size_min: float = 0.0
    curvature: int = 12


@dataclass
class Study:
    kind: str = STATIC
    name: str = "Studie 1"
    cad_path: str = ""
    materials: dict[int, Material] = field(default_factory=dict)  # Volumen -> Werkstoff
    default_material: Material = field(default_factory=lambda: LIBRARY[DEFAULT])
    bcs: list[BC] = field(default_factory=list)
    mesh: MeshSettings = field(default_factory=MeshSettings)
    n_modes: int = 6
    modal_shift_hz: float = 0.0
    build_axis: int = 2        # Druckrichtung bei 3D-gedruckten Werkstoffen: 0=X, 1=Y, 2=Z

    def material_for(self, vol: int) -> Material:
        return self.materials.get(vol, self.default_material)

    # ---------------------------------------------------------------- JSON
    def to_json(self) -> str:
        d = {
            "kind": self.kind, "name": self.name, "cad_path": self.cad_path,
            "materials": {str(k): v.to_dict() for k, v in self.materials.items()},
            "default_material": self.default_material.to_dict(),
            "bcs": [asdict(b) for b in self.bcs],
            "mesh": asdict(self.mesh),
            "n_modes": self.n_modes, "modal_shift_hz": self.modal_shift_hz,
            "build_axis": self.build_axis,
        }
        return json.dumps(d, indent=2, ensure_ascii=False)

    @staticmethod
    def from_json(s: str) -> "Study":
        d = json.loads(s)
        st = Study(kind=d["kind"], name=d.get("name", "Studie"), cad_path=d.get("cad_path", ""))
        st.materials = {int(k): Material.from_dict(v) for k, v in d.get("materials", {}).items()}
        st.default_material = Material.from_dict(d["default_material"])
        known = set(BC.__dataclass_fields__)
        st.bcs = [BC(**{k: v for k, v in b.items() if k in known}) for b in d.get("bcs", [])]
        st.mesh = MeshSettings(**d.get("mesh", {}))
        st.n_modes = d.get("n_modes", 6)
        st.modal_shift_hz = d.get("modal_shift_hz", 0.0)
        st.build_axis = d.get("build_axis", 2)
        return st
