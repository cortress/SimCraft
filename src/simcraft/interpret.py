"""Bewertung der Ergebnisse in Klartext: bricht das Teil, reicht die Reserve,
ist es ueberdimensioniert? Wird in der Oberflaeche und im PDF-Bericht verwendet.

Die Grenzen sind uebliche Faustwerte fuer statische Lasten, keine Norm-Nachweise.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .i18n import grp, num
from .model import STATIC, MODAL, THERMAL

# Stufen, von gut nach schlecht sortiert; Farbe fuer Oberflaeche/Bericht
LEVELS = {
    "over": ("Überdimensioniert", "#5AA9FF"),
    "ok": ("Sicher", "#7BD65A"),
    "warn": ("Knapp", "#FFB648"),
    "crit": ("Versagen", "#FF5F4F"),
    "info": ("Hinweis", "#AEB6C2"),
}
_RANK = {"info": 0, "over": 1, "ok": 2, "warn": 3, "crit": 4}

# Dauergebrauchstemperatur (°C) - grobe Richtwerte; darueber erweicht bzw. kriecht der Werkstoff
SERVICE_TEMP = {
    "PLA": 50, "PLA-CF": 55, "PETG": 65, "PETG-CF": 70, "ASA": 85, "ABS": 80,
    "PA6": 80, "POM": 95, "Aluminium": 150, "Kupfer": 200, "Messing": 200,
    "Baustahl": 350, "Vergütungsstahl": 350, "Edelstahl": 450, "Grauguss": 350,
    "Sphäroguss": 350, "Titan": 400,
}


@dataclass
class Finding:
    level: str          # crit / warn / ok / over / info
    title: str
    text: str


@dataclass
class Assessment:
    level: str
    headline: str
    conclusion: str                         # Fazit, 2-4 Saetze
    findings: list[Finding] = field(default_factory=list)
    load_factor: float | None = None        # Versagen bei x-facher Last

    @property
    def color(self) -> str:
        return LEVELS[self.level][1]

    @property
    def badge(self) -> str:
        return LEVELS[self.level][0]


def _material_kind(m) -> str:
    n = m.name
    if m.printed:
        return "printed"
    if n.startswith(("PA6", "POM")):
        return "plastic"
    if "Grauguss" in n:
        return "brittle"
    return "ductile"


def required_sf(m) -> float:
    """Uebliche Mindestsicherheit gegen Fliessen/Bruch bei statischer Last."""
    return {"ductile": 1.5, "plastic": 2.0, "brittle": 2.5, "printed": 2.5}[_material_kind(m)]


def service_temp(m) -> float | None:
    for k, t in sorted(SERVICE_TEMP.items(), key=lambda kv: -len(kv[0])):   # laengster Treffer zuerst
        if m.name.startswith(k):
            return t
    return None


def _fmt(x: float) -> str:
    return num(x)


# ------------------------------------------------------------------ Statik
def _static(res, study, diag, bc_nodes) -> Assessment:
    F: list[Finding] = []
    mesh = res.mesh
    mats = {v: study.material_for(v) for v in np.unique(mesh.tet_volume)}
    any_printed = any(m.printed for m in mats.values())
    sf_key = "Sicherheitsfaktor gesamt" if "Sicherheitsfaktor gesamt" in res.fields else "Sicherheitsfaktor"
    sf = res.fields[sf_key]
    # Mindestsicherheit am Knoten: strengster Werkstoff der angrenzenden Koerper
    req_node = np.zeros(mesh.n_nodes)
    for v, m in mats.items():
        nodes = np.unique(mesh.tets[mesh.tet_volume == v])
        req_node[nodes] = np.maximum(req_node[nodes], required_sf(m))
    req_node[req_node == 0] = 1.5
    ratio = sf / req_node                       # >= 1: Mindestsicherheit eingehalten
    out = peak_outliers(mesh, sf)
    keep = np.ones(len(sf), dtype=bool)
    keep[out] = False
    i = int(np.flatnonzero(keep)[np.argmin(sf[keep])])
    sf_min, req = float(sf[i]), float(req_node[i])
    m_crit = next((m for v, m in mats.items() if i in set(mesh.tets[mesh.tet_volume == v].ravel())),
                  study.default_material)
    kind = _material_kind(m_crit)
    vm = res.fields["Von-Mises-Spannung"]
    vm_max = float(vm[keep].max())
    u_max = float(res.fields["Verschiebung |u|"].max())

    # --- Festigkeit Bauteil
    layer_first = "Layer" in res.summary.get("Versagt zuerst", "")
    nl = bool(getattr(res, "nonlinear", False))
    fail = getattr(res, "fail", None)
    lam_fail = fail["lam"] if (nl and fail) else sf_min      # linear: Last ~ 1/SF; nichtlinear: berechnet
    if sf_min < 1:
        what = ("bricht das Teil voraussichtlich" if kind in ("printed", "brittle") else
                "verformt sich das Teil bleibend (Fließen); bei weiterer Steigerung droht Bruch")
        if layer_first:
            what = "reißen die Layer voraussichtlich auseinander (Delamination)"
        F.append(Finding("crit", "Festigkeit nicht ausreichend",
                         f"Kleinster Sicherheitsfaktor {_fmt(sf_min)} (gefordert ≥ {_fmt(req)} für {m_crit.name}). "
                         f"Unter der simulierten Last {what}. Rechnerisch tritt das Versagen schon bei etwa "
                         f"{lam_fail * 100:.0f} % der Last ein."))
    elif sf_min < req:
        F.append(Finding("warn", "Zu wenig Reserve",
                         f"Kleinster Sicherheitsfaktor {_fmt(sf_min)}. Das Teil hält die Last rechnerisch, "
                         f"aber für {m_crit.name} sind mindestens {_fmt(req)} üblich, um Streuung im Werkstoff, "
                         "Fertigungsfehler und Lastspitzen abzudecken."))
    elif sf_min < 4 * req:
        F.append(Finding("ok", "Festigkeit ausreichend",
                         f"Kleinster Sicherheitsfaktor {_fmt(sf_min)} (gefordert ≥ {_fmt(req)}). "
                         f"Versagen erst bei etwa der {_fmt(sf_min)}-fachen Last."))
    else:
        F.append(Finding("over", "Deutlich überdimensioniert",
                         f"Selbst die höchstbelastete Stelle hat Sicherheitsfaktor {_fmt(sf_min)} – mehr als das "
                         f"Vierfache der üblichen {_fmt(req)}. Wandstärken oder Querschnitte lassen sich "
                         "voraussichtlich verringern, sofern die Steifigkeit nicht maßgebend ist."))
    # wenig ausgelastetes Material (nur sinnvoll, wenn das Teil nicht versagt)
    if sf_min >= req:
        idle = float((ratio > 6).mean())
        if idle > 0.6:
            F.append(Finding("over", "Viel Material kaum belastet",
                             f"An rund {idle * 100:.0f} % der Netzknoten liegt die Sicherheit über dem Sechsfachen "
                             "des Nötigen. Dort kann Material eingespart werden (Taschen, Rippen statt Vollmaterial, "
                             "beim 3D-Druck weniger Füllung)."))
    # Temperaturlast: Werkstoffwerte gelten nur unterhalb der Gebrauchstemperatur
    t_hi = getattr(res, "t_max", None)
    if t_hi is not None:
        for v, m in mats.items():
            lim = service_temp(m)
            if lim is None:
                continue
            who = f"Körper {v} ({m.name})" if len(mats) > 1 else m.name
            soft = m.printed or _material_kind(m) == "plastic"
            if t_hi > lim:
                F.append(Finding("crit", "Werkstoff zu heiß",
                                 f"Die Temperaturlast erreicht {_fmt(t_hi)} °C, {who} ist nur bis etwa {lim} °C "
                                 "einsetzbar. " + ("Der Kunststoff erweicht: Steifigkeit und Festigkeit fallen stark ab, "
                                                   "die Rechnung mit Raumtemperatur-Werten ist dann zu optimistisch."
                                                   if soft else "Festigkeit und Steifigkeit sinken deutlich.")))
            elif soft and t_hi > 0.85 * lim:
                F.append(Finding("warn", "Nahe der Temperaturgrenze",
                                 f"{_fmt(t_hi)} °C bei {who} (Grenze etwa {lim} °C). Kunststoffe werden schon vorher "
                                 "merklich weicher; Verformungen sind dann größer als berechnet."))
    if len(out):
        j = int(out[0])
        v_pk, sf_pk, jump = grp(float(vm[j])), _fmt(float(sf[j])), _fmt(PEAK_JUMP)
        if len(out) == 1:
            txt = (f"An einem Netzknoten springt die Spannung auf bis zu {v_pk} MPa (Sicherheitsfaktor {sf_pk}), mehr "
                   f"als das {jump}-Fache der Nachbarknoten. Echte Spannungen steigen nicht so sprunghaft an; meist "
                   "ist es ein verzerrtes Element oder eine scharfe Kante. Die Bewertung nutzt den Wert ohne diese "
                   "Knoten. Die Stelle mit feinerem Netz nachrechnen; bleibt die Spitze, ist sie echt.")
        else:
            txt = (f"An {len(out)} Netzknoten springt die Spannung auf bis zu {v_pk} MPa (Sicherheitsfaktor {sf_pk}), "
                   f"mehr als das {jump}-Fache der Nachbarknoten. Echte Spannungen steigen nicht so sprunghaft an; "
                   "meist ist es ein verzerrtes Element oder eine scharfe Kante. Die Bewertung nutzt den Wert ohne "
                   "diese Knoten. Die Stelle mit feinerem Netz nachrechnen; bleibt die Spitze, ist sie echt.")
        F.append(Finding("warn", "Einzelne Spannungsspitze", txt))
    # Spannungsspitze an Lasteinleitung/Einspannung -> Singularitaet moeglich
    hot = [name for name, nodes in bc_nodes.items() if i in nodes]
    if hot and sf_min < 4 * req:
        F.append(Finding("info", "Spitze an einer Randbedingung",
                         f"Der kleinste Sicherheitsfaktor liegt direkt an „{hot[0]}“. An Einspannkanten und "
                         "punktförmigen Lasten überschätzt die FEM die Spannung oft (Singularität): Feineres Netz "
                         "erhöht den Wert dort immer weiter. Aussagekräftig ist die Spannung etwas daneben."))
    # Layer
    if any_printed and "Min. SF Layerhaftung" in res.summary:
        rec = res.summary.get("Empfehlung")
        txt = f"Maßgebend ist {res.summary.get('Versagt zuerst', '–')}."
        if rec:
            txt += f" {rec} – das kann die Haltbarkeit deutlich erhöhen."
        F.append(Finding("info", "3D-Druck", txt))
    # --- Verformung
    rel = u_max / max(diag, 1e-12)
    if rel > 0.02 and nl:
        F.append(Finding("warn", "Große Verformung",
                         f"Maximal {_fmt(u_max)} mm, das sind {rel * 100:.1f} % der Bauteilgröße (mit großer "
                         "Verformung gerechnet). Das Teil ist für die Last sehr weich."))
    elif rel > 0.02:
        F.append(Finding("warn", "Große Verformung",
                         f"Maximal {_fmt(u_max)} mm, das sind {rel * 100:.1f} % der Bauteilgröße. Die lineare "
                         "Rechnung ist dann nur noch eine Näherung; das Teil ist für die Last sehr weich. Genauer: "
                         "in der Studie „Große Verformung“ einschalten."))
    elif rel > 0.005:
        F.append(Finding("info", "Sichtbare Verformung",
                         f"Maximal {_fmt(u_max)} mm ({rel * 100:.2f} % der Bauteilgröße). Prüfen, ob Passungen "
                         "oder Funktion das zulassen."))
    else:
        F.append(Finding("ok", "Verformung gering", f"Maximal {_fmt(u_max)} mm ({rel * 100:.2f} % der Bauteilgröße)."))
    # --- Verbindungen
    for c in res.connectors:
        nm, s = c["name"].split(" (")[0], c["sf"]
        typ = "Schraube" if c["type"] == "bolt" else "Schweißnaht"
        if s < 1:
            F.append(Finding("crit", f"{nm} versagt",
                             f"{typ} mit Sicherheitsfaktor {_fmt(s)}: "
                             + ("größere Schraube oder höhere Festigkeitsklasse wählen."
                                if c["type"] == "bolt" else "a-Maß oder Nahtlänge erhöhen.")))
        elif s < 1.5:
            F.append(Finding("warn", f"{nm} knapp", f"{typ} mit Sicherheitsfaktor {_fmt(s)} (üblich ≥ 1,5)."))
        elif s > 8:
            F.append(Finding("over", f"{nm} sehr stark", f"{typ} mit Sicherheitsfaktor {_fmt(s)} – "
                             + ("eine kleinere Schraube würde reichen." if c["type"] == "bolt"
                                else "eine kleinere Naht würde reichen.")))
        else:
            F.append(Finding("ok", f"{nm} hält", f"{typ} mit Sicherheitsfaktor {_fmt(s)}."))
    if len(mats) > 1 or len(np.unique(mesh.tet_volume)) > 1:
        F.append(Finding("info", "Mehrere Körper",
                         "Sich berührende Körper sind fest miteinander verbunden (kein Kontakt, keine Reibung)."))

    # --- Gesamturteil
    worst = max((f for f in F if f.level != "info"), key=lambda f: _RANK[f.level])
    lvl = worst.level
    # "Verformung gering" (ok) soll ein reines Ueberdimensioniert-Urteil nicht verdecken
    strength = [f.level for f in F if f.level in ("ok", "over") and not f.title.startswith("Verformung")]
    if lvl == "ok" and strength and all(s == "over" for s in strength):
        lvl = "over"
    cons = [c["sf"] for c in res.connectors]
    lf = min([lam_fail] + cons)
    head = {"crit": "Bruchgefährdet" if kind in ("printed", "brittle") or layer_first else "Versagen zu erwarten",
            "warn": "Hält, aber knapp", "ok": "Sicher", "over": "Sicher, deutlich überdimensioniert"}[lvl]
    if lvl == "crit":
        weak = [c["name"].split(" (")[0] for c in res.connectors if c["sf"] < 1]
        who = ("das Bauteil selbst" if sf_min < 1 else "") + \
              (" sowie " if sf_min < 1 and weak else "") + ", ".join(weak)
        c = (f"Die simulierte Last wird nicht gehalten – es versagt {who}. Versagen ist schon bei etwa "
             f"{lf * 100:.0f} % der Last zu erwarten. Querschnitte an der rot markierten Stelle vergrößern, "
             "Last verringern oder einen festeren Werkstoff wählen.")
    elif lvl == "warn":
        c = (f"Rechnerisch hält das Bauteil (kleinster Sicherheitsfaktor {_fmt(lf)}), die übliche Reserve wird "
             "aber nicht erreicht. Für den Dauereinsatz die kritische Stelle verstärken.")
    elif lvl == "ok":
        c = (f"Das Bauteil trägt die Last mit ausreichender Reserve (kleinster Sicherheitsfaktor {_fmt(lf)}). "
             f"Die Verformung beträgt maximal {_fmt(u_max)} mm.")
    else:
        c = (f"Das Bauteil ist für diese Last deutlich stärker als nötig (kleinster Sicherheitsfaktor {_fmt(lf)}). "
             "Gewicht und Material lassen sich voraussichtlich einsparen, solange Steifigkeit und andere "
             "Lastfälle das zulassen.")
    c += f" Höchste Vergleichsspannung {_fmt(vm_max)} MPa."
    return Assessment(lvl, head, c, F, load_factor=lf)


# ------------------------------------------------------------------- Ausreißer
PEAK_JUMP = 1.5         # Knoten so viel kritischer als alle Nachbarn: physikalisch unplausibel
PEAK_MAX = 10           # höchstens so viele Ausreißer; mehr ist ein echtes Spannungsfeld


def peak_outliers(mesh, sf) -> np.ndarray:
    """Einzelne Knoten, deren Sicherheitsfaktor um mehr als PEAK_JUMP unter allen Nachbarn liegt.

    Echte Kerbspannungen steigen über mehrere Knoten an; ein Sprung an einem einzelnen Knoten kommt von
    verzerrten Elementen oder Singularitäten. Werden nicht gestrichen, sondern in der Bewertung gemeldet."""
    sf = np.asarray(sf, dtype=float)
    out: list[int] = []
    for c in np.argsort(sf)[:PEAK_MAX + 1]:
        nb = np.unique(mesh.tets[(mesh.tets == c).any(axis=1)])
        nb = nb[(nb != c) & ~np.isin(nb, out)]
        if not len(nb) or sf[nb].min() <= PEAK_JUMP * sf[c]:
            break
        out.append(int(c))
    if len(out) > PEAK_MAX:
        return np.zeros(0, dtype=np.int64)
    return np.asarray(out, dtype=np.int64)


# ------------------------------------------------------------------- Modal
def _modal(res, study) -> Assessment:
    F: list[Finding] = []
    fq = np.asarray(res.frequencies if res.frequencies is not None else [], dtype=float)
    if fq.size == 0:
        return Assessment("info", "Keine Moden", "Es wurden keine Eigenfrequenzen gefunden.", F)
    rigid = int((fq < 1.0).sum())
    if rigid:
        F.append(Finding("warn", "Starrkörperbewegung",
                         f"{rigid} Mode(n) nahe 0 Hz: Das Teil ist nicht oder nicht vollständig gelagert und kann "
                         "sich frei bewegen. Für eingebaute Teile eine Einspannung ergänzen."))
    el = fq[fq >= 1.0]
    if el.size:
        f1 = float(el[0])
        if f1 < 20:
            F.append(Finding("warn", "Sehr niedrige Eigenfrequenz",
                             f"Erste elastische Eigenfrequenz {_fmt(f1)} Hz. Schon Gehen, Handhabung oder "
                             "Transport können das Teil zum Schwingen anregen."))
        elif f1 < 120:
            F.append(Finding("info", "Erregerfrequenzen prüfen",
                             f"Erste Eigenfrequenz {_fmt(f1)} Hz liegt im Bereich typischer Maschinen-Erregung "
                             "(Motoren 25/50 Hz, Lüfter, Pumpen). Sie sollte mindestens 20 % von jeder "
                             "Erregerfrequenz entfernt sein."))
        else:
            F.append(Finding("ok", "Steif", f"Erste Eigenfrequenz {_fmt(f1)} Hz – übliche Maschinen-Erregungen "
                             "liegen deutlich darunter."))
    if res.eff_mass is not None and len(res.eff_mass):
        tot = res.eff_mass.sum(0) * 100
        low = [ax for ax, v in zip("XYZ", tot) if v < 80]
        if low and not rigid:
            F.append(Finding("info", "Mehr Moden berechnen",
                             f"Die berechneten Moden erfassen in {', '.join(low)} weniger als 80 % der Masse. "
                             "Für eine vollständige Beurteilung die Anzahl der Moden erhöhen."))
    F.append(Finding("info", "Nur Schwingungsverhalten",
                     "Eine Modalanalyse sagt nichts über die Festigkeit. Die Verformungsbilder sind relativ."))
    worst = max((f for f in F if f.level != "info"), key=lambda f: _RANK[f.level], default=None)
    lvl = worst.level if worst else "info"
    f1 = float(el[0]) if el.size else 0.0
    head = {"warn": "Schwingungsgefährdet" if not rigid else "Nicht gelagert", "ok": "Schwingungstechnisch unkritisch",
            "info": "Eigenfrequenzen berechnet"}.get(lvl, "Eigenfrequenzen berechnet")
    c = (f"Die erste Eigenfrequenz liegt bei {_fmt(f1)} Hz. " if el.size else "") + \
        ("Das Teil ist nicht vollständig gelagert. " if rigid else "") + \
        ("Liegt eine Erregerfrequenz in der Nähe, schwingt das Teil auf; dann steifer gestalten oder Masse "
         "verringern." if lvl != "ok" else "Resonanz mit üblichen Erregungen ist nicht zu erwarten.")
    return Assessment(lvl, head, c, F)


# ----------------------------------------------------------------- Thermik
def _thermal(res, study) -> Assessment:
    F: list[Finding] = []
    T = res.fields["Temperatur"]
    mesh = res.mesh
    tmax, tmin = float(T.max()), float(T.min())
    for v in np.unique(mesh.tet_volume):
        m = study.material_for(v)
        lim = service_temp(m)
        tv = float(T[np.unique(mesh.tets[mesh.tet_volume == v])].max())
        who = f"Körper {v} ({m.name})" if len(np.unique(mesh.tet_volume)) > 1 else m.name
        if lim is None:
            continue
        if tv > lim:
            F.append(Finding("crit", "Werkstoff zu heiß",
                             f"{who} erreicht {_fmt(tv)} °C, Dauergebrauchstemperatur etwa {lim} °C. "
                             + ("Das Teil erweicht und verformt sich." if m.printed or _material_kind(m) == "plastic"
                                else "Die Festigkeit sinkt deutlich.")))
        elif tv > 0.85 * lim:
            F.append(Finding("warn", "Nahe der Temperaturgrenze",
                             f"{who}: {_fmt(tv)} °C bei etwa {lim} °C zulässig."))
        else:
            F.append(Finding("ok", "Temperatur unkritisch", f"{who}: maximal {_fmt(tv)} °C (Grenze etwa {lim} °C)."))
    F.append(Finding("info", "Temperaturspanne",
                     f"{_fmt(tmin)} bis {_fmt(tmax)} °C. Große Unterschiede erzeugen Wärmespannungen – "
                     "dafür in einer Statik-Studie die Temperaturlast „Aus thermischer Studie“ verwenden."))
    worst = max((f for f in F if f.level != "info"), key=lambda f: _RANK[f.level], default=None)
    lvl = worst.level if worst else "info"
    head = {"crit": "Überhitzung", "warn": "Thermisch knapp", "ok": "Thermisch unkritisch"}.get(lvl, "Temperaturfeld")
    c = f"Die Temperatur liegt zwischen {_fmt(tmin)} und {_fmt(tmax)} °C. " + {
        "crit": "Der Werkstoff wird zu heiß; Kühlung verbessern oder einen temperaturfesteren Werkstoff wählen.",
        "warn": "Die Temperaturgrenze wird fast erreicht; etwas Reserve schaffen.",
        "ok": "Der Werkstoff bleibt im zulässigen Bereich."}.get(lvl, "")
    return Assessment(lvl, head, c, F)


def assess(res, study, diag: float, bc_nodes: dict[str, set] | None = None) -> Assessment:
    """bc_nodes: Name der Randbedingung -> Knoten ihrer Flaechen (fuer den Singularitaets-Hinweis)."""
    if res.kind == STATIC:
        return _static(res, study, diag, bc_nodes or {})
    if res.kind == MODAL:
        return _modal(res, study)
    if res.kind == THERMAL:
        return _thermal(res, study)
    return Assessment("info", "Ergebnis", "", [])
