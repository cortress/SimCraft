"""3D-Ansicht: Geometrie mit Flaechenauswahl, Ergebnisdarstellung, Animation."""
from __future__ import annotations

import numpy as np
import pyvista as pv
import vtk
from pyvistaqt import QtInteractor
from PySide6.QtCore import Signal, QTimer, QObject, QEvent, Qt

from . import style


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

    def __init__(self, parent=None):
        super().__init__(parent)
        pv.global_theme.font.color = "white"
        self.plotter = QtInteractor(parent, auto_update=False)
        self.widget = self.plotter.interactor
        self.plotter.set_background(style.VIEW_BG_BOTTOM, top=style.VIEW_BG_TOP)
        self.plotter.enable_anti_aliasing("ssaa")
        self.plotter.add_axes(color="white", line_width=2)
        self.mode = "geometry"
        self._face_poly = None
        self._face_actor = None
        self._face_of_cell = None
        self._colors_base = None
        self._result = None
        self._picker = vtk.vtkCellPicker()
        self._picker.SetTolerance(0.0005)
        self.last_pick = None
        self._press = None
        self.widget.installEventFilter(self)
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._anim_step)
        self._phase = 0.0

    # ------------------------------------------------------------ Geometrie
    def show_faces(self, points: np.ndarray, face_tris: dict[int, np.ndarray], show_edges=False,
                   reset_camera=True):
        """face_tris: Flaeche -> Dreiecke (n,3) mit Indizes in points."""
        self.stop_animation()
        self.plotter.clear_actors()
        self.mode = "geometry"
        self._result = None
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
                self.plotter.add_mesh(edges, color="#0B0B0C", line_width=1.6, name="edges")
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
        labels = [[t, [c / 255 for c in rgb]] for t, rgb in entries]
        w = min(0.26, 0.03 + 0.0068 * max(len(t) for t, _ in entries))
        self.plotter.add_legend(labels, bcolor=style.LEGEND_BG, border=False, face="circle",
                                loc="upper right", size=(w, 0.032 * len(entries) + 0.015),
                                background_opacity=0.9)

    # --------------------------------------------------------------- Picking
    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            self._press = ev.position()
        elif t == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton and self._press is not None:
            p0, p1 = self._press, ev.position()
            self._press = None
            if abs(p1.x() - p0.x()) + abs(p1.y() - p0.y()) <= 4:   # Klick, keine Drehung
                dpr = self.widget.devicePixelRatioF()
                x = int(round(p1.x() * dpr))
                y = int(round((self.widget.height() - p1.y()) * dpr)) - 1
                ctrl = bool(ev.modifiers() & Qt.ControlModifier)
                self._pick(x, y, ctrl)
        return False

    def _pick(self, x, y, ctrl=False):
        ren = self.plotter.renderer
        self._picker.InitializePickList()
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
        tris = tri6_to_tri3(np.vstack(list(face_tris6.values())))
        used = np.unique(tris)
        remap = np.full(nodes.shape[0], -1, dtype=np.int64)
        remap[used] = np.arange(used.size)
        self._result = {"ids": used, "tris": remap[tris], "X": nodes[used], "nodes": nodes}

    def show_result(self, scalars: np.ndarray, title: str, disp: np.ndarray | None = None,
                    scale: float = 0.0, show_undeformed: bool = False, banded: bool = True,
                    clim=None, show_edges=False, reset_camera=False, label_extrema=True, cmap=None):
        r = self._result
        if r is None:
            return
        cam = self.plotter.camera_position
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
        lo, hi = (float(vals.min()), float(vals.max())) if clim is None else clim
        if hi - lo < 1e-30:
            hi = lo + 1e-30
        self.plotter.add_mesh(
            poly, scalars="value", cmap=style.COLORMAP if cmap is None else cmap, clim=(lo, hi), n_colors=12 if banded else 256,
            smooth_shading=True, split_sharp_edges=True, show_edges=show_edges, edge_color="#1a1a1a",
            specular=0.2, name="result",
            scalar_bar_args=dict(title=" ", color="white", fmt="%.4g", vertical=True,
                                 position_x=0.89, position_y=0.08, width=0.05, height=0.74,
                                 title_font_size=1, label_font_size=12, n_labels=7, shadow=False))
        self.plotter.add_text(title, position="upper_right", font_size=11, color="white", name="title")
        if show_undeformed and disp is not None and scale:
            ref = _polydata(r["X"], r["tris"])
            self.plotter.add_mesh(ref.extract_feature_edges(30), color="#9aa3ad", opacity=0.6,
                                  line_width=1, name="undeformed")
        if label_extrema:
            imax, imin = int(np.argmax(vals)), int(np.argmin(vals))
            self.plotter.add_point_labels(
                np.array([pts[imax], pts[imin]]), [f"Max {vals[imax]:.4g}", f"Min {vals[imin]:.4g}"],
                font_size=13, text_color="white", shape_color="#18191C", shape_opacity=0.9,
                point_color="white", point_size=8, render_points_as_spheres=True,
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
    def start_animation(self, fps=30):
        if self._result and self._result.get("disp") is not None:
            self._phase = 0.0
            self._anim.start(int(1000 / fps))

    def stop_animation(self):
        if self._anim.isActive():
            self._anim.stop()
            r = self._result
            if r and "poly" in r and r.get("disp") is not None:
                r["poly"].points = r["X"] + r["scale"] * r["disp"][r["ids"]]
                self.plotter.render()

    def _anim_step(self):
        r = self._result
        if not r or "poly" not in r:
            return
        self._phase += 2 * np.pi / 40
        f = np.sin(self._phase)
        r["poly"].points = r["X"] + (r["scale"] * f) * r["disp"][r["ids"]]
        self.plotter.render()

    # ----------------------------------------------------------- Kamera
    def view(self, name):
        p = self.plotter
        {"iso": p.view_isometric, "front": p.view_xz, "back": lambda: p.view_xz(negative=True),
         "top": p.view_xy, "bottom": lambda: p.view_xy(negative=True), "right": p.view_yz,
         "left": lambda: p.view_yz(negative=True)}.get(name, p.view_isometric)()
        p.reset_camera()
        p.render()

    def screenshot(self, path):
        self.plotter.screenshot(path, transparent_background=False)

    def clear(self):
        self.stop_animation()
        self.plotter.clear_actors()
        self._face_poly = None
        self._result = None
        self.plotter.render()

    def close(self):
        self.stop_animation()
        self.plotter.close()
