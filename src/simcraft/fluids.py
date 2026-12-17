"""Fluid library for flow studies. Values in SI units (as SU2):
ρ [kg/m³], μ [Pa·s], c_p [J/(kg·K)], k [W/(m·K)]. Source: VDI Heat Atlas / manufacturer data (guide values)."""
from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Fluid:
    name: str
    rho: float          # density [kg/m³]
    mu: float           # dynamic viscosity [Pa·s]
    cp: float           # specific heat capacity [J/(kg·K)]
    k: float            # thermal conductivity [W/(m·K)]
    T: float = 20.0     # reference temperature [°C]
    gas: bool = False   # gas: check the Mach number (incompressible only up to Ma 0.3)
    c_sound: float = 0.0  # speed of sound [m/s] (for the Mach number)

    @property
    def nu(self) -> float:
        """kinematic viscosity [m²/s]"""
        return self.mu / self.rho

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Fluid":
        known = set(Fluid.__dataclass_fields__)
        return Fluid(**{k: v for k, v in d.items() if k in known})


FLUIDS = [
    Fluid("Luft 20 °C", 1.204, 1.813e-5, 1005.0, 0.0257, 20.0, True, 343.2),
    Fluid("Luft 40 °C", 1.127, 1.907e-5, 1007.0, 0.0271, 40.0, True, 355.3),
    Fluid("Wasser 20 °C", 998.2, 1.002e-3, 4184.0, 0.598, 20.0, False, 1482.0),
    Fluid("Wasser 60 °C", 983.2, 0.467e-3, 4185.0, 0.651, 60.0, False, 1551.0),
    Fluid("Wasser-Glykol 50 % 20 °C", 1071.0, 3.9e-3, 3300.0, 0.38, 20.0, False, 1600.0),
    Fluid("Hydrauliköl HLP 46 (40 °C)", 862.0, 0.0397, 1900.0, 0.13, 40.0, False, 1400.0),
    Fluid("Hydrauliköl HLP 46 (20 °C)", 875.0, 0.112, 1850.0, 0.13, 20.0, False, 1450.0),
]
FLUID_LIB = {f.name: f for f in FLUIDS}
DEFAULT_AIR = "Luft 20 °C"
DEFAULT_LIQUID = "Wasser 20 °C"
