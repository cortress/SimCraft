"""3D-Ansicht: Geometrie mit Flaechenauswahl, Ergebnisdarstellung, Animation."""
from __future__ import annotations

import numpy as np
import pyvista as pv
from pyvistaqt import QtInteractor
from vtkmodules.vtkRenderingCore import vtkCellPicker   # nicht „import vtk“: lädt alle VTK-Module (Build-Größe)
from PySide6.QtCore import Signal, QTimer, QObject, QEvent, Qt

from . import style
from ..i18n import tr


def tri6_to_tri3(tris6: np.ndarray) -> np.ndarray:
    """Tri6 in 4 lineare Dreiecke teilen (fuer glatte Darstellung)."""
    t = tris6
    return np.vstack([t[:, [0, 3, 5]], t[:, [3, 1, 4]], t[:, [5, 4, 2]], t[:, [3, 4, 5]]])


def _polydata(points, tris):
    faces = np.hstack([np.full((tris.shape[0], 1), 3, dtype=np.int64), tris]).ravel()
    return pv.PolyData(points, faces)


class Viewer(QObject):
    face_clicked = Signal(int, bool)        # Flaechen-Tag, Strg gedrueckt
    probe = Signal(str)                     # Wert unter dem Mauszeiger (Ergebnis)
    frame_changed = Signal(float)           # Animation: Lastfaktor 0..1

    def __init__(self, parent=None):
        super().__init__(parent)
        pv.global_theme.font.color = style.VIEW_TEXT
        self.plotter = QtInteractor(parent, auto_update=False)
        self.widget = self.plotter.interactor
        self.plotter.set_background(style.VIEW_BG_BOTTOM, top=style.VIEW_BG_TOP)
        # MSAA glättet nur Geometriekanten; SSAA rendert das ganze Bild größer und rechnet es herunter -> Schrift weich
        self.plotter.enable_anti_aliasing("msaa", multi_samples=8)
        self.plotter.add_axes(color=style.VIEW_TEXT, line_width=2)
        self.mode = "geometry"
        self._face_poly = None
        self._face_actor = None
        self._face_of_cell = None
        self._colors_base = None
        self._result = None
        self.flow_probe = None                   # Strömung: f(Aktorname, Position mm) -> Text oder None
        self._particles = None                   # Strömung: wandernde Teilchen auf den Stromlinien
        self._picker = vtkCellPicker()
        self._picker.SetTolerance(0.0005)
        self.last_pick = None
        self._press = None
        self.widget.installEventFilter(self)
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._anim_step)
        self._phase = self.ANIM_FRAMES
        self._sel = None                    # Ansichtsauswahl (Leertaste)
        self.parallel = False               # Projektion: False = perspektivisch

    # ------------------------------------------------------------ Geometrie
    def show_faces(self, points: np.ndarray, face_tris: dict[int, np.ndarray], show_edges=False,
                   reset_camera=True):
        """face_tris: Flaeche -> Dreiecke (n,3) mit Indizes in points."""
        self.stop_animation()
        self._sel = None
        self.plotter.clear_actors()
        self.mode = "geometry"
        self._result = None
        self.flow_probe = None
        self._particles = None
        tags = sorted(face_tris)
        tris = np.vstack([face_tris[t] for t in tags])
        cell_face = np.concatenate([np.full(face_tris[t].shape[0], t, dtype=np.int32) for t in tags])
        used = np.unique(tris)
        remap = np.full(points.shape[0], -1, dtype=np.int64)
        remap[used] = np.arange(used.size)
        poly = _polydata(points[used], remap[tris])
        self._face_of_cell = cell_face
        self._colors_base = np.tile(np.array(style.FACE_BASE, dtype=np.uint8), (poly.n_cells, 1))
        poly.cell_data["colors"] = self._colors_base.copy()
        self._face_poly = poly
        self._face_actor = self.plotter.add_mesh(
            poly, scalars="colors", rgb=True, smooth_shading=True, split_sharp_edges=True,
            show_edges=show_edges, edge_color="#2a2d33", specular=0.25, specular_power=20, name="faces",
            ambient=0.22, diffuse=0.85)
        try:
            edges = self._face_borders(poly, cell_face)
            if edges is not None and edges.n_points:
                self.plotter.add_mesh(edges, color=style.CAD_EDGE, line_width=1.6, name="edges")
        except Exception:
            pass
        if reset_camera:
            self.view("iso")
        self.plotter.render()

    @staticmethod
    def _face_borders(poly, cell_face):
        """Kanten zwischen verschiedenen CAD-Flaechen + offene Raender."""
        faces = poly.faces.reshape(-1, 4)[:, 1:]
        e = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
        f = np.concatenate([cell_face, cell_face, cell_face])
        e.sort(axis=1)
        key = e[:, 0].astype(np.int64) * (poly.n_points + 1) + e[:, 1]
        order = np.argsort(key, kind="stable")
        key, e, f = key[order], e[order], f[order]
        _, start, counts = np.unique(key, return_index=True, return_counts=True)
        fmin = np.minimum.reduceat(f, start)
        fmax = np.maximum.reduceat(f, start)
        sel = start[(counts == 1) | (fmin != fmax)]
        if sel.size == 0:
            return None
        lines = e[sel]
        cells = np.hstack([np.full((lines.shape[0], 1), 2), lines]).ravel()
        return pv.PolyData(poly.points, lines=cells)

    def set_face_colors(self, colors: dict[int, tuple[int, int, int]]):
        if self._face_poly is None or self.mode != "geometry":
            return
        c = self._colors_base.copy()
        for tag, rgb in colors.items():
            c[self._face_of_cell == tag] = rgb
        self._face_poly.cell_data["colors"] = c
        self.plotter.render()

    # --------------------------------------------------------------- Legende
    def set_legend(self, entries):
        """entries: Liste (Text, (r,g,b)) - Farblegende oben rechts."""
        try:
            self.plotter.remove_legend(render=False)
        except Exception:
            pass
        if not entries:
            return
        entries = [(tr(t), rgb) for t, rgb in entries]
        labels = [[t, [c / 255 for c in rgb]] for t, rgb in entries]
        # Größe in Pixeln: VTK passt die Schrift an die Zeilenhöhe an, die Breite muss den längsten Text fassen
        W, H = (max(1, int(v)) for v in self.plotter.window_size)
        row, pad = 17, 10
        n = max(len(t) for t, _ in entries)
        w = min(0.6, (row * (1.6 + 0.58 * n) + 8) / W)
        h = min(0.9, (row * len(entries) + 8) / H)
        leg = self.plotter.add_legend(labels, bcolor=style.LEGEND_BG, border=False, face="circle",
                                      loc="upper right", size=(w, h), background_opacity=0.9)
        # pyvista (map_loc_to_pos) rechnet x bei „right“ mit der Höhe statt der Breite -> Legende ragte rechts
        # aus dem Fenster („Feste Einspa…“). Position deshalb selbst setzen.
        if leg is not None:
            leg.SetPosition(1 - w - pad / W, 1 - h - pad / H)
            leg.SetPosition2(w, h)

    # --------------------------------------------------------------- Picking
    def _xy(self, pos):
        dpr = self.widget.devicePixelRatioF()
        return int(round(pos.x() * dpr)), int(round((self.widget.height() - pos.y()) * dpr)) - 1

    def eventFilter(self, obj, ev):
        t = ev.type()
        if self._sel is not None and t == QEvent.MouseMove and not ev.buttons():
            self._sel_hover(self._sel_pick(*self._xy(ev.position())))
            return False
        if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            self._press = ev.position()
        elif t == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton and self._press is not None:
            p0, p1 = self._press, ev.position()
            self._press = None
            if abs(p1.x() - p0.x()) + abs(p1.y() - p0.y()) <= 4:   # Klick, keine Drehung
                x, y = self._xy(p1)
                if self._sel is not None:
                    g = self._sel_pick(x, y)
                    d = self._sel["dirs"][g] if g >= 0 else None
                    self.hide_view_selector()
                    if d is not None:
                        self.look_from(d)
                    return False
                ctrl = bool(ev.modifiers() & Qt.ControlModifier)
                self._pick(x, y, ctrl)
        return False

    def _pick(self, x, y, ctrl=False):
        ren = self.plotter.renderer
        self._picker.InitializePickList()
        if self.mode == "result" and self.flow_probe is not None:
            acts = {n: self.plotter.actors.get(n) for n in ("flow_cut", "flow_wall")}
            acts = {n: a for n, a in acts.items() if a is not None and a.GetVisibility()}
            if not acts:
                return
            self._picker.PickFromListOn()
            for a in acts.values():
                self._picker.AddPickList(a)
            if not self._picker.Pick(x, y, 0, ren):
                return
            hit = self._picker.GetActor()
            name = next((n for n, a in acts.items() if a is hit), "")
            txt = self.flow_probe(name, np.array(self._picker.GetPickPosition()))
            if txt:
                self.probe.emit(txt)
            return
        actor = self._face_actor if self.mode == "geometry" else self._result_actor()
        if actor is None:
            return
        self._picker.PickFromListOn()
        self._picker.AddPickList(actor)
        if not self._picker.Pick(x, y, 0, ren):
            return
        cid = self._picker.GetCellId()
        if cid < 0:
            return
        if self.mode == "geometry":
            self.last_pick = np.array(self._picker.GetPickPosition())
            self.face_clicked.emit(int(self._face_of_cell[cid]), ctrl)
        else:
            self._probe(cid, np.array(self._picker.GetPickPosition()))

    # ------------------------------------------------------------- Ergebnis
    def _result_actor(self):
        return self.plotter.actors.get("result")

    def prepare_result(self, nodes, face_tris6: dict[int, np.ndarray]):
        self.flow_probe = None
        self._particles = None
        tris = tri6_to_tri3(np.vstack(list(face_tris6.values())))
        used = np.unique(tris)
        remap = np.full(nodes.shape[0], -1, dtype=np.int64)
        remap[used] = np.arange(used.size)
        self._result = {"ids": used, "tris": remap[tris], "X": nodes[used], "nodes": nodes}

    def show_result(self, scalars: np.ndarray, title: str, disp: np.ndarray | None = None,
                    scale: float = 0.0, show_undeformed: bool = False, banded: bool = True,
                    clim=None, show_edges=False, reset_camera=False, label_extrema=True, cmap=None,
                    scaling="none", anim="load", note=None, steps=None):
        """scaling: wie sich der Wert mit dem Lastfaktor aendert ("linear", "inverse", "none");
        anim: "load" (0 -> volle Last) oder "osc" (Eigenform schwingt)."""
        r = self._result
        if r is None:
            return
        cam = self.plotter.camera_position
        self._sel = None
        self.plotter.clear_actors()
        try:
            self.plotter.scalar_bars.clear()     # sonst bleibt die Farbskala registriert, aber unsichtbar
        except Exception:
            pass
        self.set_legend(None)
        self.mode = "result"
        ids = r["ids"]
        pts = r["X"].copy()
        if disp is not None and scale:
            pts += scale * disp[ids]
        poly = _polydata(pts, r["tris"])
        vals = scalars[ids]
        poly.point_data["value"] = vals
        r["poly"], r["vals"], r["disp"], r["scale"], r["title"] = poly, vals, disp, scale, title
        # große Verformung: Animation folgt den Laststufen (lams 0..1 bezogen auf den gezeigten Endzustand, U je Stufe)
        r["steps"] = None
        if steps is not None:
            lams, Us = steps
            r["steps"] = (np.asarray(lams, dtype=float), np.stack([U[ids] for U in Us]))
        lo, hi = (float(vals.min()), float(vals.max())) if clim is None else clim
        if clim is None and len(vals) > 1000:
            # einzelne Spitzen (Kerben, Einspannkanten) machten sonst das ganze Bauteil einfarbig
            top = float(np.percentile(vals, 99.9))
            if hi > 1.5 * top > lo:
                hi = top
                clip = f"Farbskala bis {hi:.4g} begrenzt: Werte darüber rot\n(einzelne Spitzen bis {vals.max():.4g})."
                note = f"{note}\n{clip}" if note else clip
        if hi - lo < 1e-30:
            hi = lo + 1e-30
        if scaling == "linear":          # Farbskala bleibt bei 0 verankert, damit f*Wert sichtbar waechst
            lo, hi = min(lo, 0.0), max(hi, 0.0)
        r["clim"], r["scaling"], r["anim"] = (lo, hi), scaling, anim
        self._phase = self.ANIM_FRAMES               # Anzeige startet bei voller Last / Amplitude
        self.plotter.add_mesh(
            poly, scalars="value", cmap=style.COLORMAP if cmap is None else cmap, clim=(lo, hi), n_colors=12 if banded else 256,
            smooth_shading=True, split_sharp_edges=True, show_edges=show_edges, edge_color=style.MESH_EDGE,
            specular=0.2, name="result",
            scalar_bar_args=dict(title=" ", color=style.VIEW_TEXT, fmt="%.4g", vertical=True,
                                 position_x=0.89, position_y=0.08, width=0.05, height=0.74,
                                 title_font_size=1, label_font_size=12, n_labels=7, shadow=False))
        self.plotter.add_text(tr(title), position="upper_right", font_size=11, color=style.VIEW_TEXT, name="title")
        if note:                                     # Hinweis zur Darstellung (z. B. lineare Rechnung, große Verformung)
            self.plotter.add_text(tr(note), position="upper_left", font_size=11, color="#E8A33D", name="note")
        if show_undeformed and disp is not None and scale:
            ref = _polydata(r["X"], r["tris"])
            self.plotter.add_mesh(ref.extract_feature_edges(30), color="#9aa3ad", opacity=0.6,
                                  line_width=1, name="undeformed")
        if label_extrema:
            imax, imin = int(np.argmax(vals)), int(np.argmin(vals))
            self.plotter.add_point_labels(
                np.array([pts[imax], pts[imin]]), [f"Max {vals[imax]:.4g}", f"Min {vals[imin]:.4g}"],
                font_size=13, text_color=style.VIEW_TEXT, shape_color=style.LEGEND_BG, shape_opacity=0.9,
                point_color=style.VIEW_TEXT, point_size=8, render_points_as_spheres=True,
                always_visible=True, name="extrema", shape="rounded_rect", margin=6)
        if reset_camera:
            self.view("iso")
        else:
            self.plotter.camera_position = cam
        self.plotter.render()

    def _probe(self, cid, pos):
        r = self._result
        if not r or "poly" not in r:
            return
        tri = r["tris"][cid]
        P = r["poly"].points[tri]
        k = int(np.argmin(np.linalg.norm(P - pos, axis=1)))
        node = int(r["ids"][tri[k]])
        v = r["vals"][tri[k]]
        x = r["nodes"][node]
        self.probe.emit(f"{r['title']}: {v:.5g}   an Knoten {node} ({x[0]:.2f}, {x[1]:.2f}, {x[2]:.2f}) mm")

    # ------------------------------------------------------------ Animation
    # Statik: Lastfaktor 0 -> 1 -> 0 (nur zwischen unbelastet und simulierter Last).
    # Linear: Spannungen/Verschiebungen wachsen proportional, der Sicherheitsfaktor mit 1/f.
    # Modal: Eigenform schwingt +/- (eine Schwingung hat keine "Last").
    ANIM_FRAMES = 48                     # Bilder je Halbzyklus

    def can_animate(self) -> bool:
        if self._particles is not None:
            return True
        r = self._result
        return bool(r and "poly" in r and r.get("disp") is not None)

    # Strömung: Teilchen wandern mit der echten Geschwindigkeit entlang der Stromlinien. Ein Durchlauf der
    # Zeitleiste (0..1) entspricht der Zeit `period` [s]; auf jeder Linie laufen PER_LINE Teilchen im Abstand
    # period/PER_LINE, sodass das Bild nahtlos weiterläuft.
    PER_LINE = 6

    def apply_theme(self):
        """Hintergrund, Achsenkreuz und Schrift auf das aktuelle Thema setzen (Szene zeichnet der Aufrufer neu)."""
        pv.global_theme.font.color = style.VIEW_TEXT
        self.plotter.set_background(style.VIEW_BG_BOTTOM, top=style.VIEW_BG_TOP)
        try:
            self.plotter.hide_axes()
        except Exception:  # noqa: BLE001
            pass
        self.plotter.add_axes(color=style.VIEW_TEXT, line_width=2)
        self.plotter.render()

    def set_particles(self, sl, color=None, size=9.0):
        """sl: Stromlinien (PolyData mit Punktfeld „IntegrationTime“ [s] oder None)."""
        import pyvista as pv
        color = color or style.VIEW_TEXT
        self._particles = None
        if sl is None or not sl.n_points or "IntegrationTime" not in sl.point_data:
            return False
        t = np.asarray(sl.point_data["IntegrationTime"], dtype=float)
        P = np.asarray(sl.points, dtype=float)
        lines, conn, i = [], np.asarray(sl.lines), 0
        while i < len(conn):
            n = int(conn[i])
            ids = conn[i + 1:i + 1 + n]
            i += n + 1
            if n < 2:
                continue
            tt = np.abs(t[ids] - t[ids[0]])
            ok = np.r_[True, np.diff(tt) > 0]           # streng steigend für np.interp
            if ok.sum() >= 2:
                lines.append((tt[ok], P[ids][ok]))
        if not lines:
            return False
        ends = np.array([ln[0][-1] for ln in lines])
        period = float(np.percentile(ends, 75))          # die meisten Linien sind in einem Durchlauf durch
        if not period > 0:
            return False
        poly = pv.PolyData(np.zeros((len(lines) * self.PER_LINE, 3)))
        self._particles = {"lines": lines, "period": period, "poly": poly, "f": 0.0}
        self._place_particles(0.0)
        self.plotter.add_mesh(poly, color=color, point_size=size, render_points_as_spheres=True,
                              name="flow_particles", pickable=False)
        return True

    @property
    def particle_period(self) -> float:
        return self._particles["period"] if self._particles else 0.0

    def _place_particles(self, f):
        pa = self._particles
        T, k = pa["period"], self.PER_LINE
        pts = np.full((len(pa["lines"]) * k, 3), np.nan)
        off = (f + np.arange(k) / k) % 1.0 * T
        for j, (tt, P) in enumerate(pa["lines"]):
            # Teilchen, die das Linienende erreicht haben, starten nach dem Durchlauf wieder vorn
            tj = off % max(tt[-1], 1e-12) if tt[-1] < T else off
            vis = tj <= tt[-1]
            q = np.c_[np.interp(tj, tt, P[:, 0]), np.interp(tj, tt, P[:, 1]), np.interp(tj, tt, P[:, 2])]
            q[~vis] = P[0]
            pts[j * k:(j + 1) * k] = q
        pa["poly"].points = pts
        pa["f"] = f

    def start_animation(self, fps=30):
        if self.can_animate():
            if self._result.get("anim") == "load" and self._phase == self.ANIM_FRAMES:
                self._phase = 0                         # von unbelastet aus starten
            self._anim.start(int(1000 / fps))

    def stop_animation(self):
        if self._anim.isActive():
            self._anim.stop()

    def is_animating(self) -> bool:
        return self._anim.isActive()

    def _anim_step(self):
        if not self.can_animate():
            self._anim.stop()
            return
        if self._particles is not None:                   # Strömung: durchlaufend, nicht hin und zurück
            f = (self._particles["f"] + 1.0 / (4 * self.ANIM_FRAMES)) % 1.0
            self.set_frame(f)
            self.frame_changed.emit(f)
            return
        self._phase = (self._phase + 1) % (2 * self.ANIM_FRAMES)
        k = self._phase
        f = k / self.ANIM_FRAMES if k <= self.ANIM_FRAMES else 2 - k / self.ANIM_FRAMES
        self.set_frame(f)
        self.frame_changed.emit(f)

    def set_frame(self, f: float):
        """Animationszustand 0..1 setzen (Zeitleiste)."""
        if self._particles is not None:
            self._place_particles(float(min(max(f, 0.0), 1.0)))
            self.plotter.render()
            return
        r = self._result
        if not r or "poly" not in r:
            return
        f = float(min(max(f, 0.0), 1.0))
        self._phase = int(round(f * self.ANIM_FRAMES))
        osc = r.get("anim") == "osc"
        amp = np.sin(np.pi * (f - 0.5)) if osc else f          # Modal: -1..+1
        if r.get("steps") is not None and r["scale"] and not osc:
            lams, Us = r["steps"]
            j = int(np.clip(np.searchsorted(lams, amp) - 1, 0, len(lams) - 2))
            t = (amp - lams[j]) / max(lams[j + 1] - lams[j], 1e-12)
            r["poly"].points = r["X"] + r["scale"] * ((1 - t) * Us[j] + t * Us[j + 1])
        elif r.get("disp") is not None and r["scale"]:
            r["poly"].points = r["X"] + (r["scale"] * amp) * r["disp"][r["ids"]]
        sc = r.get("scaling", "none")
        if sc == "linear":
            r["poly"].point_data["value"] = r["vals"] * f
        elif sc == "inverse":
            r["poly"].point_data["value"] = np.minimum(r["vals"] / max(f, 1e-9), r["clim"][1])
        for nm, act in self.plotter.actors.items():      # Max/Min gelten nur bei voller Last
            if nm.startswith("extrema"):
                act.SetVisibility(f > 0.999 or osc)
        self.plotter.render()

    @property
    def frame(self) -> float:
        if self._particles is not None:
            return self._particles["f"]
        return self._phase / self.ANIM_FRAMES if self._phase <= self.ANIM_FRAMES else 2 - self._phase / self.ANIM_FRAMES

    # ------------------------------------------------- Ansichtsauswahl (Leertaste)
    _SEL_LABELS = {(0, -1, 0): "Vorne", (0, 1, 0): "Hinten", (1, 0, 0): "Rechts", (-1, 0, 0): "Links",
                   (0, 0, 1): "Oben", (0, 0, -1): "Unten"}

    def view_selector_visible(self) -> bool:
        return self._sel is not None

    def toggle_view_selector(self):
        if self._sel is None:
            self.show_view_selector()
        else:
            self.hide_view_selector()

    def show_view_selector(self):
        """Wuerfel mit abgeflachten Kanten/Ecken um das Modell: 26 Blickrichtungen.
        Klick auf eine Flaeche dreht die Ansicht dorthin (wie die SolidWorks-Ansichtsauswahl)."""
        from scipy.spatial import ConvexHull
        main = self._face_actor if self.mode == "geometry" else self._result_actor()
        if main is None:
            return
        self.stop_animation()
        b = np.array(main.GetBounds()).reshape(3, 2)
        c = b.mean(1)
        h = 0.62 * float(np.linalg.norm(b[:, 1] - b[:, 0])) or 1.0
        a = 0.58                                              # Anteil der ebenen Wuerfelflaeche
        P = []
        for perm in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
            for s0 in (-1, 1):
                for s1 in (-a, a):
                    for s2 in (-a, a):
                        v = np.zeros(3)
                        v[perm[0]], v[perm[1]], v[perm[2]] = s0, s1, s2
                        P.append(v)
        P = np.array(P)
        hull = ConvexHull(P)
        n = hull.equations[:, :3]
        # Dreiecke nach Hullflaeche gruppieren (gleiche Normale)
        keys = np.round(np.sign(np.round(n, 3)) * (np.abs(n) > 1e-3), 0)
        groups, gid = {}, np.zeros(len(n), dtype=np.int32)
        for i, k in enumerate(map(tuple, keys.astype(int))):
            gid[i] = groups.setdefault(k, len(groups))
        dirs = np.zeros((len(groups), 3))
        for k, g in groups.items():
            dirs[g] = np.array(k, float) / np.linalg.norm(k)
        poly = pv.PolyData(c + h * P, np.hstack([np.full((len(hull.simplices), 1), 3), hull.simplices]).ravel())
        poly.cell_data["gid"] = gid
        base = np.tile(np.array([225, 230, 238, 34], np.uint8), (poly.n_cells, 1))   # RGBA je Zelle
        poly.cell_data["colors"] = base.copy()
        actor = self.plotter.add_mesh(poly, scalars="colors", rgba=True, lighting=False,
                                      name="vsel", pickable=True, show_scalar_bar=False)
        # Kanten zwischen den Gruppen
        e = np.vstack([hull.simplices[:, [0, 1]], hull.simplices[:, [1, 2]], hull.simplices[:, [2, 0]]])
        eg = np.concatenate([gid, gid, gid])
        e.sort(axis=1)
        key = e[:, 0] * 1000 + e[:, 1]
        border = []
        for kk in np.unique(key):
            if len(set(eg[key == kk])) > 1:
                border.append(e[key == kk][0])
        border = np.array(border)
        self.plotter.add_mesh(pv.PolyData(c + h * P, lines=np.hstack([np.full((len(border), 1), 2), border]).ravel()),
                              color="#D6DBE2", line_width=1.4, opacity=0.8, name="vsel_edges", pickable=False)
        lab_pts, lab_txt = [], []
        for k, txt in self._SEL_LABELS.items():
            lab_pts.append(c + 1.0 * h * np.array(k, float))
            lab_txt.append(tr(txt))
        self.plotter.add_point_labels(np.array(lab_pts), lab_txt, font_size=12, text_color=style.VIEW_TEXT,
                                      shape_color=style.LEGEND_BG, shape_opacity=0.75, show_points=False,
                                      always_visible=False, name="vsel_labels", shape="rounded_rect", margin=3)
        self._sel = {"poly": poly, "actor": actor, "dirs": dirs, "base": base, "hover": -1, "center": c, "h": h}
        self.widget.setMouseTracking(True)
        self.plotter.reset_camera()            # ganzer Wuerfel sichtbar (wie SolidWorks: herauszoomen)
        self.plotter.render()

    def hide_view_selector(self):
        if self._sel is None:
            return
        for nm in ("vsel", "vsel_edges", "vsel_labels"):
            self.plotter.remove_actor(nm, render=False)
        self._sel = None
        self.plotter.reset_camera()            # wieder auf das Modell einpassen
        self.plotter.render()

    def _sel_pick(self, x, y) -> int:
        s = self._sel
        self._picker.InitializePickList()
        self._picker.PickFromListOn()
        self._picker.AddPickList(s["actor"])
        if not self._picker.Pick(x, y, 0, self.plotter.renderer):
            return -1
        cid = self._picker.GetCellId()
        return int(s["poly"].cell_data["gid"][cid]) if cid >= 0 else -1

    def _sel_hover(self, g):
        s = self._sel
        if s is None or g == s["hover"]:
            return
        s["hover"] = g
        col = s["base"].copy()
        if g >= 0:
            col[s["poly"].cell_data["gid"] == g] = (89, 178, 51, 150)
        s["poly"].cell_data["colors"] = col
        self.plotter.render()

    def look_from(self, d, animate=True):
        """Kamera blickt aus Richtung d (Einheitsvektor vom Modell zur Kamera)."""
        cam = self.plotter.camera
        fp = np.array(cam.focal_point)
        dist = float(np.linalg.norm(np.array(cam.position) - fp)) or 1.0
        d = np.asarray(d, float) / np.linalg.norm(d)
        up = np.array([0.0, 1.0, 0.0]) if abs(d[2]) > 0.99 else np.array([0.0, 0.0, 1.0])
        p0, u0 = np.array(cam.position) - fp, np.array(cam.up)
        steps = 10 if animate else 1
        for i in range(1, steps + 1):
            t = i / steps
            t = t * t * (3 - 2 * t)
            v = (1 - t) * p0 / dist + t * d
            v /= np.linalg.norm(v) or 1.0
            cam.position = fp + v * dist
            u = (1 - t) * u0 + t * up
            cam.up = u / (np.linalg.norm(u) or 1.0)
            if i < steps:
                self.plotter.render()
                from PySide6.QtWidgets import QApplication
                QApplication.processEvents()
        self.plotter.reset_camera()
        self.plotter.render()

    # ----------------------------------------------------------- Kamera
    # ----------------------------------------------------------- Projektion
    def set_projection(self, parallel: bool):
        """Perspektivisch (Fluchtpunkt) oder parallel/orthografisch (masshaltig, wie Zeichnungsansichten)."""
        self.parallel = bool(parallel)
        if self.parallel:
            self.plotter.enable_parallel_projection()     # Massstab wird so gesetzt, dass die Groesse bleibt
        else:
            self.plotter.disable_parallel_projection()
        self.plotter.render()

    def _keep_projection(self):
        cam = self.plotter.camera
        if bool(cam.parallel_projection) != self.parallel:
            cam.parallel_projection = self.parallel

    def view(self, name):
        self.hide_view_selector()
        p = self.plotter
        {"iso": p.view_isometric, "front": p.view_xz, "back": lambda: p.view_xz(negative=True),
         "top": p.view_xy, "bottom": lambda: p.view_xy(negative=True), "right": p.view_yz,
         "left": lambda: p.view_yz(negative=True)}.get(name, p.view_isometric)()
        self._keep_projection()
        p.reset_camera()
        p.render()

    def screenshot(self, path):
        self.plotter.screenshot(path, transparent_background=False)

    def clear(self):
        self.stop_animation()
        self._sel = None
        self.plotter.clear_actors()
        self._face_poly = None
        self._result = None
        self.flow_probe = None
        self._particles = None
        self.plotter.render()

    def close(self):
        self.stop_animation()
        self.plotter.close()
