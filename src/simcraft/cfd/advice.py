"""Empfehlungen für Strömungsstudien: aus Geometrie (Gebiet, Spaltweiten, Körper), Einstellungen, Netz und Ergebnis.

recommend() liefert eine Liste Advice (Stufe, Titel, Text, optional Einstellungen zum Übernehmen). Die Oberfläche
zeigt sie in der Karte „Strömung“; „Übernehmen“ setzt alle vorgeschlagenen Werte (apply). GENERAL sind allgemeine
Regeln, die immer gelten. Reihenfolge: Warnungen zuerst.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..model import Study, AERO, FLUID_DOMAINS, FLOW_MESH_LEVELS, TURB_MODELS

LEVEL_ORDER = {"warn": 0, "tip": 1, "info": 2, "ok": 3}
LAM_LIMIT = {AERO: 1000, "fluid": 2300}
SETTING_NAMES = {"free_outlet": "Austritt ins Freie", "turbulence": "Strömungsart", "iterations": "Iterationen",
                 "mesh_level": "Netz", "layers": "Wandschichten", "v_wall": "Schicht-Bezugsgeschwindigkeit",
                 "domain": "Fluidraum"}
NEXT_LEVEL = {"coarse": "medium", "medium": "fine"}

GENERAL = [
    "Erst „grob“ rechnen (Minuten), dann „mittel“. Ändern sich Druckverlust oder c_W um mehr als etwa 3 %, "
    "zusätzlich „fein“ rechnen – das Ergebnis ist erst netzunabhängig, wenn es sich kaum noch ändert.",
    "Einlass als Volumenstrom oder Massenstrom angeben: SimCraft regelt dann genau auf diesen Durchfluss.",
    "Düsen und Sprinkler: „Austritt ins Freie“ einschalten und nur den Einlass anklicken. Der Strahl tritt in einen "
    "Umgebungsraum aus – auch aus Schlitzen auf gekrümmten Flächen.",
    "Durchströmung mit Auslass: SimCraft verlängert jeden Auslass um 5 Durchmesser, damit Wirbel hinter Bögen und "
    "Verengungen nicht am Rand stehen. Gemessen wird trotzdem an der Bauteil-Öffnung.",
    "Baugruppen: Teile müssen sich berühren oder überlappen. Spalte unter etwa 0,1 mm zwischen den Teilen kosten viele "
    "Zellen und tragen praktisch keinen Durchfluss – im CAD besser schließen.",
    "Turbulent immer mit Wandschichten (y⁺ ≈ 1). Nach der ersten Rechnung zeigt die Bewertung y⁺; liegt es über 5, "
    "die Empfehlung übernehmen und neu vernetzen.",
    "Gase über Mach 0,3 (≈ 100 m/s Luft) verhalten sich kompressibel – SimCraft rechnet inkompressibel und wird dort "
    "ungenau.",
]


@dataclass
class Advice:
    level: str                       # warn | tip | info | ok
    title: str
    text: str
    apply: dict = field(default_factory=dict)        # FlowSettings-Feld -> Wert

    def describe_apply(self) -> str:
        parts = []
        for k, v in self.apply.items():
            if k == "mesh_level":
                v = FLOW_MESH_LEVELS.get(v, v)
            elif k == "turbulence":
                v = TURB_MODELS.get(v, v)
            elif k == "domain":
                v = FLUID_DOMAINS.get(v, v)
            elif isinstance(v, bool):
                v = "ein" if v else "aus"
            elif k == "v_wall":
                v = f"{_g(v)} m/s"
            parts.append(f"{SETTING_NAMES.get(k, k)} → {v}")
        return ", ".join(parts)


def _g(x: float) -> str:
    return f"{x:.3g}".replace(".", ",") if abs(x) < 1e4 else f"{x:,.0f}".replace(",", ".")


def _round_iters(n: float) -> int:
    return int(math.ceil(n / 500.0) * 500)


def recommended_iterations(turbulent: bool, free_jet: bool) -> int:
    if not turbulent:
        return 800
    return 3000 if free_jet else 2000


def flow_gaps(dom) -> tuple[float, float]:
    """(engster Strömungsspalt, engster Passungsspalt zwischen Teilen) [mm]; 0 wenn keiner."""
    gaps = getattr(dom, "face_gaps", None) or {}
    between = getattr(dom, "gap_between", None) or {}
    quiet = set(getattr(dom, "quiet_faces", None) or ())
    flow = [g for f, g in gaps.items() if f not in between and f not in quiet]
    fit = [gaps[f] for f in between if f in gaps]
    return (min(flow) if flow else 0.0), (min(fit) if fit else 0.0)


def recommend(study: Study, dom=None, fmesh=None, res=None, n_bodies: int = 1) -> list[Advice]:
    """Empfehlungen zum aktuellen Stand (dom/fmesh/res dürfen fehlen)."""
    if not study.is_flow:
        return []
    from .mesh import flow_reference, opening_velocities, gap_size, mesh_sizes, is_turbulent
    fs, fl = study.flow, study.flow.fluid
    out: list[Advice] = []
    fluid = study.kind != AERO
    inlets = [b for b in study.bcs if b.enabled and b.kind == "inlet"]
    outlets = [b for b in study.bcs if b.enabled and b.kind == "outlet"]

    # ---------------------------------------------------------------- Aufbau
    if fluid:
        if not inlets:
            out.append(Advice("warn", "Einlass fehlt", "Randbedingung „Einlass“ anlegen und die ebene Stirnfläche "
                              "rund um die Zulauföffnung anklicken (z. B. Ringfläche am Anschluss)."))
        if not outlets and not fs.free_outlet and fs.domain == "cavity":
            out.append(Advice("tip", "Kein Auslass gewählt", "Spritzt das Bauteil ins Freie (Düse, Sprinkler)? Dann "
                              "„Austritt ins Freie“ einschalten – SimCraft legt einen Umgebungsraum um das Bauteil, "
                              "der Strahl tritt dort aus. Sonst eine Auslassfläche festlegen.", {"free_outlet": True}))
        if fs.free_outlet and fs.domain == "solid":
            out.append(Advice("warn", "Austritt ins Freie", "Geht nur mit Fluidraum „Hohlraum im Bauteil“.",
                              {"domain": "cavity"}))
        if fs.free_outlet and outlets:
            out.append(Advice("info", "Auslassflächen ungenutzt", "Bei „Austritt ins Freie“ ist der Umgebungsraum der "
                              "Auslass – gewählte Auslassflächen werden nicht verwendet."))
    nb = max(n_bodies, getattr(dom, "n_bodies", 1) if dom is not None else 1)
    if nb > 1:
        out.append(Advice("info", f"Baugruppe aus {nb} Körpern", "Die Körper werden zu einem Festkörper vereinigt; "
                          "Berührflächen gelten als dicht, eingeschlossene Taschen werden verworfen."))

    # ---------------------------------------------------------------- Kennzahlen aus dem Gebiet
    ref = flow_reference(study, dom)
    turb = None
    if ref:
        U, L = ref
        Re = U * L / fl.nu if fl.nu else 0.0
        turb = is_turbulent(study, Re)
        lim = LAM_LIMIT[AERO] if not fluid else LAM_LIMIT["fluid"]
        vel = opening_velocities(study, dom) if fluid else {}
        v_hi = max([U] + list(vel.values()))
        if res is not None and res.v_max > v_hi:
            v_hi = res.v_max
        if fs.turbulence == "laminar" and Re >= lim:
            out.append(Advice("warn", "Strömung ist turbulent", f"Re = {_g(Re)} am Einlass (Grenze {lim}) – "
                              "laminar gerechnet wird der Druckverlust deutlich zu klein.", {"turbulence": "auto"}))
        elif fluid and fs.turbulence == "auto" and Re < lim:
            n_fast = None
            if vel:
                g = max(vel, key=vel.get)
                A = dom.areas.get(g, 0.0) * 1e-6
                if A > 0:
                    n_fast = vel[g] * (4 * A / math.pi) ** 0.5 / fl.nu
            if res is not None and getattr(dom, "free_outlet", False):
                gflow = flow_gaps(dom)[0]
                if gflow > 0:
                    n_fast = max(n_fast or 0.0, res.v_max * gflow / 1000 / fl.nu)
            if n_fast and n_fast >= lim:
                out.append(Advice("tip", "Strahl turbulent", f"Am Einlass laminar (Re = {_g(Re)}), in der Engstelle "
                                  f"aber Re ≈ {_g(n_fast)} – turbulent rechnen.", {"turbulence": "sst"}))
                turb = True
        if fl.gas and fl.c_sound:
            Ma = v_hi / fl.c_sound
            if Ma > 0.3:
                out.append(Advice("warn", f"Mach {_g(Ma)}", f"Größte Geschwindigkeit ≈ {_g(v_hi)} m/s – über Mach 0,3 "
                                  "ist das Gas kompressibel, die inkompressible Rechnung wird ungenau (Druck, Dichte)."))
        elif not fl.gas and res is not None and 0.5 * fl.rho * res.v_max ** 2 > 1e5:
            out.append(Advice("info", "Kavitation möglich", f"Staudruck an der schnellsten Stelle "
                              f"{_g(0.5 * fl.rho * res.v_max ** 2 / 1e5)} bar. Fällt der statische Druck dort unter den "
                              "Dampfdruck, bilden sich Dampfblasen – das bildet die Rechnung nicht ab."))
        if fluid and vel:
            g = max(vel, key=vel.get)
            if vel[g] > 1.5 * U and g.startswith("outlet"):
                out.append(Advice("info", "Verengung zum Auslass", f"Am Auslass ≈ {_g(vel[g])} m/s, am Einlass "
                                  f"{_g(U)} m/s. Wandschichten werden für die höhere Geschwindigkeit ausgelegt; "
                                  "Verlustbeiwert zusätzlich auf die engste Öffnung bezogen."))
                A_in = sum(a for k, a in dom.areas.items() if k.startswith("inlet"))
                A_out = sum(a for k, a in dom.areas.items() if k.startswith("outlet") and k != "outlet_free")
                if not fs.free_outlet and A_out > 0 and A_in / A_out > 4:
                    out.append(Advice("tip", "Strahl ins Freie?", "Starke Verengung zum Auslass (Düse). Tritt der "
                                      "Strahl ins Freie aus, bildet „Austritt ins Freie“ ihn ab; der Druckrand am "
                                      "Düsenmund ist nur eine Näherung.", {"free_outlet": True}))
        if turb and not fs.layers:
            out.append(Advice("warn", "Wandschichten aus", "Turbulent ohne Wandschichten ist die Wandreibung "
                              "ungenau – Wandschichten einschalten.", {"layers": True}))
        if turb is not None:
            rec = recommended_iterations(turb, bool(getattr(dom, "free_outlet", False) or fs.free_outlet))
            if fs.iterations < rec:
                out.append(Advice("tip", "Iterationen", f"{'Turbulent' if turb else 'Laminar'}"
                                  f"{', Strahl ins Freie' if fs.free_outlet else ''}: mindestens {rec} Iterationen "
                                  f"vorsehen (eingestellt {fs.iterations}). Konvergiert die Rechnung früher, hört "
                                  "sie von selbst auf.", {"iterations": rec}))

    # ---------------------------------------------------------------- Spalte, Netz
    if fluid and dom is not None and getattr(dom, "face_gaps", None):
        g_flow, g_fit = flow_gaps(dom)
        h_wall = mesh_sizes(dom, fs.mesh_level)[0]
        if g_flow > 0:
            h = max(gap_size(g_flow, fs.mesh_level), h_wall / 16)
            cells = g_flow / h
            txt = (f"Engste Stelle im Strömungsweg {_g(g_flow)} mm. Das Netz wird dort auf {_g(h)} mm verfeinert "
                   f"(≈ {cells:.0f} Zellen über dem Spalt, Netz „{FLOW_MESH_LEVELS[fs.mesh_level]}“).")
            if cells < 5 and fs.mesh_level in NEXT_LEVEL:
                out.append(Advice("tip", "Engstelle grob aufgelöst", txt + " Für verlässliche Werte feiner vernetzen.",
                                  {"mesh_level": NEXT_LEVEL[fs.mesh_level]}))
            else:
                out.append(Advice("info", "Engstelle", txt))
        if g_fit > 0:
            pairs = sorted({tuple(sorted(v)) for v in dom.gap_between.values()})
            who = ", ".join(f"Körper {a} und {b}" for a, b in pairs[:3])
            out.append(Advice("info", "Passungsspalt zwischen Teilen", f"{_g(g_fit)} mm zwischen {who}. Er wird mit "
                              "etwa einer Zelle vernetzt und kostet Zellen; Durchfluss dort ist vernachlässigbar. Ist "
                              "er nicht gewollt, im CAD schließen (Teile überlappen lassen)."))
    if fmesh is not None and fmesh.n_cells > 1_500_000:
        out.append(Advice("tip", "Großes Netz", f"{fmesh.n_cells / 1e6:.1f} Mio. Zellen – die Rechnung dauert lange. "
                          "Zum Ausprobieren erst „grob“ rechnen.", {"mesh_level": "coarse"}
                          if fs.mesh_level != "coarse" else {}))

    # ---------------------------------------------------------------- Ergebnis
    if res is not None and not res.stopped:
        if not res.converged:
            out.append(Advice("tip", "Nicht konvergiert", f"Nach {res.iterations} Iterationen noch nicht "
                              "auskonvergiert – mehr Iterationen.", {"iterations": max(fs.iterations,
                                                                                       _round_iters(1.5 * res.iterations))}))
        if res.turbulent and res.y_plus and res.y_plus[1] > 5:
            vw = float(f"{res.v_max:.3g}")
            out.append(Advice("tip", "Wandschichten zu dick", f"y⁺ bis {_g(res.y_plus[1])} (Ziel ≈ 1). Die Schichten "
                              f"neu für die größte Geschwindigkeit {_g(res.v_max)} m/s auslegen und neu vernetzen.",
                              {"v_wall": vw, "layers": True}))
        if fluid and res.mass_error > 0.02:
            out.append(Advice("tip", "Massenbilanz", f"Zu- und Abfluss weichen um {100 * res.mass_error:.1f} % ab – "
                              "Netz feiner wählen.", {"mesh_level": NEXT_LEVEL.get(fs.mesh_level, "fine")}))
        if res.converged and (not res.turbulent or not res.y_plus or res.y_plus[1] <= 5) and \
                (not fluid or res.mass_error <= 0.02):
            out.append(Advice("ok", "Rechnung plausibel", "Konvergiert, Massenbilanz und Wandauflösung in Ordnung. "
                              "Zur Absicherung eine Netzstufe feiner vergleichen."))
    out.sort(key=lambda a: LEVEL_ORDER[a.level])
    return out


def merged_apply(advices: list[Advice]) -> dict:
    """Alle Übernahme-Werte (spätere/wichtigere gewinnen nicht – erste Nennung je Feld, Warnungen stehen vorn)."""
    out: dict = {}
    for a in advices:
        for k, v in a.apply.items():
            out.setdefault(k, v)
    return out


def apply(study: Study, advices: list[Advice]) -> list[str]:
    """Setzt die vorgeschlagenen Werte; Rückgabe: Beschreibung der Änderungen."""
    done = []
    for k, v in merged_apply(advices).items():
        if getattr(study.flow, k) != v:
            setattr(study.flow, k, v)
            done.append(Advice("", "", "", {k: v}).describe_apply())
    return done
