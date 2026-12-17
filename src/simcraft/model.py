"""Study definition: analysis type, materials, boundary conditions, loads.
Everything as simple data classes, storable as JSON."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict

from .materials import Material, LIBRARY, DEFAULT, PrintSettings
from .fluids import Fluid, FLUID_LIB, DEFAULT_AIR, DEFAULT_LIQUID

STATIC, MODAL, THERMAL = "static", "modal", "thermal"
AERO, FLUID = "aero", "fluid"            # flow (SU2), see docs/ROADMAP-CFD.md
FLOW_KINDS = (AERO, FLUID)
STUDY_NAMES = {STATIC: "Linear-statisch", MODAL: "Modalanalyse", THERMAL: "Thermisch (stationär)",
               AERO: "Aerodynamik (Umströmung)", FLUID: "Strömung (Durchströmung)"}

# boundary condition types: (display name, allowed studies, fields)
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
    # flow: part faces without a boundary condition are no-slip walls
    "inlet":       ("Einlass", (FLUID,)),
    "outlet":      ("Auslass (Druck)", (FLUID,)),
    "slip_wall":   ("Wand reibungsfrei", (AERO, FLUID)),
    "symmetry":    ("Symmetrieebene", (AERO, FLUID)),
}

# face-based types (need a face selection)
FACE_TYPES = {"fixed", "displacement", "force", "pressure", "temperature",
              "heat_flux", "heat_power", "convection", "bolt", "inlet", "outlet", "slip_wall", "symmetry"}

INLET_SPECS = {"velocity": "Geschwindigkeit [m/s]", "volume": "Volumenstrom [l/min]", "mass": "Massenstrom [kg/s]"}
FLOW_DIRS = ["+X", "-X", "+Y", "-Y", "+Z", "-Z"]
GROUND_MODES = {"none": "kein Boden (frei)", "fixed": "fester Boden", "moving": "mitlaufender Boden (Fahrzeug)"}
FLUID_DOMAINS = {"cavity": "Hohlraum im Bauteil", "solid": "Bauteil = Fluidkörper"}
TURB_MODELS = {"auto": "automatisch (Re)", "laminar": "laminar", "sst": "turbulent (SST)"}
FLOW_MESH_LEVELS = {"coarse": "grob (schnell)", "medium": "mittel", "fine": "fein (genau)"}
FLOW_SOLVERS = {"auto": "automatisch", "su2": "SU2", "openfoam": "OpenFOAM (Zusatzpaket)"}

FORCE_DIR_MODES = {"components": "Komponenten X/Y/Z", "vector": "Betrag + Richtungsvektor",
                   "normal": "Betrag, senkrecht zur Fläche"}


@dataclass
class BC:
    kind: str
    name: str = ""
    faces: list[int] = field(default_factory=list)
    volumes: list[int] = field(default_factory=list)   # empty = all
    # support/displacement: fixed per direction (None = free), value in mm
    ux: float | None = 0.0
    uy: float | None = 0.0
    uz: float | None = 0.0
    # force [N] total / acceleration [m/s^2]
    fx: float = 0.0
    fy: float = 0.0
    fz: float = 0.0
    value: float = 0.0      # pressure MPa, temperature degC, q W/m^2, P W, h W/(m^2 K)
    value2: float = 20.0    # ambient temperature for convection / reference temp.
    source: str = "uniform"  # temperature load: "uniform" or "thermal" (from a thermal study)
    enabled: bool = True
    # force: applied on faces or at a point, direction freely definable
    apply: str = "face"                  # "face" | "point"
    point: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    radius: float = 0.0                  # influence radius of a point load [mm], 0 = automatic
    dir_mode: str = "components"         # see FORCE_DIR_MODES
    magnitude: float = 0.0               # [N]
    dvec: list[float] = field(default_factory=lambda: [0.0, 0.0, -1.0])
    # bolt: faces = head side, faces2 = nut/thread side
    faces2: list[int] = field(default_factory=list)
    bolt_size: str = "M8"
    bolt_grade: str = "8.8"
    preload_on: bool = False
    preload: float = 0.0                 # preload [N]
    # weld between volumes[0] and volumes[1]
    weld_type: str = "fillet"            # "fillet" | "butt"
    weld_a: float = 4.0                  # a-Mass bzw. Blechdicke [mm]
    weld_len: float = 0.0                # weld length [mm], 0 = perimeter of the contact face
    weld_metal: str = "S235"
    # flow: inlet value = value in the unit of flow_spec, outlet value = static gauge pressure [Pa]
    flow_spec: str = "velocity"          # see INLET_SPECS

    def label(self) -> str:
        base = BC_TYPES.get(self.kind, (self.kind,))[0]
        return self.name or base


@dataclass
class MeshSettings:
    size: float = 0.0          # 0 = automatic (from the part size)
    size_min: float = 0.0
    curvature: int = 12


@dataclass
class FlowSettings:
    """Settings of a flow study (AERO/FLUID). Wind-tunnel distances in part lengths L
    (largest extent of the part)."""
    fluid: Fluid = field(default_factory=lambda: FLUID_LIB[DEFAULT_AIR])
    velocity: float = 10.0               # free-stream velocity [m/s] (AERO)
    direction: str = "+X"                # flow direction (AERO), see FLOW_DIRS
    ground: str = "none"                 # see GROUND_MODES; floor at the underside (−Z) of the part
    upstream: float = 3.0                # distance of the inlet in front of the part [L]
    downstream: float = 8.0              # distance of the outlet behind the part [L]
    side: float = 3.0                    # lateral/top distance [L]
    domain: str = "cavity"               # FLUID: see FLUID_DOMAINS
    free_outlet: bool = False            # FLUID/cavity: discharge into open space (ambient region instead of outlet cap)
    turbulence: str = "auto"             # see TURB_MODELS
    iterations: int = 2000
    mesh_level: str = "medium"           # mesh level: coarse / medium / fine (cfd/mesh.py LEVELS)
    layers: bool = True                  # prism layers at no-slip walls (y⁺ ≈ 1 for turbulent)
    v_wall: float = 0.0                  # reference velocity of the wall layers [m/s], 0 = automatic
    solver: str = "auto"                 # see FLOW_SOLVERS (OpenFOAM: add-on, cfd/openfoam.py)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["fluid"] = self.fluid.to_dict()
        return d

    @staticmethod
    def from_dict(d: dict) -> "FlowSettings":
        known = set(FlowSettings.__dataclass_fields__)
        f = FlowSettings(**{k: v for k, v in d.items() if k in known and k != "fluid"})
        if "fluid" in d:
            f.fluid = Fluid.from_dict(d["fluid"])
        return f


@dataclass
class Study:
    kind: str = STATIC
    name: str = "Studie 1"
    cad_path: str = ""
    materials: dict[int, Material] = field(default_factory=dict)  # volume -> material
    default_material: Material = field(default_factory=lambda: LIBRARY[DEFAULT])
    bcs: list[BC] = field(default_factory=list)
    mesh: MeshSettings = field(default_factory=MeshSettings)
    n_modes: int = 6
    modal_shift_hz: float = 0.0
    nonlinear: bool = False    # statics: large deformation (geometrically nonlinear, Newton with load steps)
    build_axis: int = 2        # print direction for 3D-printed materials: 0=X, 1=Y, 2=Z
    printing: PrintSettings = field(default_factory=PrintSettings)   # walls, infill, layers (3D printing only)
    flow: FlowSettings = field(default_factory=FlowSettings)   # AERO/FLUID only

    def __post_init__(self):
        if self.kind == FLUID and self.flow.fluid.name == DEFAULT_AIR:
            self.flow.fluid = FLUID_LIB[DEFAULT_LIQUID]

    @property
    def is_flow(self) -> bool:
        return self.kind in FLOW_KINDS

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
            "n_modes": self.n_modes, "modal_shift_hz": self.modal_shift_hz, "nonlinear": self.nonlinear,
            "build_axis": self.build_axis,
            "printing": self.printing.to_dict(),
        }
        if self.is_flow:
            d["flow"] = self.flow.to_dict()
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
        st.nonlinear = bool(d.get("nonlinear", False))
        st.build_axis = d.get("build_axis", 2)
        # older projects without print settings computed as solid (100 % infill) – keep it that way
        st.printing = PrintSettings.from_dict(d["printing"]) if "printing" in d else PrintSettings(infill=100.0)
        if "flow" in d:
            st.flow = FlowSettings.from_dict(d["flow"])
        return st
