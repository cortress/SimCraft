"""PDF-Bericht einer Studie: Ausgangslage (Geometrie, Werkstoffe, Randbedingungen, Lasten),
Ergebnisbilder aus allen Richtungen und Bewertung mit Fazit.

Bilder werden mit einem eigenen Offscreen-Plotter auf weissem Hintergrund gerendert,
der Text wird als HTML gesetzt und ueber QTextDocument -> QPdfWriter ausgegeben.
"""
from __future__ import annotations

import html
import os
import time

import numpy as np

from . import __version__
from . import i18n
from . import connectors as cn
from .model import BC, BC_TYPES, STUDY_NAMES, STATIC, MODAL, THERMAL
from .interpret import Assessment, LEVELS

VIEWS = [("iso", "Isometrisch"), ("front", "Vorne"), ("back", "Hinten"), ("left", "Links"),
         ("right", "Rechts"), ("top", "Oben"), ("bottom", "Unten")]
INK, INK2, LINE, ACC = "#16181C", "#5B616B", "#D9DCE1", "#3F8F22"


def _e(s) -> str:
    return html.escape(str(s))


def _n(x, d=4) -> str:
    return f"{x:.{d}g}"


# ----------------------------------------------------------- Beschreibung
def describe_bc(b: BC, geo=None) -> tuple[str, str, str]:
    """-> (Art, Ort, Werte) in Klartext."""
    art = BC_TYPES.get(b.kind, (b.kind,))[0]
    area = (sum(geo.face_area.get(f, 0.0) for f in b.faces) if geo is not None else 0.0)
    ort = f"{len(b.faces)} Fläche(n)" + (f", {area:.4g} mm²" if area else "")
    k = b.kind
    if k == "fixed":
        val = "alle Richtungen gesperrt"
    elif k == "displacement":
        val = ", ".join(f"{a}: " + ("frei" if v is None else f"{v:g} mm") for a, v in zip("XYZ", (b.ux, b.uy, b.uz)))
    elif k == "force":
        if b.apply == "point":
            ort = "Punkt ({:.2f}, {:.2f}, {:.2f}) mm".format(*b.point)
            ort += f", Radius {b.radius:g} mm" if b.radius else ", Radius automatisch"
        if b.dir_mode == "vector":
            d = np.asarray(b.dvec, float)
            d = d / (np.linalg.norm(d) or 1)
            val = f"|F| = {b.magnitude:g} N in Richtung ({d[0]:.3g}, {d[1]:.3g}, {d[2]:.3g})"
        elif b.dir_mode == "normal":
            val = f"|F| = {b.magnitude:g} N senkrecht in die Fläche"
        else:
            val = f"F = ({b.fx:g}, {b.fy:g}, {b.fz:g}) N, |F| = {np.linalg.norm([b.fx, b.fy, b.fz]):.4g} N"
    elif k == "pressure":
        val = f"p = {b.value:g} MPa ({b.value * 10:g} bar)"
    elif k == "gravity":
        ort = "alle Körper"
        val = f"a = ({b.fx:g}, {b.fy:g}, {b.fz:g}) m/s²"
    elif k == "thermal_strain":
        ort = "alle Körper"
        val = (f"Temperaturfeld aus thermischer Studie, Referenz {b.value2:g} °C" if b.source == "thermal"
               else f"T = {b.value:g} °C, spannungsfrei bei {b.value2:g} °C")
    elif k == "temperature":
        val = f"T = {b.value:g} °C"
    elif k == "heat_flux":
        val = f"q = {b.value:g} W/m²"
    elif k == "heat_power":
        val = f"P = {b.value:g} W"
    elif k == "convection":
        val = f"h = {b.value:g} W/(m²·K), Umgebung {b.value2:g} °C"
    elif k == "volume_heat":
        ort, val = "alle Körper", f"P = {b.value:g} W"
    elif k == "bolt":
        bp = cn.bolt_props(b.bolt_size, b.bolt_grade)
        ort = f"Kopf {len(b.faces)} / Mutter {len(b.faces2)} Fläche(n)"
        pre = (f"Vorspannung {(b.preload or cn.default_preload(b.bolt_size, b.bolt_grade)):.4g} N"
               if b.preload_on else "ohne Vorspannung")
        val = f"{b.bolt_size} {b.bolt_grade} (A_s {bp['As']:g} mm², R_p0,2 {bp['Rp']:g} MPa), {pre}"
    elif k == "weld":
        ort = "Körper " + " – ".join(str(v) for v in b.volumes[:2])
        typ = "Kehlnaht" if b.weld_type == "fillet" else "Stumpfnaht"
        ln = f"{b.weld_len:g} mm" if b.weld_len else "Umfang der Kontaktfläche"
        val = f"{typ}, a = {b.weld_a:g} mm, Länge {ln}, {b.weld_metal}"
    else:
        val = ""
    return art, ort, val


# ------------------------------------------------------------- Rendering
class _Renderer:
    def __init__(self, size=(1400, 1000), parallel=False):
        import pyvista as pv
        self.pv = pv
        self.p = pv.Plotter(off_screen=True, window_size=size)
        self.size = size
        self.parallel = parallel

    def close(self):
        self.p.close()

    def clear(self):
        self.p.clear_actors()
        try:
            self.p.scalar_bars.clear()
        except Exception:
            pass
        self.p.set_background("white")

    def camera(self, name):
        p = self.p
        {"iso": p.view_isometric, "front": p.view_xz, "back": lambda: p.view_xz(negative=True),
         "top": p.view_xy, "bottom": lambda: p.view_xy(negative=True), "right": p.view_yz,
         "left": lambda: p.view_yz(negative=True)}[name]()
        p.camera.parallel_projection = self.parallel
        p.reset_camera()
        p.camera.zoom(1.08)

    def shot(self, size=None):
        from PySide6.QtGui import QImage
        if size:
            self.p.window_size = size
        a = np.ascontiguousarray(self.p.screenshot(return_img=True, transparent_background=False)[:, :, :3])
        h, w, _ = a.shape
        return QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy()


def _poly(pv, pts, tris):
    return pv.PolyData(pts, np.hstack([np.full((tris.shape[0], 1), 3), tris]).ravel())


# ------------------------------------------------------------------ PDF
class _Doc:
    """Sammelt HTML und Bilder."""

    def __init__(self):
        self.parts: list[str] = []
        self.images: dict[str, object] = {}

    def add(self, s):
        self.parts.append(s)

    def img(self, qimg, width) -> str:
        key = f"img{len(self.images)}.png"
        self.images[key] = qimg
        return f'<img src="{key}" width="{int(width)}">'

    def h1(self, t, newpage=True):
        pb = "page-break-before: always; " if newpage else ""
        self.add(f'<h1 style="{pb}font-size: 17pt; font-weight: 700; color: {INK}; margin: 0 0 8px 0;">{_e(t)}</h1>')

    def h2(self, t):
        self.add(f'<h2 style="font-size: 12pt; font-weight: 700; color: {INK}; margin: 14px 0 4px 0;">{_e(t)}</h2>')

    def p(self, t, color=INK2, size="9.5pt"):
        self.add(f'<p style="color: {color}; font-size: {size}; margin: 2px 0 6px 0;">{t}</p>')

    def table(self, rows, head=None, widths=None):
        h = (f'<table width="100%" cellspacing="0" cellpadding="4" '
             f'style="border-collapse: collapse; font-size: 9pt; margin-bottom: 6px;">')
        if head:
            h += "<tr>" + "".join(
                f'<th align="left" bgcolor="#EEF0F3" style="color: {INK}; border-bottom: 1px solid {LINE};"'
                + (f' width="{widths[i]}"' if widths else "") + f">{_e(c)}</th>" for i, c in enumerate(head)) + "</tr>"
        for j, r in enumerate(rows):
            bg = ' bgcolor="#F7F8FA"' if j % 2 else ""
            h += f"<tr{bg}>" + "".join(
                f'<td style="color: {INK}; border-bottom: 1px solid {LINE};">{c}</td>' for c in r) + "</tr>"
        self.add(h + "</table>")


def _verdict_box(doc: _Doc, a: Assessment):
    doc.add(f'<table width="100%" cellspacing="0" cellpadding="10" style="margin: 8px 0 10px 0;">'
            f'<tr><td width="8" bgcolor="{a.color}"></td><td bgcolor="#F4F5F7">'
            f'<span style="font-size: 8.5pt; font-weight: 700; color: {a.color};">{_e(a.badge.upper())}</span><br>'
            f'<span style="font-size: 15pt; font-weight: 700; color: {INK};">{_e(a.headline)}</span><br>'
            f'<span style="font-size: 10pt; color: {INK};">{_e(a.conclusion)}</span></td></tr></table>')


def build_pdf(path: str, *, study, result, assessment: Assessment, geo, setup: dict,
              cad_name: str, project_name: str = "", log=print, parallel: bool = False):
    """setup: {"points", "tris" (Flaeche->Dreiecke), "face_colors", "items" [(mesh, kwargs)], "legend"}."""
    from PySide6.QtCore import QMarginsF, QUrl, QSizeF
    from PySide6.QtGui import QPdfWriter, QPageSize, QPageLayout, QTextDocument, QFont
    from .gui import style
    from .gui.viewer import tri6_to_tri3

    t0 = time.perf_counter()
    r, st, a = result, study, assessment
    pv_r = _Renderer(parallel=parallel)
    pv = pv_r.pv
    doc = _Doc()
    W = 672                                    # nutzbare Seitenbreite in Dokument-Pixeln (178 mm bei 96 dpi)
    mesh = r.mesh
    tris = tri6_to_tri3(np.vstack(list(mesh.face_tris.values())))
    used = np.unique(tris)
    remap = np.full(mesh.n_nodes, -1, dtype=np.int64)
    remap[used] = np.arange(used.size)
    stris, X = remap[tris], mesh.nodes[used]
    diag = geo.diagonal if geo is not None else float(np.linalg.norm(np.ptp(mesh.nodes, axis=0)))

    def field_images(vals, title, disp=None, clim=None, cmap=None, views=VIEWS, extrema=True):
        """-> {view: QImage}; erste Ansicht gross mit Farbskala."""
        pts = X.copy()
        if disp is not None:
            mx = float(np.abs(disp).max()) or 1.0
            pts += (0.06 * diag / mx) * disp[used]
        v = vals[used]
        lo, hi = (float(v.min()), float(v.max())) if clim is None else clim
        if hi - lo < 1e-30:
            hi = lo + 1e-30
        out = {}
        for j, (vn, _) in enumerate(views):
            pv_r.clear()
            poly = _poly(pv, pts, stris)
            poly.point_data["v"] = v
            big = j == 0
            pv_r.p.add_mesh(poly, scalars="v", cmap=cmap or style.COLORMAP, clim=(lo, hi), n_colors=12,
                            smooth_shading=True, split_sharp_edges=True, specular=0.15, show_scalar_bar=big,
                            scalar_bar_args=dict(title=i18n.tr(title), color=INK, fmt="%.4g", vertical=True,
                                                 position_x=0.82, position_y=0.1, width=0.06, height=0.74,
                                                 title_font_size=20, label_font_size=18, n_labels=7,
                                                 shadow=False))
            if disp is not None:
                ref = _poly(pv, X, stris).extract_feature_edges(30)
                pv_r.p.add_mesh(ref, color="#9AA1AB", line_width=1, opacity=0.7)
            if big and extrema:
                imax, imin = int(np.argmax(v)), int(np.argmin(v))
                pv_r.p.add_point_labels(np.array([pts[imax], pts[imin]]),
                                        [f"Max {v[imax]:.4g}", f"Min {v[imin]:.4g}"], font_size=22,
                                        text_color="white", shape_color="#16181C", shape_opacity=0.85,
                                        point_color=INK, point_size=10, render_points_as_spheres=True,
                                        always_visible=True, shape="rounded_rect", margin=6)
            pv_r.camera(vn)
            out[vn] = pv_r.shot((1400, 1000) if big else (900, 680))
        return out

    def field_page(heading, intro, imgs, views=VIEWS):
        doc.h1(heading)
        if intro:
            doc.p(intro)
        doc.add(doc.img(imgs[views[0][0]], W))
        doc.add(f'<p style="color: {INK2}; font-size: 8.5pt; margin: 0 0 6px 0;">{_e(views[0][1])}</p>')
        rest = views[1:]
        cells = []
        for vn, lab in rest:
            cells.append(f'<td align="center" width="33%">{doc.img(imgs[vn], 220)}<br>'
                         f'<span style="color: {INK2}; font-size: 8.5pt;">{_e(lab)}</span></td>')
        rows = [cells[i:i + 3] for i in range(0, len(cells), 3)]
        doc.add('<table width="100%" cellspacing="0" cellpadding="2">' +
                "".join("<tr>" + "".join(rw) + "</tr>" for rw in rows) + "</table>")

    # ============================================================ Titelseite
    log("Bericht: Titelseite und Ausgangslage")
    doc.add(f'<p style="font-size: 11pt; margin: 0;"><b style="color: {INK};">Sim</b>'
            f'<i style="color: {ACC}; font-weight: 300;">Craft</i>'
            f'<span style="color: {INK2}; font-size: 9pt;">&nbsp;&nbsp;Simulationsbericht</span></p>')
    doc.add(f'<h1 style="font-size: 24pt; font-weight: 700; color: {INK}; margin: 18px 0 2px 0;">{_e(st.name)}</h1>')
    doc.p(f"{_e(STUDY_NAMES[st.kind])} · {_e(cad_name)}", size="11pt")
    meta = [("Datum", time.strftime("%d.%m.%Y %H:%M")), ("Modell", cad_name),
            ("Projekt", project_name or "–"), ("Netz", r.summary.get("Netz", "–")),
            ("Rechenzeit", r.summary.get("Rechenzeit", "–")), ("Programm", f"SimCraft {__version__}")]
    doc.table([[f"<b>{_e(k)}</b>", _e(v)] for k, v in meta], widths=["22%", "78%"])
    _verdict_box(doc, a)

    # Titelbild: massgebendes Feld isometrisch
    if r.kind == STATIC:
        sfk = "Sicherheitsfaktor gesamt" if "Sicherheitsfaktor gesamt" in r.fields else "Sicherheitsfaktor"
        sfv = r.fields[sfk]
        sf_clim = (0.0, float(min(max(sfv.max(), 1.0), 10.0)))
        sf_imgs = field_images(sfv, "Sicherheitsfaktor [–]", disp=r.fields["Verschiebung"], clim=sf_clim,
                               cmap=style.COLORMAP.reversed())
        doc.add(doc.img(sf_imgs["iso"], W))
        doc.p("Sicherheitsfaktor gegen Fließen/Bruch (rot = kritisch, Skala bis 10 begrenzt). "
              "Verformung überhöht dargestellt, grau: unverformter Umriss.", size="8.5pt")

    # ============================================================ Ausgangslage
    doc.h1("Ausgangslage")
    doc.h2("Geometrie")
    rows = []
    if geo is not None:
        x0, y0, z0, x1, y1, z1 = geo.bbox
        rows.append(["Abmessungen", f"{x1 - x0:.4g} × {y1 - y0:.4g} × {z1 - z0:.4g} mm (X × Y × Z)"])
        rows.append(["Körper / Flächen", f"{len(geo.volumes)} / {len(geo.faces)}"])
        tot_v = tot_m = 0.0
        for v in geo.volumes:
            vol = geo.volume_size.get(v, 0.0)
            tot_v += vol
            tot_m += vol * st.material_for(v).rho * 1e-9
        rows.append(["Volumen / Masse", f"{tot_v / 1000:.4g} cm³ / {tot_m * 1000:.4g} g"])
    rows.append(["Netz", r.summary.get("Netz", "–") + " (quadratische Tetraeder)"])
    doc.table([[f"<b>{_e(k)}</b>", _e(v)] for k, v in rows], widths=["22%", "78%"])

    doc.h2("Werkstoffe")
    bodies = list(geo.volumes) if geo is not None else sorted(set(int(x) for x in np.unique(mesh.tet_volume)))
    mrows = []
    for v in bodies:
        m = st.material_for(v)
        strength = f"{m.yield_strength:g}"
        if m.printed:
            strength += f" (Layer: Zug {m.strength_z:g} / Schub {m.shear_z:g})"
        mrows.append([f"Körper {v}", _e(m.name), f"{m.E:g}" + (f" / {m.Ez:g}" if m.printed else ""),
                      f"{m.nu:g}", f"{m.rho:g}", strength])
    doc.table(mrows, head=["Körper", "Werkstoff", "E [MPa]", "ν", "ρ [kg/m³]", "Festigkeit [MPa]"],
              widths=["11%", "27%", "14%", "7%", "11%", "30%"])
    if any(st.material_for(v).printed for v in bodies):
        doc.p(f"3D-Druck: Druckrichtung {'XYZ'[st.build_axis]}, Layer senkrecht dazu. E-Modul in / quer zu den "
              "Layern. Richtwerte für 100 % Füllung.", size="8.5pt")

    doc.h2("Randbedingungen und Lasten")
    act = [b for b in st.bcs if b.enabled]
    brows = []
    for i, b in enumerate(act, 1):
        art, ort, val = describe_bc(b, geo)
        brows.append([str(i), _e(b.label()), _e(art), _e(ort), _e(val)])
    doc.table(brows or [["–", "keine", "", "", ""]], head=["#", "Name", "Art", "Ort", "Werte"],
              widths=["4%", "20%", "20%", "22%", "34%"])
    frows = [[_e(k), _e(v)] for k, v in r.summary.items() if k.startswith(("Summe Lasten", "Reaktion"))]
    if frows:
        doc.h2("Einfließende Kräfte")
        doc.p("Summe aller aufgebrachten Lasten und die daraus resultierenden Lagerreaktionen.", size="8.5pt")
        doc.table(frows, widths=["40%", "60%"])

    # Bild der Ausgangslage
    pv_r.clear()
    pts, ftris = setup["points"], setup["tris"]
    tags = sorted(ftris)
    allt = np.vstack([ftris[t] for t in tags])
    cols = np.vstack([np.tile(np.array(setup["face_colors"].get(t, style.FACE_BASE), np.uint8),
                              (ftris[t].shape[0], 1)) for t in tags])
    sp = _poly(pv, pts, allt)
    sp.cell_data["c"] = cols
    pv_r.p.add_mesh(sp, scalars="c", rgb=True, smooth_shading=True, split_sharp_edges=True, specular=0.2)
    pv_r.p.add_mesh(sp.extract_feature_edges(35), color="#2A2D33", line_width=1.2)
    for m_, kw in setup.get("items", []):
        pv_r.p.add_mesh(m_, **kw)
    leg = setup.get("legend") or []
    if leg:
        pv_r.p.add_legend([[t, [c / 255 for c in rgb]] for t, rgb in leg], bcolor="white", border=True,
                          face="circle", loc="upper left",
                          size=(min(0.42, 0.06 + 0.012 * max(len(t) for t, _ in leg)), 0.05 * len(leg) + 0.02))
    imgs = {}
    for vn in ("iso", "front", "top", "right"):
        pv_r.camera(vn)
        imgs[vn] = pv_r.shot((1400, 1000) if vn == "iso" else (900, 680))
        if vn == "iso" and leg:
            pv_r.p.remove_legend()              # kleine Ansichten ohne Legende
    doc.h1("Modell mit Randbedingungen")
    doc.add(doc.img(imgs["iso"], W))
    doc.add('<table width="100%" cellspacing="0" cellpadding="2"><tr>' + "".join(
        f'<td align="center">{doc.img(imgs[v], 220)}<br><span style="color: {INK2}; font-size: 8.5pt;">{lab}</span></td>'
        for v, lab in (("front", "Vorne"), ("top", "Oben"), ("right", "Rechts"))) + "</tr></table>")

    # ============================================================ Ergebnisse
    if r.kind == STATIC:
        log("Bericht: Von-Mises-Spannung")
        vm = r.fields["Von-Mises-Spannung"]
        field_page("Von-Mises-Spannung",
                   f"Vergleichsspannung nach von Mises in MPa, maximal {vm.max():.4g} MPa. "
                   "Verformung überhöht dargestellt.",
                   field_images(vm, "Von-Mises-Spannung [MPa]", disp=r.fields["Verschiebung"]))
        log("Bericht: Verformung")
        um = r.fields["Verschiebung |u|"]
        field_page("Verformung", f"Gesamtverschiebung in mm, maximal {um.max():.4g} mm "
                   f"(Darstellung {0.06 * diag / (np.abs(r.fields['Verschiebung']).max() or 1):.3g}-fach überhöht).",
                   field_images(um, "Verschiebung |u| [mm]", disp=r.fields["Verschiebung"]))
        log("Bericht: Sicherheitsfaktor")
        field_page("Sicherheitsfaktor",
                   f"Verhältnis Festigkeit / Vergleichsspannung, minimal {sfv.min():.3g}. Werte unter 1 bedeuten "
                   "Versagen; die Skala ist bei 10 abgeschnitten." +
                   (" Bei 3D-gedruckten Teilen ist auch die Layerhaftung berücksichtigt."
                    if sfk == "Sicherheitsfaktor gesamt" else ""), sf_imgs)
    elif r.kind == MODAL:
        n = min(len(r.modes), 6)
        views = [("iso", "Isometrisch"), ("front", "Vorne"), ("top", "Oben"), ("right", "Rechts")]
        for j in range(n):
            log(f"Bericht: Mode {j + 1}")
            md = r.modes[j]
            field_page(f"Eigenform {j + 1}: {r.frequencies[j]:.4g} Hz",
                       "Relative Verschiebung (Eigenformen sind ohne absolute Größe).",
                       field_images(np.linalg.norm(md, axis=1), "Verschiebung relativ", disp=md, views=views,
                                    extrema=False), views=views)
    elif r.kind == THERMAL:
        log("Bericht: Temperatur")
        T = r.fields["Temperatur"]
        field_page("Temperatur", f"Temperatur in °C, {T.min():.4g} bis {T.max():.4g} °C.",
                   field_images(T, "Temperatur [°C]"))
        q = r.fields["Wärmestromdichte |q|"]
        field_page("Wärmestromdichte", f"Betrag der Wärmestromdichte in W/m², maximal {q.max():.4g} W/m².",
                   field_images(q, "Wärmestromdichte [W/m²]"))

    # ============================================================ Werte
    doc.h1("Ergebniswerte")
    skip = ("Summe Lasten", "Reaktion", "Netz", "Rechenzeit")
    names = {c["name"] for c in r.connectors}
    doc.table([[_e(k), _e(v)] for k, v in r.summary.items() if not k.startswith(skip) and k not in names],
              widths=["45%", "55%"])
    if r.kind == MODAL and r.frequencies is not None:
        doc.h2("Eigenfrequenzen")
        rows = []
        for j, fq in enumerate(r.frequencies):
            em = r.eff_mass[j] * 100 if r.eff_mass is not None else (0, 0, 0)
            rows.append([str(j + 1), f"{fq:.5g}", f"{em[0]:.1f}", f"{em[1]:.1f}", f"{em[2]:.1f}"])
        doc.table(rows, head=["Mode", "Frequenz [Hz]", "eff. Masse X [%]", "Y [%]", "Z [%]"])
    if r.connectors:
        doc.h2("Schrauben und Schweißnähte")
        for c in r.connectors:
            col = LEVELS["crit"][1] if c["sf"] < 1 else LEVELS["warn"][1] if c["sf"] < 1.5 else LEVELS["ok"][1]
            doc.p(f'<b style="color: {INK};">{_e(c["name"])}</b> &nbsp; '
                  f'<b style="color: {col};">SF {c["sf"]:.3g}</b>', color=INK, size="10pt")
            doc.table([[_e(k), _e(v)] for k, v in c.get("details", [])], widths=["45%", "55%"])

    # ============================================================ Fazit
    doc.h1("Bewertung und Fazit")
    _verdict_box(doc, a)
    for f in a.findings:
        lab, col = LEVELS[f.level]
        doc.add(f'<table width="100%" cellspacing="0" cellpadding="6" style="margin: 0 0 4px 0;"><tr>'
                f'<td width="5" bgcolor="{col}"></td><td>'
                f'<span style="font-size: 8pt; font-weight: 700; color: {col};">{_e(lab.upper())}</span>&nbsp; '
                f'<b style="color: {INK}; font-size: 10pt;">{_e(f.title)}</b><br>'
                f'<span style="color: {INK}; font-size: 9.5pt;">{_e(f.text)}</span></td></tr></table>')
    doc.h2("Annahmen und Grenzen")
    doc.p("Linear-elastische Rechnung mit kleinen Verformungen: Plastisches Fließen, Kontakt, Reibung und "
          "Stabilitätsversagen (Knicken, Beulen) sind nicht erfasst. Sich berührende Körper sind fest verbunden. "
          "Werkstoffwerte sind Richtwerte; beim 3D-Druck streuen sie stark mit Drucker und Einstellungen. "
          "Spannungsspitzen direkt an Einspannkanten und Punktlasten sind netzabhängig (Singularität). "
          "Die Sicherheitsfaktoren gelten für statische Last; Ermüdung bei wechselnder Last erfordert einen "
          "eigenen Nachweis. Der Bericht ersetzt keine Prüfung durch eine fachkundige Person bei "
          "sicherheitsrelevanten Bauteilen.", size="9pt")
    pv_r.close()

    # ============================================================ PDF schreiben
    log("Bericht: PDF wird geschrieben")
    td = QTextDocument()
    f = QFont(style.FONT_FAMILY, 10)
    td.setDefaultFont(f)
    # feste Dokument-Seite = nutzbare A4-Flaeche (178 x 267 mm) in 96-dpi-Pixeln -> wird beim Drucken skaliert
    td.setPageSize(QSizeF(W, W * 267 / 178))
    td.setDocumentMargin(0)
    for k, im in doc.images.items():
        td.addResource(QTextDocument.ImageResource, QUrl(k), im)
    body = "\n".join(doc.parts)
    if i18n.language() != "de":          # Bericht in der Sprache der Oberfläche: jeden Textknoten übersetzen
        import re
        body = re.sub(r">([^<>]*[A-Za-zÄÖÜäöüß][^<>]*)<",
                      lambda m: ">" + html.escape(i18n.tr(html.unescape(m.group(1))), quote=False) + "<", body)
    td.setHtml(f'<html><body style="font-family: \'{style.FONT_FAMILY}\'; color: {INK};">' + body + "</body></html>")
    w = QPdfWriter(path)
    w.setPageSize(QPageSize(QPageSize.A4))
    w.setPageMargins(QMarginsF(16, 14, 16, 16), QPageLayout.Millimeter)
    w.setResolution(220)
    w.setTitle(f"SimCraft – {st.name}")
    w.setCreator(f"SimCraft {__version__}")
    td.print_(w)
    log(f"Bericht gespeichert: {path} ({time.perf_counter() - t0:.1f} s)")
    return path
