"""Solve flow (phase 4): create the SU2 configuration from study, domain and mesh, start SU2
(abortable, progress per iteration), evaluate key figures.

Boundaries (markers = groups of the domain, see domain.py / mesh.py):
  inlet            AERO: velocity in flow direction
  inlet_<i>        FLUID: velocity normal to the cap face; volume/mass flow is controlled
  outlet, outlet_<i>  static pressure (gauge pressure from the boundary condition, aero 0)
  far              frictionless channel wall (symmetry)
  ground           fixed floor: no-slip wall; moving floor: no-slip wall that moves with the free stream
                   (SU2 MOVING_WALL) – boundary layer only below the part, where the fluid is slower
  wall             part: no-slip wall
  slip_wall_<i>    frictionless wall · symmetry_<i> symmetry plane

Convergence: aero ends when c_D is stable (Cauchy criterion); internal flow after a relative residual drop.
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field, asdict

import numpy as np

from ..i18n import grp
from ..model import Study, AERO
from . import su2
from .domain import FlowDomain
from .mesh import FlowMesh, flow_reference, is_turbulent

AXIS_NAMES = "XYZ"
MASS_TOL = 0.05                          # mass balance: above this the fluid result counts as unusable
AVG_WIN, AVG_TOL = 200, 0.005            # aero: c_D mean over 2 windows of 200 iterations, change < 0.5 %


def _g(v: float, sig: int = 3) -> str:
    """Number without exponent notation: 6180 instead of 6.18e+03, 0.0123 stays."""
    a = abs(v)
    if a >= 10 ** sig:
        return f"{v:,.0f}".replace(",", " ")
    if a and a < 1e-3:
        return f"{v:.2e}"
    return f"{v:.{sig}g}"


@dataclass
class FlowResult:
    kind: str
    case_dir: str
    turbulent: bool = False
    iterations: int = 0
    converged: bool = False
    stopped: bool = False
    seconds: float = 0.0
    U: float = 0.0                       # reference velocity [m/s]
    Re: float = 0.0
    q_ref: float = 0.0                   # dynamic pressure ½ ρ U² [Pa]
    ref_area: float = 0.0                # frontal area [m²] (aero)
    forces: dict = field(default_factory=dict)     # Fx, Fy, Fz [N], cd, cl, cs, drag, lift, side [N]
    openings: dict = field(default_factory=dict)   # Marker -> {kind, area [m²], Q [m³/s], p [Pa], p_tot [Pa], v [m/s]}
    dp: float = 0.0                      # static pressure loss inlet – outlet [Pa] (fluid)
    dp_total: float = 0.0                # total pressure loss [Pa] (fluid)
    v_max: float = 0.0                   # largest velocity in the domain [m/s]
    history: dict = field(default_factory=dict)    # iter, rms_p, cd (for the history chart)
    mass_error: float = 0.0              # |Q_out − Q_in| / Q_in (fluid)
    y_plus: list = field(default_factory=list)      # [mean, max] at the part wall (first layer)
    averaged: int = 0                    # forces averaged over this many iterations (0 = final value)
    cd_band: float = 0.0                 # fluctuation of c_D in the averaging window [± %]
    rho: float = 0.0                     # density [kg/m³]
    warnings: list = field(default_factory=list)
    solver: str = "SU2"                    # SU2 or OpenFOAM (add-on)

    def save(self, path=None):
        with open(path or os.path.join(self.case_dir, "result.json"), "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=1)

    @staticmethod
    def load(path) -> "FlowResult":
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        known = set(FlowResult.__dataclass_fields__)
        return FlowResult(**{k: v for k, v in d.items() if k in known})

    @property
    def zeta(self) -> float:
        """Loss coefficient ζ = total pressure loss / dynamic pressure at the inlet (fluid)."""
        return self.dp_total / self.q_ref if self.q_ref > 0 else 0.0

    @property
    def narrowest(self) -> tuple[str, float] | None:
        """(marker, v) of the fastest opening if it is clearly faster than the inlet (nozzle, constriction).
        The ambient region (discharge into open space) does not count."""
        o = [(g, x["v"]) for g, x in self.openings.items() if g != "outlet_free" and x.get("v", 0) > 0]
        if not o or not self.rho:
            return None
        g, v = max(o, key=lambda t: t[1])
        return (g, v) if v > 1.05 * self.U else None

    @property
    def zeta_narrow(self) -> float:
        """ζ referred to the fastest (narrowest) opening – the usual reference for nozzles and constrictions."""
        n = self.narrowest
        return self.dp_total / (0.5 * self.rho * n[1] ** 2) if n else 0.0

    @property
    def free_jet(self) -> bool:
        return "outlet_free" in self.openings

    def nozzle(self) -> dict:
        """Nozzle key figures for discharge into open space: K-factor Q/√p [l/min/√bar] with p = static inlet gauge pressure
        against the ambient, jet velocity √(2 Δp_tot/ρ), effective cross-section A_eff = Q / v_jet."""
        if not self.free_jet or not self.rho:
            return {}
        q = sum(o["Q"] for o in self.openings.values() if o["kind"] == "inlet")
        p_in = sum(o["p"] * o["area"] for o in self.openings.values() if o["kind"] == "inlet") / \
            max(sum(o["area"] for o in self.openings.values() if o["kind"] == "inlet"), 1e-30)
        p_amb = self.openings["outlet_free"]["p"]
        dp = p_in - p_amb
        out = {"Q": q, "p": dp}
        if dp > 0:
            out["K"] = q * 60000 / math.sqrt(dp / 1e5)
        if self.dp_total > 0:
            vj = math.sqrt(2 * self.dp_total / self.rho)
            out |= {"v_jet": vj, "A_eff": q / vj}
        return out

    def summary_rows(self) -> list[tuple[str, str]]:
        """Key figures as (name, value) for the value table."""
        rows = []
        state = "abgebrochen" if self.stopped else ("konvergiert" if self.converged else "nicht konvergiert")
        rows.append(("Rechnung", f"{self.solver}: {self.iterations} Iterationen, {state} ({self.seconds:.0f} s)"))
        rows.append(("Strömung", f"{'turbulent (SST)' if self.turbulent else 'laminar'}, "
                     f"Re = {grp(self.Re)}"))
        if self.kind == AERO:
            f = self.forces
            rows += [("Widerstand", f"{_g(f['drag'])} N  (c_W = {_g(f['cd'])})"),
                     ("Auftrieb", f"{_g(f['lift'])} N  (c_A = {_g(f['cl'])})"),
                     ("Seitenkraft", f"{_g(f['side'])} N"),
                     ("Stirnfläche", f"{_g(self.ref_area * 1e4)} cm²"),
                     ("Staudruck", f"{_g(self.q_ref)} Pa"),
                     ("Kraft X / Y / Z", f"{_g(f['Fx'])} / {_g(f['Fy'])} / {_g(f['Fz'])} N")]
        else:
            rows += [("Druckverlust Δp", f"{_g(self.dp)} Pa  ({_g(self.dp / 1e5)} bar)"),
                     ("Totaldruckverlust", f"{_g(self.dp_total)} Pa")]
            if self.q_ref > 0:
                rows.append(("Verlustbeiwert ζ", f"{_g(self.zeta)}  (Δp_tot / ½ρv², v am Einlass {_g(self.U)} m/s)"))
            n = self.narrowest
            if n:
                rows.append(("ζ engste Öffnung", f"{_g(self.zeta_narrow)}  (v = {_g(n[1])} m/s an "
                             f"{'Auslass' if n[0].startswith('outlet') else 'Einlass'} {n[0].split('_')[-1]})"))
            nz = self.nozzle()
            if nz.get("K"):
                rows.append(("K-Faktor", f"{_g(nz['K'])} l/min/√bar  (Q = K·√p, p = {_g(nz['p'] / 1e5)} bar)"))
            if nz.get("v_jet"):
                d = math.sqrt(4 * nz["A_eff"] / math.pi) * 1000
                rows.append(("Strahl", f"v ≈ {_g(nz['v_jet'])} m/s (aus Δp_tot) · wirksamer Querschnitt "
                             f"{_g(nz['A_eff'] * 1e6)} mm² (≙ Ø {_g(d)} mm)"))
            for name, o in self.openings.items():
                if name == "outlet_free":
                    rows.append(("Umgebung (Austritt)", f"{_g(o['Q'] * 60000)} l/min · p = {_g(o['p'])} Pa"))
                    continue
                label = ("Einlass " if o["kind"] == "inlet" else "Auslass ") + name.split("_")[-1]
                rows.append((label, f"{_g(o['Q'] * 60000)} l/min · v = {_g(o['v'])} m/s · p = {_g(o['p'])} Pa"))
        rows.append(("Größte Geschwindigkeit", f"{_g(self.v_max)} m/s"))
        if self.y_plus:
            rows.append(("y⁺ an der Wand", f"Mittel {_g(self.y_plus[0])} · Max {_g(self.y_plus[1])}"))
        return rows


# ---------------------------------------------------------------- plain language (preliminary, phase 6 extends it)
@dataclass
class FlowVerdict:
    """Short version for the "Assessment" panel (same fields as interpret.Assessment)."""
    color: str
    badge: str
    headline: str
    conclusion: str
    findings: list = field(default_factory=list)
    pdf: bool = False                    # PDF report for flow follows in phase 8


def assess(res: FlowResult) -> FlowVerdict:
    from ..interpret import Finding
    f = []
    if res.kind == AERO:
        F = res.forces
        head = f"Widerstand {_g(F['drag'])} N · c_W = {_g(F['cd'])}"
        txt = (f"Bei {_g(res.U)} m/s (Staudruck {_g(res.q_ref)} Pa) wirkt auf das Bauteil ein Widerstand von "
               f"{_g(F['drag'])} N und ein Auftrieb von {_g(F['lift'])} N (Stirnfläche {_g(res.ref_area * 1e4)} cm²).")
    else:
        q = sum(o["Q"] for o in res.openings.values() if o["kind"] == "inlet")
        nz = res.nozzle()
        if nz.get("K"):
            head = f"{_g(nz['p'] / 1e5)} bar Vordruck bei {_g(q * 60000)} l/min · K = {_g(nz['K'])}"
            txt = (f"Für {_g(q * 60000)} l/min braucht die Düse am Einlass {_g(nz['p'])} Pa ({_g(nz['p'] / 1e5)} bar) "
                   f"Überdruck gegen die Umgebung (K-Faktor {_g(nz['K'])} l/min/√bar). Größte Geschwindigkeit "
                   f"{_g(res.v_max)} m/s.")
        else:
            head = f"Druckverlust {_g(res.dp)} Pa bei {_g(q * 60000)} l/min"
            txt = (f"Zwischen Ein- und Auslass fällt der statische Druck um {_g(res.dp)} Pa "
                   f"({_g(res.dp / 1e5)} bar), der Totaldruck um {_g(res.dp_total)} Pa. "
                   f"Größte Geschwindigkeit {_g(res.v_max)} m/s.")
    if res.stopped:
        f.append(Finding("warn", "Abgebrochen", "Die Rechnung wurde vorzeitig beendet – Werte sind vorläufig."))
    elif res.converged:
        f.append(Finding("ok", "Rechnung konvergiert", f"{res.iterations} Iterationen, {res.seconds:.0f} s."))
        if res.averaged:
            f.append(Finding("info", "Kräfte gemittelt",
                             f"Die Strömung hinter dem Bauteil pendelt (Ablösung). c_W ist eingeschwungen und über "
                             f"die letzten {res.averaged} Iterationen gemittelt; Schwankung ±{res.cd_band:.1f} %."))
    for w in res.warnings:
        f.append(Finding("warn", "Hinweis", w))
    if res.turbulent and res.y_plus and not res.stopped:
        if res.y_plus[1] > 5:
            f.append(Finding("warn", "Wandauflösung", f"y⁺ bis {_g(res.y_plus[1])} (Mittel {_g(res.y_plus[0])}). "
                             "Das SST-Modell braucht y⁺ ≈ 1 an der Wand – Reibung und Ablösung sind dort unsicher. "
                             "Feineres Netz wählen."))
        else:
            f.append(Finding("ok", "Wandauflösung", f"y⁺ Mittel {_g(res.y_plus[0])}, Max {_g(res.y_plus[1])} – "
                             "passend für das SST-Modell (≈ 1)."))
    f.append(Finding("info", "Modell", f"{'Turbulent (SST-Modell)' if res.turbulent else 'Laminar'}, "
                     f"Re = {_g(res.Re)}, stationär, inkompressibel. Netzfehler und Detailbewertung folgen "
                     "(Netzstudie, Phase 6)."))
    color = "#FFB648" if (res.stopped or not res.converged) else "#59B233"
    if res.kind != AERO and res.mass_error > MASS_TOL and not res.stopped:
        # inlet and outlet do not match: the field has not converged, numbers would be misleading
        color, head = "#FF5F4F", "Ergebnis unbrauchbar – Rechnung nicht auskonvergiert"
        txt = (f"Durch die Auslässe fließen {100 * res.mass_error:.0f} % mehr oder weniger als durch die Einlässe. "
               "Das Strömungsfeld ist noch nicht stationär, Druckverlust und Geschwindigkeiten sind deshalb nicht "
               "belastbar. Mehr Iterationen, ein feineres Netz oder (bei turbulenter Strömung mit Umlenkung) ein "
               "kleinerer Volumenstrom zum Test.")
        f.insert(0, Finding("crit", "Massenbilanz verletzt", f"Abweichung {100 * res.mass_error:.0f} % "
                            f"(zulässig {100 * MASS_TOL:.0f} %)."))
    return FlowVerdict(color, "Aero" if res.kind == AERO else "Strömung", head, txt, f)


# ---------------------------------------------------------------- configuration
def _inward_normal(view, group) -> tuple[np.ndarray, float]:
    """Mean normal into the fluid and area [m²] of a boundary group from mesh_view.npz (triangles point into the fluid)."""
    X = view["X"].astype(float) * 1e-3
    tris = [view[f"tri_{group}"]] if f"tri_{group}" in view else []
    if f"quad_{group}" in view and len(view[f"quad_{group}"]):
        q = view[f"quad_{group}"]
        tris += [q[:, [0, 1, 2]], q[:, [0, 2, 3]]]
    T = np.vstack(tris)
    n = 0.5 * np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
    s = n.sum(axis=0)
    A = float(np.linalg.norm(n, axis=1).sum())
    return s / max(np.linalg.norm(s), 1e-30), A


def make_config(study: Study, dom: FlowDomain, fmesh: FlowMesh) -> tuple[dict, dict, dict]:
    """SU2 configuration. Returns (cfg, control targets {inlet: Q [m³/s]}, infos)."""
    fs, fl = study.flow, study.flow.fluid
    ref = flow_reference(study, dom) or (1.0, 1.0)
    U, L = ref
    Re = U * L / fl.nu if fl.nu else 0.0
    turb = is_turbulent(study, Re)
    view = np.load(os.path.join(os.path.dirname(fmesh.su2), "mesh_view.npz"))
    groups = set(fmesh.markers)
    if study.kind == AERO:
        d = np.zeros(3)
        d[dom.flow_axis] = dom.flow_sign
        vel0 = tuple(float(x) for x in U * d)
    else:
        vel0 = (0.0, 0.0, 0.0)
    cfg = su2.inc_base(mesh="mesh.su2", rho=fl.rho, mu=fl.mu, vel=vel0, iters=int(fs.iterations))
    cfg["OUTPUT_FILES"] = ("RESTART_ASCII",)
    cfg["OUTPUT_WRT_FREQ"] = 100                         # intermediate state for "Stop"
    cfg["SCREEN_WRT_FREQ_INNER"] = 1
    inlets, targets, outlets = [], {}, []
    sym, euler, heat, free = [], [], [], []
    for g in sorted(groups):
        if g == "inlet":
            inlets += [g, 0.0, float(U), *[float(x) for x in d]]
        elif g.startswith("inlet_"):
            b = study.bcs[int(g.split("_")[1])]
            n, A = _inward_normal(view, g)
            q = {"velocity": b.value * A, "volume": b.value / 60000, "mass": b.value / fl.rho}[b.flow_spec]
            v = q / A if A > 0 else 0.0
            inlets += [g, 0.0, float(v), *[float(x) for x in n]]
            if b.flow_spec != "velocity":
                targets[g] = q
        elif g == "outlet_free":
            # ambient (discharge into open space): far field with almost quiescent air/liquid, 0 Pa. A pressure outlet
            # diverges there (sprinkler: the jet entrains over the whole boundary, backflow builds up)
            free.append(g)
        elif g == "outlet":                              # aero outlet: 0 Pa
            outlets += [g, 0.0]
        elif g.startswith("outlet_"):
            outlets += [g, float(study.bcs[int(g.split("_")[1])].value)]
        elif g == "far" or g.startswith("symmetry_"):
            sym.append(g)
        elif g == "ground":
            heat.append(g)
        elif g.startswith("slip_wall_"):
            euler.append(g)
        else:                                            # wall and anything unknown: no-slip
            heat.append(g)
    if study.kind != AERO and inlets:
        # start with the (first) inlet velocity: SST derives k, ω of the initial field from |v| (0 -> NaN)
        # with an ambient region the start velocity is also the far-field flow: only FREE_AMBIENT of it
        f = FREE_AMBIENT if free else 1.0
        cfg["INC_VELOCITY_INIT"] = tuple(f * float(inlets[2]) * float(x) for x in inlets[3:6])
    cfg.update({"INC_INLET_TYPE": ("VELOCITY_INLET",) * (len(inlets) // 6), "MARKER_INLET": tuple(inlets)})
    if outlets:
        cfg.update({"INC_OUTLET_TYPE": ("PRESSURE_OUTLET",) * (len(outlets) // 2), "MARKER_OUTLET": tuple(outlets)})
    if free:
        cfg["MARKER_FAR"] = tuple(free)
    if sym:
        cfg["MARKER_SYM"] = tuple(sym)
    if euler:
        cfg["MARKER_EULER"] = tuple(euler)
    if heat:
        cfg["MARKER_HEATFLUX"] = tuple(x for g in heat for x in (g, 0.0))
    if "ground" in heat and study.kind == AERO and fs.ground == "moving":
        cfg.update({"SURFACE_MOVEMENT": "MOVING_WALL", "MARKER_MOVING": ("ground",),
                    "SURFACE_MOTION_ORIGIN": (0.0, 0.0, 0.0), "SURFACE_ROTATION_RATE": (0.0, 0.0, 0.0),
                    "SURFACE_TRANSLATION_RATE": vel0})
    walls = [g for g in heat if g == "wall"] or heat[:1]
    hist = ["ITER", "RMS_RES"]
    if study.kind == AERO:
        A_ref = dom.ref_area * 1e-6
        cfg.update({"MARKER_PLOTTING": tuple(walls), "MARKER_MONITORING": tuple(walls), "REF_AREA": A_ref})
        hist.append("AERO_COEFF")
        # end when c_D fluctuates by less than 10⁻⁴ over 10 iterations (cfd_bench: netz_cauchy4)
        cfg.update({"CONV_FIELD": "DRAG", "CONV_CAUCHY_ELEMS": 10, "CONV_CAUCHY_EPS": 1e-4, "CONV_STARTITER": 20})
        cfg["SCREEN_OUTPUT"] = ("INNER_ITER", "RMS_PRESSURE", "RMS_VELOCITY-X", "DRAG")
    else:
        hist.append("REL_RMS_RES")
        cfg.update({"CONV_FIELD": "REL_RMS_PRESSURE", "CONV_RESIDUAL_MINVAL": -6})
        cfg["SCREEN_OUTPUT"] = ("INNER_ITER", "RMS_PRESSURE", "RMS_VELOCITY-X", "REL_RMS_PRESSURE")
    cfg["HISTORY_OUTPUT"] = tuple(hist)
    if turb:
        cfg.update({"SOLVER": "INC_RANS", "KIND_TURB_MODEL": "SST","FREESTREAM_TURBULENCEINTENSITY": 0.01,
                    "FREESTREAM_TURB2LAMVISCRATIO": 10.0, "CONV_NUM_METHOD_TURB": "SCALAR_UPWIND",
                    "MUSCL_TURB": False, "TIME_DISCRE_TURB": "EULER_IMPLICIT",
                    # SST is unstable from the start with CFL 1000: ramp up adaptively
                    "CFL_NUMBER": 20.0, "CFL_ADAPT": True, "CFL_ADAPT_PARAM": (0.5, 1.2, 10.0, 500.0),
                    # wall cells at y⁺ ≈ 1 are extremely flat: MUSCL without limiter diverges there within 2–3
                    # iterations (body 30 m/s); Venkatakrishnan (coefficient 20, weakly limiting) is
                    # accurate but needs a reasonable start – see START_ITERS in solve()
                    "SLOPE_LIMITER_FLOW": "VENKATAKRISHNAN", "VENKAT_LIMITER_COEFF": 20.0})
        if study.kind != AERO:
            cfg["CONV_RESIDUAL_MINVAL"] = -4             # SST: −6 needs > 2000 iterations (pipe bend)
            # internal flow: 5 % turbulence intensity at the inlet (usual for pipes). With 1 % the turbulence decays in a
            # straight pipe after ~20 D, Δp/L drops to 80 % of Blasius (PHASE4.md, 4b)
            cfg["FREESTREAM_TURBULENCEINTENSITY"] = 0.05
    info = {"U": U, "Re": Re, "turbulent": turb, "q_ref": 0.5 * fl.rho * U * U}
    return cfg, targets, info


# ---------------------------------------------------------------- solving
def _history_cb(progress):
    """history.csv row -> progress(iteration, log10 pressure residual, c_D or None)."""
    if not progress:
        return None

    def on_row(r):
        if "Inner_Iter" in r and "rms[P]" in r:
            progress(int(r["Inner_Iter"]), r["rms[P]"], r.get("CD"))
    return on_row


def _progress_filter(log):
    """SU2 console lines for the log: table rows every 50 iterations, messages about the end/errors."""
    state = {"last": 0}

    def on_line(line):
        s = line.strip()
        if s.startswith("|") and s.count("|") >= 3:
            cells = [c.strip() for c in s.strip("|").split("|")]
            try:
                it = int(cells[0])
                vals = [float(c) for c in cells[1:]]
            except ValueError:
                return
            if log and (it - state["last"] >= 50 or it < 2):
                state["last"] = it
                log("SU2 " + "  ".join([f"It. {it}"] + [f"{v:.5g}" for v in vals]))
            return
        if log and any(k in s for k in ("Error", "ERROR", "converged", "Convergence", "Maximum number",
                                        "Exit Success", "nicht")):
            log("SU2: " + s)
    return on_line


# SST start: from the homogeneous initial field Venkatakrishnan runs into an unphysical field for the pipe bend
# (outlet 5× inlet, 6 m/s instead of 0.7 m/s – while the residual looks good). Barth-Jespersen limits strictly and
# starts robustly but computes too viscously (body: c_D 0.55 instead of 0.27–0.30). Hence two stages: START_ITERS
# iterations Barth-Jespersen, then Venkatakrishnan from this solution (pipe bend mass balance 0.4 %, PHASE4.md).
START_ITERS = 400
FREE_AMBIENT = 0.01                                   # ambient flow at the far field: share of the inlet velocity


def _start_stage(case, cfg, iters, log, stop, on_row, threads, on_line):
    """Stage 1 (SST): Barth-Jespersen without convergence stop. -> configuration of stage 2 (None after abort)."""
    c1 = dict(cfg, SLOPE_LIMITER_FLOW="BARTH_JESPERSEN", ITER=iters, CONV_FIELD="RMS_PRESSURE",
              CONV_RESIDUAL_MINVAL=-30)          # OUTPUT_WRT_FREQ stays: intermediate state for "Stop"
    c1.pop("VENKAT_LIMITER_COEFF", None)
    for k in [k for k in c1 if k.startswith("CONV_CAUCHY")]:
        c1.pop(k)
    if log:
        log(f"SU2 Stufe 1: {iters} Iterationen robuster Start (Barth-Jespersen)")
    su2.write_cfg(os.path.join(case, "case.cfg"), c1)
    rc = su2.run(case, threads=threads, log=on_line, stop=stop, on_history=on_row)
    if stop and stop():
        return None                                      # abort: evaluate the intermediate state of stage 1
    if rc != 0:
        raise RuntimeError(f"SU2 Fehlercode {rc} – Details in {os.path.join(case, 'su2.log')}")
    h = su2.read_csv(os.path.join(case, "history.csv"))
    os.replace(os.path.join(case, "history.csv"), os.path.join(case, "history_start.csv"))
    r0 = float(np.max(h["rms[P]"][:5])) if len(h["rms[P]"]) else 0.0
    c2 = dict(cfg, RESTART_SOL=True, READ_BINARY_RESTART=False, SOLUTION_FILENAME=cfg.get("RESTART_FILENAME",
              "restart.csv"), ITER=max(100, int(cfg["ITER"]) - len(h["rms[P]"])))
    if cfg.get("CONV_FIELD") == "REL_RMS_PRESSURE":
        # a relative criterion counts from the restart -> refer it absolutely to the start of stage 1
        c2.update({"CONV_FIELD": "RMS_PRESSURE", "CONV_RESIDUAL_MINVAL": r0 + float(cfg["CONV_RESIDUAL_MINVAL"])})
    if log:
        log("SU2 Stufe 2: genaue Rechnung (Venkatakrishnan) ab der Startlösung")
    return c2


def solve(study: Study, dom: FlowDomain, fmesh: FlowMesh, log=print, progress=None, stop=None,
          threads=None) -> FlowResult:
    """Computes the flow in the mesh folder (subfolder `solve`) and evaluates it. Solver: SU2, or OpenFOAM
    (add-on) when the study asks for it or for discharge into open space (openfoam.wanted)."""
    from . import openfoam
    if openfoam.wanted(study):
        return openfoam.solve(study, dom, fmesh, log=log, progress=progress, stop=stop)
    t0 = time.time()
    case = os.path.join(os.path.dirname(fmesh.su2), "solve")
    os.makedirs(case, exist_ok=True)
    for f in ("history.csv", "history_start.csv", "restart.csv", "result.json"):
        if os.path.exists(os.path.join(case, f)):
            os.remove(os.path.join(case, f))
    cfg, targets, info = make_config(study, dom, fmesh)
    cfg["MESH_FILENAME"] = os.path.relpath(fmesh.su2, case).replace("\\", "/")   # "\" = line continuation in SU2
    if log:
        log(f"SU2: {'turbulent (SST)' if info['turbulent'] else 'laminar'}, Re = {info['Re']:.4g}, "
            f"{grp(fmesh.n_nodes)} Knoten")
    on_line, cb = _progress_filter(log), _history_cb(progress)
    # aero: behind bluff bodies the steady computation often oscillates permanently (separation) – the residual
    # stalls, c_D fluctuates around a fixed mean, Cauchy never triggers. Then end as soon as the mean of
    # two consecutive windows (AVG_WIN iterations each) changes by less than 0.5 %.
    cds, auto = [], {"on": False}

    def on_row(r):
        if cb:
            cb(r)
        if study.kind == AERO and "CD" in r:
            cds.append(r["CD"])
            n = len(cds)
            if n >= 2 * AVG_WIN and n % 100 == 50:           # not during the restart output (every 100)
                a, b = np.mean(cds[-AVG_WIN:]), np.mean(cds[-2 * AVG_WIN:-AVG_WIN])
                if abs(a - b) <= AVG_TOL * abs(a):
                    auto["on"] = True

    def stop_any():
        return bool((stop and stop()) or auto["on"])
    if info["turbulent"] and int(cfg["ITER"]) > START_ITERS + 100:
        c2 = _start_stage(case, cfg, START_ITERS, log, stop, on_row, threads, on_line)
        cfg = c2 or cfg
    elif info["turbulent"]:                              # short computation: only the robust stage
        cfg = dict(cfg, SLOPE_LIMITER_FLOW="BARTH_JESPERSEN")
    if stop and stop():
        pass
    elif targets:
        su2.regulate_inflow(case, cfg, targets, threads=threads, log=on_line, stop=stop_any, on_history=on_row)
        if log:
            log(f"Volumenstrom geregelt: {', '.join(targets)}")
    else:
        su2.write_cfg(os.path.join(case, "case.cfg"), cfg)
        rc = su2.run(case, threads=threads, log=on_line, stop=stop_any, on_history=on_row)
        if rc != 0 and not stop_any():
            raise RuntimeError(f"SU2 Fehlercode {rc} – Details in {os.path.join(case, 'su2.log')}")
    res = FlowResult(study.kind, case, turbulent=info["turbulent"], U=info["U"], Re=info["Re"],
                     q_ref=info["q_ref"])
    res.stopped = bool(stop and stop())
    res.seconds = time.time() - t0
    if not os.path.exists(os.path.join(case, "history.csv")):
        raise RuntimeError("SU2 hat keine Ergebnisse geschrieben (siehe su2.log).")
    if auto["on"] and log:
        log(f"c_W eingeschwungen (Mittelwert über {AVG_WIN} Iterationen ändert sich < {100 * AVG_TOL:.1g} %) – Ende.")
    evaluate(res, study, dom, fmesh, cfg, averaged=auto["on"])
    res.save()
    return res


def _plane_pressure(P, p, c0, n, R, L=0.0):
    """Mean pressure of the nodes in a thin slice around the plane (c0 [mm], n) within radius R [mm].
    P in m. The slice thickness grows until enough nodes are inside."""
    c0, n = np.asarray(c0) * 1e-3, np.asarray(n, dtype=float)
    d = P - c0
    s = d @ n
    lat = np.linalg.norm(d - np.outer(s, n), axis=1)
    near = lat < 1.001 * R * 1e-3
    h = 0.01 * R * 1e-3
    for _ in range(8):
        sel = near & (np.abs(s) < h)
        if sel.sum() >= 30:
            return float(p[sel].mean())
        h *= 2
    return None


def evaluate(res: FlowResult, study: Study, dom: FlowDomain, fmesh: FlowMesh, cfg: dict, averaged=False,
             converged: bool | None = None, solver_log: str = "su2.log"):
    """Key figures from history.csv and restart.csv. averaged: c_D statistically settled (forces averaged)."""
    h = su2.read_csv(os.path.join(res.case_dir, "history.csv"))
    hs = os.path.join(res.case_dir, "history_start.csv")
    if os.path.exists(hs):                               # prepend the SST start stage
        h0 = su2.read_csv(hs)
        h = {k: np.concatenate([h0[k], v]) if k in h0 else v for k, v in h.items()}
        h["Inner_Iter"] = np.arange(len(h["Inner_Iter"]))
    res.iterations = int(len(h["Inner_Iter"]))
    res.history = {"iter": h["Inner_Iter"].tolist(), "rms_p": h["rms[P]"].tolist()}
    if "CD" in h:
        res.history["cd"] = h["CD"].tolist()
    if converged is None:
        log_txt = open(os.path.join(res.case_dir, solver_log), encoding="utf-8", errors="replace").read()
        converged = "All convergence criteria satisfied" in log_txt
    res.converged = averaged or converged
    if not res.converged and not res.stopped:
        res.warnings.append(f"Nach {res.iterations} Iterationen nicht konvergiert – Ergebnis unsicher. "
                            "Mehr Iterationen oder feineres Netz.")
    if not math.isfinite(float(h["rms[P]"][-1])):
        raise RuntimeError("SU2 ist divergiert (Residuen unendlich). Netz feiner wählen oder Geschwindigkeit prüfen.")
    rho = study.flow.fluid.rho
    res.rho = rho
    rp = os.path.join(res.case_dir, "restart.csv")
    rs = None
    if os.path.exists(rp):
        try:
            rs = su2.read_csv(rp)
            if len(rs["PointID"]) != fmesh.n_nodes:          # half-written on abort
                rs = None
        except Exception:
            rs = None
    if rs is None and not res.stopped:
        raise RuntimeError("SU2 hat kein Strömungsfeld geschrieben (siehe su2.log).")
    if rs is not None:
        order = np.argsort(rs["PointID"].astype(np.int64))
        vel = np.c_[rs["Velocity_x"], rs["Velocity_y"], rs["Velocity_z"]][order]
        p = rs["Pressure"][order]
        res.v_max = float(np.linalg.norm(vel, axis=1).max())
    else:
        res.warnings.append("Abgebrochen vor dem ersten Zwischenstand – Feldwerte fehlen.")
    if rs is not None:
        try:                                             # y⁺ at the wall from the first prism layer
            from . import fields
            z = np.load(os.path.join(os.path.dirname(fmesh.su2), "mesh_view.npz"))
            if "tri_wall" in z and "prisms" in z:
                _, yp = fields.wall_shear(z["X"].astype(float) * 1e-3, vel, np.unique(z["tri_wall"]),
                                          z["prisms"].astype(np.int64), study.flow.fluid.mu, rho)
                yp = yp[np.isfinite(yp)]
                if len(yp):
                    res.y_plus = [float(yp.mean()), float(yp.max())]
        except Exception:                                # display value, must not stop the evaluation
            pass
    if study.kind == AERO:
        res.ref_area = float(cfg["REF_AREA"])
        n = len(h["CFx"])
        win = min(AVG_WIN, n) if averaged else (max(50, n // 5) if (not res.converged and n >= 200) else 1)
        cf = np.array([h[k][-win:].mean() for k in ("CFx", "CFy", "CFz")], dtype=float)
        if win > 1:                                      # oscillates (separation): mean and fluctuation
            cd_t = h["CFx" if dom.flow_axis == 0 else ("CFy" if dom.flow_axis == 1 else "CFz")][-win:]
            band = 50 * (cd_t.max() - cd_t.min()) / max(abs(cd_t.mean()), 1e-12)
            res.averaged = win
            res.cd_band = band
            if not averaged:
                res.warnings.append(f"Kräfte gemittelt über die letzten {win} Iterationen; c_W schwankt dort um "
                                    f"±{band:.1f} % (Ablösung/Wirbel – stationäre Rechnung kommt nicht zur Ruhe).")
        F = cf * res.q_ref * res.ref_area
        ax, sg = dom.flow_axis, dom.flow_sign
        up = 2 if ax != 2 else 0                         # lift towards +Z (for flow in Z: +X)
        side = 3 - ax - up
        res.forces = {"Fx": float(F[0]), "Fy": float(F[1]), "Fz": float(F[2]),
                      "drag": float(sg * F[ax]), "lift": float(F[up]), "side": float(F[side]),
                      "cd": float(sg * cf[ax]), "cl": float(cf[up]), "cs": float(cf[side])}
        return
    if rs is None:
        return
    mk = su2.read_markers(os.path.join(res.case_dir, cfg["MESH_FILENAME"]))
    P = np.c_[rs["x"], rs["y"], rs["z"]][order]
    pin, pout = [], []
    for g in mk:
        if not (g.startswith("inlet_") or g.startswith("outlet_")):
            continue
        T = mk[g]
        n = 0.5 * np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
        a = np.linalg.norm(n, axis=1)
        A = float(a.sum())
        pm = float((p[T].mean(axis=1) * a).sum() / A)
        v2 = (np.linalg.norm(vel[T], axis=2) ** 2).mean(axis=1)
        q = su2.flow_rate(rs, T)
        ptot = float(((p[T].mean(axis=1) + 0.5 * rho * v2) * a).sum() / A)
        kind = "inlet" if g.startswith("inlet") else "outlet"
        pl = (getattr(dom, "outlet_planes", None) or {}).get(g)
        if pl:
            # outlet extended (domain._extend_outlets): measure the static pressure at the part opening so that the
            # friction of the extension does not count in the pressure loss. Dynamic share as at the end (same
            # cross-section, same flow rate).
            pp = [_plane_pressure(P, p, *e) for e in pl]
            pp = [x for x in pp if x is not None]
            if pp:
                p_open = float(np.mean(pp))
                ptot, pm = ptot - pm + p_open, p_open
        res.openings[g] = {"kind": kind, "area": A, "Q": q, "p": pm, "p_tot": ptot, "v": q / A if A else 0.0}
        (pin if kind == "inlet" else pout).append((A, pm, ptot))
    if pin and pout:
        def avg(lst, k):
            return sum(x[0] * x[k] for x in lst) / sum(x[0] for x in lst)
        res.dp = avg(pin, 1) - avg(pout, 1)
        res.dp_total = avg(pin, 2) - avg(pout, 2)
        qi = sum(o["Q"] for o in res.openings.values() if o["kind"] == "inlet")
        qo = sum(o["Q"] for o in res.openings.values() if o["kind"] == "outlet")
        res.mass_error = abs(qo - qi) / qi if qi > 0 else 0.0
