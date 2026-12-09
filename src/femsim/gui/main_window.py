"""Hauptfenster der FEMSim-Oberflaeche."""
from __future__ import annotations

import json
import os
import time
import traceback
from dataclasses import replace

import numpy as np
from PySide6.QtCore import Qt, QThread, Signal, QSize
from PySide6.QtGui import QAction, QKeySequence, QColor
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QFrame, QLabel, QPushButton, QToolButton, QHBoxLayout, QVBoxLayout,
    QGridLayout, QComboBox, QListWidget, QListWidgetItem, QDoubleSpinBox, QSpinBox, QCheckBox,
    QLineEdit, QFileDialog, QMessageBox, QMenu, QSplitter, QScrollArea, QTabWidget,
    QTableWidget, QTableWidgetItem, QPlainTextEdit, QProgressBar, QHeaderView, QSizePolicy,
    QGraphicsDropShadowEffect, QFormLayout,
)

from .. import __version__
from .. import geometry as geom
from ..cad_import import open_cad, FILE_FILTER, ImportError_, find_solidcraft_cli
from ..materials import LIBRARY, Material
from ..model import Study, BC, BC_TYPES, FACE_TYPES, STATIC, MODAL, THERMAL, STUDY_NAMES
from ..solver import FEModel, solve, SolverError, Result
from .. import elements as el
from . import style
from .icons import icon
from .viewer import Viewer, tri6_to_tri3

UNITS = {
    "Verschiebung": "mm", "Von-Mises-Spannung": "MPa", "Hauptspannung": "MPa", "σ": "MPa", "τ": "MPa",
    "Temperatur": "°C", "Wärmestromdichte": "W/m²", "Sicherheitsfaktor": "–",
    "Layer: Normalspannung": "MPa", "Layer: Schubspannung": "MPa",
}


def unit_for(name: str, kind: str) -> str:
    if kind == MODAL and name.startswith("Verschiebung"):
        return "relativ"
    for k, u in UNITS.items():
        if k in name:
            return u
    return ""


# =================================================================== Worker
class Worker(QThread):
    log = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.done.emit(self.fn(*self.args, log=self.log.emit))
        except (SolverError, ImportError_, ValueError) as ex:
            self.failed.emit(str(ex))
        except Exception as ex:  # noqa: BLE001
            self.failed.emit(f"{type(ex).__name__}: {ex}\n\n{traceback.format_exc()[-1500:]}")


# ============================================================== Bausteine
class GlowHost(QWidget):
    """Zeichnet einen weichen, mehrschichtigen Panel-Glow um ein Kind-Widget,
    ohne es (wie QGraphicsEffect) in ein unscharfes Zwischenbild zu rendern."""

    def __init__(self, child: QWidget, radius: int, spread: int = 10):
        super().__init__()
        self.radius, self.spread = radius, spread
        lay = QVBoxLayout(self)
        lay.setContentsMargins(spread, spread // 2, spread, spread)
        lay.addWidget(child)
        self.child = child

    def paintEvent(self, e):
        from PySide6.QtGui import QPainter, QPainterPath
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        g = self.child.geometry()
        c = QColor(style.WARM_GLOW)
        for i in range(self.spread, 0, -1):
            a = int(c.alpha() * (1 - i / (self.spread + 1)) ** 2 * 0.35)
            p.setBrush(QColor(c.red(), c.green(), c.blue(), a))
            r = g.adjusted(-i, -i, i, i)
            path = QPainterPath()
            path.addRoundedRect(r, self.radius + i, self.radius + i)
            p.drawPath(path)
        p.end()


def card(title: str | None = None, glow=False) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(style.PAD_CARD + 8, 14, style.PAD_CARD + 8, 14)
    lay.setSpacing(8)
    if title:
        t = QLabel(title)
        t.setProperty("class", "cardTitle")
        lay.addWidget(t)
    if glow:
        sh = QGraphicsDropShadowEffect(f)
        sh.setBlurRadius(36)
        sh.setOffset(0, 0)
        sh.setColor(style.WARM_GLOW)
        f.setGraphicsEffect(sh)
    return f, lay


def hint(text: str) -> QLabel:
    l = QLabel(text)
    l.setProperty("class", "hint")
    l.setWordWrap(True)
    return l


def button(text, icon_name=None, primary=False, round_=False, tip=None) -> QPushButton:
    b = QPushButton("" if round_ else text)
    if icon_name:
        b.setIcon(icon(icon_name, "#0B0B0C" if primary else "#FFFFFF"))
        b.setIconSize(QSize(16, 16))
    if primary:
        b.setObjectName("primary")
    if round_:
        b.setProperty("class", "round")
        b.setToolTip(tip or text)
    elif tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def dspin(lo, hi, val, dec=3, suffix="", step=1.0) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setValue(val)
    s.setSingleStep(step)
    if suffix:
        s.setSuffix(" " + suffix)
    s.setKeyboardTracking(False)
    return s


# ============================================================ Hauptfenster
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"FEMSim {__version__}")
        self.resize(1600, 960)
        self.cad_path = ""
        self.geo = None
        self.mesh = None
        self.fe: FEModel | None = None
        self.preview = None              # (points, {face: tris3})
        self.studies: list[Study] = [Study(STATIC, name="Statik 1")]
        self.results: dict[int, Result] = {}
        self.cur = 0
        self.selection: set[int] = set()
        self.worker: Worker | None = None
        self.project_path = ""
        self._t0 = 0.0
        self._build()
        self._refresh_study()
        self._set_status("Bereit – CAD-Datei öffnen")
        self.log(f"FEMSim {__version__} – {os.cpu_count()} logische Prozessoren verfügbar")
        cli = find_solidcraft_cli()
        self.log(f"SolidCraft-CLI: {cli or 'nicht gefunden (Einstellungen › Pfad setzen)'}")
        # Numba-Kernel im Hintergrund vorkompilieren (beim allerersten Start ~20 s, sonst < 1 s)
        from ..solver import warmup
        self._warm = Worker(lambda log: warmup(log))
        self._warm.log.connect(self.log)
        self._warm.failed.connect(lambda m: self.log(f"Vorkompilieren: {m.splitlines()[0]}"))
        self._warm.start()

    # ------------------------------------------------------------ Aufbau
    def _build(self):
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(12)
        root.addWidget(GlowHost(self._build_topbar(), radius=30))

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(10)
        root.addWidget(split, 1)
        split.addWidget(self._build_left())

        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(10)
        vf = QFrame()
        vf.setObjectName("card")
        vl = QVBoxLayout(vf)
        vl.setContentsMargins(1, 1, 1, 1)
        self.viewer = Viewer(vf)
        vl.addWidget(self.viewer.widget)
        self.viewer.face_clicked.connect(self._on_face_clicked)
        self.viewer.probe.connect(lambda s: self.probe_label.setText(s))
        cl.addWidget(vf, 1)
        cl.addWidget(self._build_viewbar())
        cl.addWidget(self._build_resultbar())
        split.addWidget(center)
        split.addWidget(self._build_right())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([360, 1000, 340])

        for seq, fn in ((QKeySequence.Open, self.open_cad_dialog), (QKeySequence.Save, self.save_project),
                        (QKeySequence("F5"), self.run_solve), (QKeySequence("Esc"), self._clear_selection)):
            a = QAction(self)
            a.setShortcut(seq)
            a.triggered.connect(fn)
            self.addAction(a)

    def _build_topbar(self):
        bar = QFrame()
        bar.setObjectName("topbar")
        bar.setFixedHeight(60)
        l = QHBoxLayout(bar)
        l.setContentsMargins(26, 0, 14, 0)   # Pill: seitlich gleicher Abstand wie oben/unten
        l.setSpacing(8)
        b1 = QLabel("FEM")
        b1.setObjectName("brand")
        b2 = QLabel("Sim")
        b2.setObjectName("brandAccent")
        l.addWidget(b1)
        l.addWidget(b2)
        l.addSpacing(18)
        self.btn_open = button("CAD öffnen", "open", tip="STEP, IGES, BREP, SolidCraft (.sc) – Strg+O")
        self.btn_open.clicked.connect(self.open_cad_dialog)
        pm = QToolButton()
        pm.setText("Projekt")
        pm.setIcon(icon("project"))
        pm.setIconSize(QSize(16, 16))
        pm.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        pm.setPopupMode(QToolButton.InstantPopup)
        pm.setCursor(Qt.PointingHandCursor)
        m = QMenu(pm)
        m.addAction("Projekt öffnen …", self.open_project)
        m.addAction("Projekt speichern", self.save_project)
        m.addAction("Projekt speichern unter …", lambda: self.save_project(ask=True))
        m.addSeparator()
        m.addAction("Pfad zu SolidCraft festlegen …", self.set_solidcraft_path)
        m.addSeparator()
        m.addAction("Über FEMSim", self.about)
        pm.setMenu(m)
        self.btn_mesh = button("Vernetzen", "mesh")
        self.btn_mesh.clicked.connect(self.run_mesh)
        self.btn_solve = button("Rechnen", "play", primary=True, tip="F5")
        self.btn_solve.clicked.connect(self.run_solve)
        for w in (self.btn_open, pm, self.btn_mesh, self.btn_solve):
            l.addWidget(w)
        l.addStretch(1)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedWidth(120)
        self.progress.hide()
        l.addWidget(self.progress)
        self.status = QLabel()
        self.status.setObjectName("status")
        l.addWidget(self.status)
        cores = QLabel(f"{os.cpu_count()} Threads")
        cores.setProperty("class", "badge")
        l.addWidget(cores)
        return bar

    def _build_left(self):
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setMinimumWidth(350)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(12)
        sc.setWidget(w)

        # --- Studie
        c, cl = card("Studie")
        row = QHBoxLayout()
        self.cmb_study = QComboBox()
        self.cmb_study.currentIndexChanged.connect(self._on_study_changed)
        row.addWidget(self.cmb_study, 1)
        add = QPushButton()
        add.setProperty("class", "round")
        add.setIcon(icon("plus"))
        add.setIconSize(QSize(16, 16))
        add.setToolTip("Neue Studie")
        am = QMenu(add)
        for k in (STATIC, MODAL, THERMAL):
            am.addAction(STUDY_NAMES[k], lambda k=k: self.new_study(k))
        add.clicked.connect(lambda: am.exec(add.mapToGlobal(add.rect().bottomLeft())))
        dele = button("", "trash", round_=True, tip="Studie löschen")
        dele.clicked.connect(self.delete_study)
        row.addWidget(add)
        row.addWidget(dele)
        cl.addLayout(row)
        self.lbl_study_kind = hint("")
        cl.addWidget(self.lbl_study_kind)
        lay.addWidget(c)

        # --- Werkstoff
        c, cl = card("Werkstoff")
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        g.addWidget(QLabel("Körper"), 0, 0)
        self.cmb_body = QComboBox()
        self.cmb_body.currentIndexChanged.connect(self._refresh_material)
        g.addWidget(self.cmb_body, 0, 1)
        g.addWidget(QLabel("Werkstoff"), 1, 0)
        self.cmb_mat = QComboBox()
        self.cmb_mat.setMaxVisibleItems(25)
        self._fill_material_combo()
        self.cmb_mat.activated.connect(self._on_material_chosen)
        g.addWidget(self.cmb_mat, 1, 1)
        g.addWidget(QLabel("Druckrichtung"), 2, 0)
        self.lbl_build = g.itemAtPosition(2, 0).widget()
        self.cmb_build = QComboBox()
        self.cmb_build.addItems(["X  (Layer in YZ-Ebene)", "Y  (Layer in XZ-Ebene)", "Z  (Layer in XY-Ebene)"])
        self.cmb_build.setCurrentIndex(2)
        self.cmb_build.setToolTip("Aufbaurichtung beim Drucken im Koordinatensystem des CAD-Modells.\n"
                                  "Die Layer liegen senkrecht dazu.")
        self.cmb_build.currentIndexChanged.connect(self._on_build_axis)
        g.addWidget(self.cmb_build, 2, 1)
        cl.addLayout(g)
        f = QFormLayout()
        f.setHorizontalSpacing(8)
        f.setVerticalSpacing(4)
        self.mat_form = f
        self.mat_fields = {}
        self.mat_labels = {}
        for key, lab, lo, hi, dec, suf in (("E", "E-Modul", 1, 1e7, 0, "MPa"),
                                           ("E_z", "E-Modul quer (Z)", 1, 1e7, 0, "MPa"),
                                           ("nu", "Querdehnzahl ν", 0, 0.499, 3, ""),
                                           ("rho", "Dichte", 1, 1e5, 0, "kg/m³"),
                                           ("yield_strength", "Streckgrenze", 0, 1e5, 1, "MPa"),
                                           ("strength_z", "Layer-Zugfestigkeit", 0, 1e5, 1, "MPa"),
                                           ("shear_z", "Layer-Schubfestigkeit", 0, 1e5, 1, "MPa"),
                                           ("k", "Wärmeleitfähigkeit", 0.001, 1e4, 3, "W/(m·K)"),
                                           ("alpha", "Wärmeausdehnung", 0, 1e-3, 8, "1/K")):
            s = dspin(lo, hi, 0, dec, suf)
            s.valueChanged.connect(lambda v, key=key: self._on_material_edited(key, v))
            l = QLabel(lab)
            f.addRow(l, s)
            self.mat_fields[key] = s
            self.mat_labels[key] = l
        cl.addLayout(f)
        self.lbl_print_hint = hint("3D-Druck-Richtwerte für 100 % Füllung, 0,2 mm Layer. Layerhaftung hängt stark "
                                   "von Düsentemperatur, Kühlung und Trocknung ab – eigene Zugproben sind genauer.")
        cl.addWidget(self.lbl_print_hint)
        lay.addWidget(c)

        # --- Randbedingungen
        c, cl = card("Randbedingungen & Lasten")
        row = QHBoxLayout()
        self.btn_add_bc = QToolButton()
        self.btn_add_bc.setText("Hinzufügen")
        self.btn_add_bc.setIcon(icon("plus"))
        self.btn_add_bc.setIconSize(QSize(16, 16))
        self.btn_add_bc.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_add_bc.setPopupMode(QToolButton.InstantPopup)
        self.btn_add_bc.setCursor(Qt.PointingHandCursor)
        self.menu_bc = QMenu(self.btn_add_bc)
        self.btn_add_bc.setMenu(self.menu_bc)
        row.addWidget(self.btn_add_bc)
        row.addStretch(1)
        rm = button("", "trash", round_=True, tip="Ausgewählte Randbedingung löschen")
        rm.clicked.connect(self.delete_bc)
        row.addWidget(rm)
        cl.addLayout(row)
        self.lst_bc = QListWidget()
        self.lst_bc.setMinimumHeight(120)
        self.lst_bc.currentRowChanged.connect(self._on_bc_selected)
        self.lst_bc.itemChanged.connect(self._on_bc_item_changed)
        cl.addWidget(self.lst_bc)
        self.lbl_sel = hint("Flächen im 3D-Fenster anklicken. Ist eine Randbedingung markiert, "
                            "werden die Flächen direkt ihr zugeordnet.")
        cl.addWidget(self.lbl_sel)
        self.bc_editor = QWidget()
        self.bc_form = QFormLayout(self.bc_editor)
        self.bc_form.setContentsMargins(0, 4, 0, 0)
        self.bc_form.setHorizontalSpacing(8)
        self.bc_form.setVerticalSpacing(6)
        cl.addWidget(self.bc_editor)
        lay.addWidget(c)

        # --- Modal
        self.card_modal, cl = card("Modalanalyse")
        f = QFormLayout()
        self.sp_modes = QSpinBox()
        self.sp_modes.setRange(1, 200)
        self.sp_modes.setValue(6)
        self.sp_modes.valueChanged.connect(lambda v: setattr(self.study, "n_modes", v))
        self.sp_shift = dspin(0, 1e7, 0, 1, "Hz")
        self.sp_shift.valueChanged.connect(lambda v: setattr(self.study, "modal_shift_hz", v))
        f.addRow(QLabel("Anzahl Moden"), self.sp_modes)
        f.addRow(QLabel("Ab Frequenz"), self.sp_shift)
        cl.addLayout(f)
        cl.addWidget(hint("Ohne Lagerung werden auch die 6 Starrkörpermoden (≈ 0 Hz) gefunden."))
        lay.addWidget(self.card_modal)

        # --- Netz
        c, cl = card("Netz")
        f = QFormLayout()
        self.chk_auto = QCheckBox("Automatisch")
        self.chk_auto.setChecked(True)
        self.sp_size = dspin(0.001, 1e6, 5.0, 3, "mm")
        self.sp_size.setEnabled(False)
        self.chk_auto.toggled.connect(lambda on: self.sp_size.setEnabled(not on))
        self.sp_curv = QSpinBox()
        self.sp_curv.setRange(0, 60)
        self.sp_curv.setValue(12)
        self.sp_fine = QComboBox()
        self.sp_fine.addItems(["Grob", "Mittel", "Fein", "Sehr fein"])
        self.sp_fine.setCurrentIndex(1)
        f.addRow(self.chk_auto, self.sp_fine)
        f.addRow(QLabel("Elementgröße"), self.sp_size)
        f.addRow(QLabel("Elemente je 360° Krümmung"), self.sp_curv)
        cl.addLayout(f)
        self.chk_mesh_edges = QCheckBox("Netzlinien anzeigen")
        self.chk_mesh_edges.toggled.connect(lambda _: self._show_geometry(reset_camera=False))
        cl.addWidget(self.chk_mesh_edges)
        self.lbl_mesh = hint("Noch kein Netz.")
        cl.addWidget(self.lbl_mesh)
        lay.addWidget(c)
        lay.addStretch(1)
        return sc

    def _build_viewbar(self):
        bar = QFrame()
        bar.setObjectName("card")
        l = QHBoxLayout(bar)
        l.setContentsMargins(10, 6, 10, 6)
        l.setSpacing(6)
        for name, tip in (("iso", "Isometrisch"), ("front", "Vorne"), ("top", "Oben"), ("fit", "Einpassen")):
            b = button("", name, round_=True, tip=tip)
            b.clicked.connect(lambda _=False, n=name: self.viewer.view(n) if n != "fit"
                              else (self.viewer.plotter.reset_camera(), self.viewer.plotter.render()))
            l.addWidget(b)
        b = button("", "front", round_=True, tip="Rechts")
        b.clicked.connect(lambda: self.viewer.view("right"))
        l.addWidget(b)
        clr = button("Auswahl leeren", "clear", tip="Esc")
        clr.clicked.connect(self._clear_selection)
        l.addWidget(clr)
        self.btn_geo = button("Geometrie", "select", tip="Zur Geometrie / Randbedingungen")
        self.btn_geo.clicked.connect(lambda: self._show_geometry(reset_camera=False))
        l.addWidget(self.btn_geo)
        self.probe_label = QLabel("")
        self.probe_label.setProperty("class", "hint")
        l.addWidget(self.probe_label, 1)
        shot = button("", "camera", round_=True, tip="Bild speichern")
        shot.clicked.connect(self.save_screenshot)
        l.addWidget(shot)
        return bar

    def _build_resultbar(self):
        bar = QFrame()
        bar.setObjectName("card")
        self.resultbar = bar
        l = QHBoxLayout(bar)
        l.setContentsMargins(14, 8, 10, 8)
        l.setSpacing(8)
        t = QLabel("Ergebnis")
        t.setProperty("class", "cardTitle")
        l.addWidget(t)
        self.cmb_field = QComboBox()
        self.cmb_field.setMinimumWidth(250)
        self.cmb_field.currentIndexChanged.connect(lambda _: self._show_result())
        l.addWidget(self.cmb_field)
        self.cmb_mode = QComboBox()
        self.cmb_mode.setMinimumWidth(170)
        self.cmb_mode.hide()
        self.cmb_mode.currentIndexChanged.connect(lambda _: self._show_result())
        l.addWidget(self.cmb_mode)
        l.addWidget(QLabel("Verformung"))
        self.cmb_scale = QComboBox()
        self.cmb_scale.addItems(["Automatisch", "Unverformt", "1 : 1", "10 ×", "100 ×", "1000 ×"])
        self.cmb_scale.currentIndexChanged.connect(lambda _: self._show_result())
        l.addWidget(self.cmb_scale)
        self.chk_undeformed = QCheckBox("Umriss")
        self.chk_undeformed.toggled.connect(lambda _: self._show_result())
        l.addWidget(self.chk_undeformed)
        self.chk_banded = QCheckBox("Stufen")
        self.chk_banded.setChecked(True)
        self.chk_banded.toggled.connect(lambda _: self._show_result())
        l.addWidget(self.chk_banded)
        self.chk_redges = QCheckBox("Netz")
        self.chk_redges.toggled.connect(lambda _: self._show_result())
        l.addWidget(self.chk_redges)
        l.addStretch(1)
        self.btn_anim = button("Animieren", "anim")
        self.btn_anim.setCheckable(True)
        self.btn_anim.toggled.connect(self._toggle_anim)
        l.addWidget(self.btn_anim)
        exp = button("Export", "export", tip="Ergebnis als VTU (ParaView) oder CSV")
        em = QMenu(exp)
        em.addAction("VTU für ParaView …", self.export_vtu)
        em.addAction("Knotenwerte als CSV …", self.export_csv)
        exp.clicked.connect(lambda: em.exec(exp.mapToGlobal(exp.rect().bottomLeft())))
        l.addWidget(exp)
        bar.setEnabled(False)
        return bar

    def _build_right(self):
        w = QFrame()
        w.setObjectName("card")
        w.setMinimumWidth(300)
        l = QVBoxLayout(w)
        l.setContentsMargins(12, 12, 12, 12)
        tabs = QTabWidget()
        self.tbl_summary = QTableWidget(0, 2)
        self.tbl_summary.horizontalHeader().setVisible(False)
        self.tbl_summary.verticalHeader().setVisible(False)
        self.tbl_summary.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_summary.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tbl_summary.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl_summary.setWordWrap(True)
        self.tbl_summary.setShowGrid(False)
        self.tbl_summary.setAlternatingRowColors(True)
        tabs.addTab(self.tbl_summary, "Ergebnis")
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        tabs.addTab(self.txt_log, "Protokoll")
        l.addWidget(tabs)
        return w

    # ------------------------------------------------------------- Helfer
    @property
    def study(self) -> Study:
        return self.studies[self.cur]

    def log(self, s: str):
        self.txt_log.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {s}")

    def _set_status(self, s, busy=False):
        dot = "#E5C23D" if busy else style.ACCENT
        self.status.setText(f"<span style='color:{dot}'>●</span>&nbsp;{s}")
        self.progress.setVisible(busy)

    def _error(self, title, msg):
        self._set_status("Fehler")
        self.log(f"FEHLER: {msg.splitlines()[0] if msg else title}")
        QMessageBox.critical(self, title, msg)

    def _busy(self) -> bool:
        if self._warm.isRunning():
            self._set_status("Löser wird vorbereitet …", busy=True)
            self._warm.wait()
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Bitte warten", "Es läuft gerade eine Berechnung.")
            return True
        return False

    def _start(self, fn, args, on_done, status):
        self._set_status(status, busy=True)
        for b in (self.btn_open, self.btn_mesh, self.btn_solve):
            b.setEnabled(False)
        self._t0 = time.perf_counter()
        self.worker = Worker(fn, *args)
        self.worker.log.connect(self.log)
        self.worker.done.connect(on_done)
        self.worker.failed.connect(lambda m: self._error("Fehler", m))
        self.worker.finished.connect(self._worker_finished)
        self.worker.start()

    def _worker_finished(self):
        for b in (self.btn_open, self.btn_mesh, self.btn_solve):
            b.setEnabled(True)
        self.progress.hide()

    # =========================================================== Datei
    def open_cad_dialog(self):
        if self._busy():
            return
        p, _ = QFileDialog.getOpenFileName(self, "CAD-Datei öffnen", os.path.dirname(self.cad_path), FILE_FILTER)
        if p:
            self.load_cad(p, keep_studies=False)

    def load_cad(self, path, keep_studies=False, then=None):
        def job(path, log):
            geo, src = open_cad(path, log=log)
            size = geo.diagonal / 60
            pts, ftris = geom.face_triangulation(size=size)
            return geo, src, pts, ftris

        def done(r):
            geo, src, pts, ftris = r
            self.geo, self.cad_path = geo, geo.path
            self.mesh = self.fe = None
            self.results.clear()
            self.preview = (pts, ftris)
            if not keep_studies:
                self.studies = [Study(STATIC, name="Statik 1")]
                self.cur = 0
            for s in self.studies:
                s.cad_path = geo.path
            self.selection.clear()
            self.setWindowTitle(f"FEMSim – {os.path.basename(geo.path)}")
            x0, y0, z0, x1, y1, z1 = geo.bbox
            self.log(f"Geladen: {os.path.basename(geo.path)} – {len(geo.volumes)} Körper, {len(geo.faces)} Flächen, "
                     f"{x1 - x0:.2f} × {y1 - y0:.2f} × {z1 - z0:.2f} mm")
            self.lbl_mesh.setText("Noch kein Netz.")
            self._refresh_study()
            self._show_geometry(reset_camera=True)
            self._set_status(f"{len(geo.volumes)} Körper, {len(geo.faces)} Flächen")
            if then:
                then()
        self._start(job, (path,), done, "Lade CAD …")

    def set_solidcraft_path(self):
        p, _ = QFileDialog.getOpenFileName(self, "solidcraft-cli.exe auswählen", "", "solidcraft-cli.exe (solidcraft-cli.exe)")
        if p:
            from .. import settings
            settings.set("solidcraft_cli", p)
            self.log(f"SolidCraft-CLI: {p}")

    def save_project(self, ask=False):
        if not self.project_path or ask:
            p, _ = QFileDialog.getSaveFileName(self, "Projekt speichern", self.project_path or
                                               os.path.splitext(self.cad_path)[0] + ".femsim",
                                               "FEMSim-Projekt (*.femsim)")
            if not p:
                return
            self.project_path = p
        d = {"version": __version__, "cad_path": self.cad_path,
             "mesh": {"auto": self.chk_auto.isChecked(), "size": self.sp_size.value(),
                      "fine": self.sp_fine.currentIndex(), "curvature": self.sp_curv.value()},
             "studies": [json.loads(s.to_json()) for s in self.studies], "current": self.cur}
        with open(self.project_path, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, ensure_ascii=False)
        self.log(f"Projekt gespeichert: {self.project_path}")
        self._set_status("Projekt gespeichert")

    def open_project(self, p=None):
        if self._busy():
            return
        if not p:
            p, _ = QFileDialog.getOpenFileName(self, "Projekt öffnen", "", "FEMSim-Projekt (*.femsim)")
        if not p:
            return
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        cad = d.get("cad_path", "")
        if not os.path.isfile(cad):
            alt = os.path.join(os.path.dirname(p), os.path.basename(cad))
            if os.path.isfile(alt):
                cad = alt
            else:
                QMessageBox.warning(self, "CAD fehlt", f"CAD-Datei nicht gefunden:\n{cad}\nBitte neu auswählen.")
                cad, _ = QFileDialog.getOpenFileName(self, "CAD-Datei", "", FILE_FILTER)
                if not cad:
                    return
        self.project_path = p
        self.studies = [Study.from_json(json.dumps(s)) for s in d["studies"]] or [Study()]
        self.cur = min(d.get("current", 0), len(self.studies) - 1)
        m = d.get("mesh", {})
        self.chk_auto.setChecked(m.get("auto", True))
        self.sp_size.setValue(m.get("size", 5.0))
        self.sp_fine.setCurrentIndex(m.get("fine", 1))
        self.sp_curv.setValue(m.get("curvature", 12))
        self.load_cad(cad, keep_studies=True)

    def about(self):
        QMessageBox.about(self, "Über FEMSim",
                          f"<b>FEMSim {__version__}</b><br>Lineare FEM: Statik, Modal, stationäre Thermik.<br>"
                          "Quadratische Tetraeder (Tet10), Löser Intel MKL PARDISO (mehrkernig), "
                          "Vernetzung gmsh/OpenCASCADE.<br><br>Einheiten: mm, N, MPa, s, °C, W.")

    # ========================================================== Studien
    def new_study(self, kind):
        n = sum(1 for s in self.studies if s.kind == kind) + 1
        short = {STATIC: "Statik", MODAL: "Modal", THERMAL: "Thermik"}[kind]
        st = Study(kind, name=f"{short} {n}", cad_path=self.cad_path)
        base = self.study
        st.materials = dict(base.materials)
        st.default_material = base.default_material
        st.build_axis = base.build_axis
        if kind != THERMAL:   # Lagerungen uebernehmen
            st.bcs = [replace(b) for b in base.bcs if b.kind in ("fixed", "displacement")]
        self.studies.append(st)
        self.cur = len(self.studies) - 1
        self._refresh_study()

    def delete_study(self):
        if len(self.studies) <= 1:
            return
        st = self.studies.pop(self.cur)
        self.results.pop(id(st), None)
        self.cur = max(0, self.cur - 1)
        self._refresh_study()

    def _on_study_changed(self, i):
        if i < 0 or i == self.cur or self._updating:
            return
        self.cur = i
        self._refresh_study(keep_combo=True)

    _updating = False

    def _refresh_study(self, keep_combo=False):
        self._updating = True
        if not keep_combo:
            self.cmb_study.clear()
            for s in self.studies:
                self.cmb_study.addItem(s.name)
            self.cmb_study.setCurrentIndex(self.cur)
        st = self.study
        self.lbl_study_kind.setText(f"{STUDY_NAMES[st.kind]}")
        self.card_modal.setVisible(st.kind == MODAL)
        self.sp_modes.setValue(st.n_modes)
        self.sp_shift.setValue(st.modal_shift_hz)
        # Koerper
        self.cmb_body.clear()
        self.cmb_body.addItem("Alle Körper", 0)
        if self.geo:
            for v in self.geo.volumes:
                self.cmb_body.addItem(f"Körper {v}  ({self.geo.volume_size.get(v, 0) / 1000:.4g} cm³)", v)
        # BC-Menue
        self.menu_bc.clear()
        for k, (name, kinds) in BC_TYPES.items():
            if st.kind in kinds:
                self.menu_bc.addAction(name, lambda k=k: self.add_bc(k))
        self._updating = False
        self._refresh_material()
        self._refresh_bc_list()
        r = self.results.get(id(st))
        if r:
            self._fill_result_ui(r)
        else:
            self.resultbar.setEnabled(False)
            self.tbl_summary.setRowCount(0)
            if self.viewer.mode == "result":
                self._show_geometry(reset_camera=False)

    # ========================================================= Werkstoff
    def _body_material(self) -> Material:
        v = self.cmb_body.currentData()
        return self.study.material_for(v) if v else self.study.default_material

    def _refresh_material(self):
        if self._updating:
            return
        self._updating = True
        m = self._body_material()
        i = self.cmb_mat.findText(m.name)
        if i < 0:
            self.cmb_mat.addItem(m.name)
            i = self.cmb_mat.count() - 1
        self.cmb_mat.setCurrentIndex(i)
        for k, s in self.mat_fields.items():
            s.setValue(getattr(m, k) if k != "E_z" else m.Ez)
        pr = m.printed
        for k in ("E_z", "strength_z", "shear_z"):
            self.mat_form.setRowVisible(self.mat_fields[k], pr)
        self.mat_labels["E"].setText("E-Modul in Layer" if pr else "E-Modul")
        self.mat_labels["yield_strength"].setText("Zugfestigkeit in Layer" if pr else "Streckgrenze")
        self.lbl_print_hint.setVisible(pr)
        any_printed = any(m2.printed for m2 in [self.study.default_material, *self.study.materials.values()])
        self.cmb_build.setVisible(any_printed)
        self.lbl_build.setVisible(any_printed)
        self.cmb_build.setCurrentIndex(self.study.build_axis)
        self._updating = False

    def _fill_material_combo(self):
        from ..materials import PRINTED, SOLID
        cb = self.cmb_mat
        cb.clear()
        cb.addItem("— 3D-Druck (FDM) —")
        cb.model().item(0).setEnabled(False)
        for m in PRINTED:
            cb.addItem(m.name)
        cb.addItem("— Metalle & Kunststoffe —")
        cb.model().item(cb.count() - 1).setEnabled(False)
        for m in SOLID:
            cb.addItem(m.name)

    def _on_build_axis(self, i):
        if self._updating:
            return
        for st in self.studies:      # gilt fuer das Bauteil, also alle Studien
            st.build_axis = i
        self.log(f"Druckrichtung: {'XYZ'[i]}")
        self._draw_build_arrow()

    def _assign_material(self, m: Material):
        v = self.cmb_body.currentData()
        for st in self.studies:   # Werkstoff gilt fuer alle Studien
            if v:
                st.materials[v] = m
            else:
                st.default_material = m
                st.materials.clear()

    def _on_material_chosen(self, i):
        name = self.cmb_mat.itemText(i)
        if name in LIBRARY:
            self._assign_material(LIBRARY[name])
        self._refresh_material()
        if self.viewer.mode == "geometry":
            self._draw_build_arrow()

    def _on_material_edited(self, key, val):
        if self._updating:
            return
        m = self._body_material()
        name = m.name if m.name.endswith("(angepasst)") else f"{m.name} (angepasst)"
        self._assign_material(replace(m, **{key: val, "name": name}))
        self._refresh_material()

    # ================================================= Randbedingungen
    def _refresh_bc_list(self, select=None):
        self._updating = True
        self.lst_bc.clear()
        for b in self.study.bcs:
            it = QListWidgetItem(self._bc_text(b))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if b.enabled else Qt.Unchecked)
            col = style.BC_COLORS.get(b.kind)
            if col:
                it.setIcon(self._dot(col))
            self.lst_bc.addItem(it)
        self._updating = False
        if select is not None:
            self.lst_bc.setCurrentRow(select)
        else:
            self._build_bc_editor(None)
        self._update_face_colors()

    @staticmethod
    def _dot(rgb):
        from PySide6.QtGui import QPixmap, QPainter, QIcon
        pm = QPixmap(16, 16)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(*rgb))
        p.setPen(Qt.NoPen)
        p.drawEllipse(3, 3, 10, 10)
        p.end()
        return QIcon(pm)

    def _bc_text(self, b: BC) -> str:
        t = b.label()
        if b.kind in FACE_TYPES:
            t += f"  ·  {len(b.faces)} Fl."
        return t

    def _current_bc(self) -> BC | None:
        i = self.lst_bc.currentRow()
        return self.study.bcs[i] if 0 <= i < len(self.study.bcs) else None

    def add_bc(self, kind):
        b = BC(kind)
        n = sum(1 for x in self.study.bcs if x.kind == kind) + 1
        b.name = f"{BC_TYPES[kind][0]} {n}"
        if kind in FACE_TYPES:
            b.faces = sorted(self.selection)
            self.selection.clear()
        if kind == "gravity":
            b.fz = -9.81
        if kind == "temperature":
            b.value = 100.0
        if kind == "convection":
            b.value, b.value2 = 10.0, 20.0
        if kind == "heat_flux":
            b.value = 1000.0
        if kind in ("heat_power", "volume_heat"):
            b.value = 10.0
        if kind == "pressure":
            b.value = 1.0
        if kind == "thermal_strain":
            b.value, b.value2 = 120.0, 20.0
            if any(s.kind == THERMAL for s in self.studies):
                b.source = "thermal"
        if kind == "displacement":
            b.ux, b.uy, b.uz = 0.0, None, None
        self.study.bcs.append(b)
        self._refresh_bc_list(select=len(self.study.bcs) - 1)
        if kind in FACE_TYPES and not b.faces:
            self.log(f"{b.name}: jetzt Flächen im 3D-Fenster anklicken.")

    def delete_bc(self):
        i = self.lst_bc.currentRow()
        if 0 <= i < len(self.study.bcs):
            self.study.bcs.pop(i)
            self._refresh_bc_list()

    def _on_bc_item_changed(self, it):
        if self._updating:
            return
        i = self.lst_bc.row(it)
        self.study.bcs[i].enabled = it.checkState() == Qt.Checked
        self._update_face_colors()

    def _on_bc_selected(self, i):
        if self._updating:
            return
        self._build_bc_editor(self._current_bc())
        self._update_face_colors()

    def _build_bc_editor(self, b: BC | None):
        while self.bc_form.rowCount():
            self.bc_form.removeRow(0)
        if b is None:
            return

        def changed():
            it = self.lst_bc.currentItem()
            if it:
                self._updating = True
                it.setText(self._bc_text(b))
                self._updating = False

        name = QLineEdit(b.name)
        name.textEdited.connect(lambda t: (setattr(b, "name", t), changed()))
        self.bc_form.addRow(QLabel("Name"), name)
        if b.kind in FACE_TYPES:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            lab = QLabel(f"{len(b.faces)} ausgewählt")
            lab.setProperty("class", "value")
            clr = QPushButton("Leeren")
            clr.clicked.connect(lambda: (b.faces.clear(), lab.setText("0 ausgewählt"), changed(),
                                         self._update_face_colors()))
            rl.addWidget(lab, 1)
            rl.addWidget(clr)
            self._bc_faces_label = lab
            self.bc_form.addRow(QLabel("Flächen"), row)

        def num(label, attr, lo, hi, dec, suf, step=1.0):
            s = dspin(lo, hi, getattr(b, attr) or 0.0, dec, suf, step)
            s.valueChanged.connect(lambda v: setattr(b, attr, v))
            self.bc_form.addRow(QLabel(label), s)
            return s

        k = b.kind
        if k == "displacement":
            for ax in "xyz":
                attr = "u" + ax
                row = QWidget()
                rl = QHBoxLayout(row)
                rl.setContentsMargins(0, 0, 0, 0)
                chk = QCheckBox("fest")
                val = getattr(b, attr)
                chk.setChecked(val is not None)
                sp = dspin(-1e6, 1e6, val or 0.0, 4, "mm", 0.1)
                sp.setEnabled(val is not None)

                def upd(*_, attr=attr, chk=chk, sp=sp):
                    sp.setEnabled(chk.isChecked())
                    setattr(b, attr, sp.value() if chk.isChecked() else None)
                chk.toggled.connect(upd)
                sp.valueChanged.connect(upd)
                rl.addWidget(chk)
                rl.addWidget(sp, 1)
                self.bc_form.addRow(QLabel(ax.upper()), row)
            self.bc_form.addRow(hint("Nicht feste Richtungen bleiben frei (z. B. Gleitlager, Symmetrie)."))
        elif k == "force":
            for ax in "xyz":
                num(f"F{ax}", "f" + ax, -1e12, 1e12, 3, "N", 10)
            self.bc_form.addRow(hint("Gesamtkraft, gleichmäßig auf die Flächen verteilt."))
        elif k == "pressure":
            num("Druck", "value", -1e6, 1e6, 4, "MPa", 0.1)
            self.bc_form.addRow(hint("Positiv = drückt auf die Fläche. 1 MPa = 10 bar."))
        elif k == "gravity":
            for ax in "xyz":
                num(f"a{ax}", "f" + ax, -1e6, 1e6, 3, "m/s²", 1)
        elif k == "thermal_strain":
            src = QComboBox()
            src.addItems(["Gleichmäßige Temperatur", "Aus thermischer Studie"])
            src.setCurrentIndex(1 if b.source == "thermal" else 0)
            sp_t = num("Temperatur", "value", -273, 1e5, 2, "°C")
            sp_t.setEnabled(b.source != "thermal")

            def srcchg(i):
                b.source = "thermal" if i == 1 else "uniform"
                sp_t.setEnabled(i == 0)
            src.currentIndexChanged.connect(srcchg)
            self.bc_form.insertRow(1, QLabel("Quelle"), src)
            num("Referenztemp.", "value2", -273, 1e5, 2, "°C")
            self.bc_form.addRow(hint("Spannungsfrei bei Referenztemperatur. Für „Aus thermischer Studie“ "
                                     "zuerst die Thermik-Studie rechnen."))
        elif k == "temperature":
            num("Temperatur", "value", -273, 1e5, 2, "°C")
        elif k == "heat_flux":
            num("Wärmestromdichte", "value", -1e9, 1e9, 2, "W/m²", 100)
        elif k == "heat_power":
            num("Leistung", "value", -1e9, 1e9, 3, "W")
            self.bc_form.addRow(hint("Gesamtleistung, verteilt über die Flächen."))
        elif k == "convection":
            num("Wärmeübergang h", "value", 0, 1e7, 2, "W/(m²·K)")
            num("Umgebung", "value2", -273, 1e5, 2, "°C")
            self.bc_form.addRow(hint("Freie Konvektion Luft ≈ 5–25, erzwungen 25–250, Wasser 500–10 000 W/(m²·K)."))
        elif k == "volume_heat":
            num("Leistung", "value", -1e9, 1e9, 3, "W")
            self.bc_form.addRow(hint("Gleichmäßig im gesamten Volumen erzeugte Wärme."))

    # ============================================================ Auswahl
    def _on_face_clicked(self, tag, ctrl):
        b = self._current_bc()
        if b is not None and b.kind in FACE_TYPES:
            if tag in b.faces:
                b.faces.remove(tag)
            else:
                b.faces.append(tag)
                b.faces.sort()
            it = self.lst_bc.currentItem()
            self._updating = True
            it.setText(self._bc_text(b))
            self._updating = False
            if getattr(self, "_bc_faces_label", None):
                try:
                    self._bc_faces_label.setText(f"{len(b.faces)} ausgewählt")
                except RuntimeError:
                    pass
        else:
            if tag in self.selection:
                self.selection.discard(tag)
            else:
                self.selection.add(tag)
            area = sum(self.geo.face_area.get(f, 0) for f in self.selection) if self.geo else 0
            self._set_status(f"{len(self.selection)} Flächen ausgewählt ({area:.4g} mm²)")
        self._update_face_colors()

    def _clear_selection(self):
        self.selection.clear()
        self.lst_bc.setCurrentRow(-1)
        self._build_bc_editor(None)
        self._update_face_colors()

    def _update_face_colors(self):
        if self.viewer.mode != "geometry":
            return
        cur = self._current_bc()
        colors = {}
        for b in self.study.bcs:
            if b.enabled and b.kind in FACE_TYPES and b is not cur:
                c = style.BC_COLORS.get(b.kind, (200, 200, 200))
                for f in b.faces:
                    colors[f] = tuple(int(0.55 * x + 0.45 * y) for x, y in zip(c, style.FACE_BASE))
        if cur is not None and cur.kind in FACE_TYPES:
            for f in cur.faces:
                colors[f] = style.BC_COLORS.get(cur.kind, style.FACE_SELECTED)
        for f in self.selection:
            colors[f] = style.FACE_SELECTED
        self.viewer.set_face_colors(colors)

    def _show_geometry(self, reset_camera=False):
        self.btn_anim.setChecked(False)
        if self.mesh is not None:
            tris = {f: tri6_to_tri3(t) for f, t in self.mesh.face_tris.items()}
            self.viewer.show_faces(self.mesh.nodes, tris, show_edges=self.chk_mesh_edges.isChecked(),
                                   reset_camera=reset_camera)
        elif self.preview is not None:
            self.viewer.show_faces(self.preview[0], self.preview[1], reset_camera=reset_camera)
        else:
            return
        self._update_face_colors()
        self._draw_build_arrow()

    def _draw_build_arrow(self):
        """Gruener Pfeil fuer die Druckrichtung (nur bei 3D-Druck-Werkstoff)."""
        pl = self.viewer.plotter
        pl.remove_actor("build", render=False)
        pl.remove_actor("build_label", render=False)
        st = self.study
        printed = any(m.printed for m in [st.default_material, *st.materials.values()])
        if printed and self.geo and self.viewer.mode == "geometry":
            import pyvista as pv
            x0, y0, z0, x1, y1, z1 = self.geo.bbox
            d = np.zeros(3)
            d[st.build_axis] = 1.0
            L = 0.3 * self.geo.diagonal
            start = np.array([x0, y0, z0]) - 0.08 * self.geo.diagonal
            pl.add_mesh(pv.Arrow(start=start, direction=d, scale=L, tip_length=0.25, shaft_radius=0.03, tip_radius=0.08),
                        color=style.ACCENT, name="build")
            pl.add_point_labels([start + d * L * 1.08], [f"Druckrichtung {'XYZ'[st.build_axis]}"],
                                font_size=12, text_color="white", shape_color="#18191C", shape_opacity=0.85,
                                show_points=False, always_visible=True, name="build_label", shape="rounded_rect")
        pl.render()

    # ============================================================ Netz
    def _mesh_size(self):
        if self.chk_auto.isChecked() and self.geo:
            div = (12, 25, 45, 80)[self.sp_fine.currentIndex()]
            s = self.geo.diagonal / div
            self.sp_size.setValue(s)
            return s
        return self.sp_size.value()

    def run_mesh(self, then=None):
        if self._busy():
            return
        if not self.geo:
            self._error("Kein Modell", "Bitte zuerst eine CAD-Datei öffnen.")
            return
        size = self._mesh_size()
        curv = self.sp_curv.value()

        def job(size, curv, log):
            t = time.perf_counter()
            m = geom.generate_mesh(size, curvature=curv, progress=log)
            log(f"Netz: {m.n_nodes:,} Knoten, {m.n_elements:,} Tet10 ({time.perf_counter() - t:.1f} s)")
            q = el.tet10_min_jacobian(m.nodes, m.tets, el.TET_NODE_P)
            bad = int((q < 0.05).sum())
            if (q <= 0).any():
                log(f"WARNUNG: {int((q <= 0).sum())} Elemente mit negativer Jacobi-Determinante!")
            log(f"Netzqualität: min. skalierte Jacobi-Det. {q.min():.3f}, {bad} Elemente < 0.05")
            fe = FEModel(m, log=log)
            return m, fe

        def done(r):
            self.mesh, self.fe = r
            self.results.clear()
            self.lbl_mesh.setText(f"{self.mesh.n_nodes:,} Knoten · {self.mesh.n_elements:,} Elemente · "
                                  f"{3 * self.mesh.n_nodes:,} FHG · Größe {size:.3g} mm")
            self._set_status(f"Netz fertig ({time.perf_counter() - self._t0:.1f} s)")
            self.resultbar.setEnabled(False)
            self._show_geometry(reset_camera=False)
            if callable(then):
                then()
        self._start(job, (size, curv), done, "Vernetze …")

    # ============================================================ Rechnen
    def _check_study(self) -> str | None:
        st = self.study
        act = [b for b in st.bcs if b.enabled]
        for b in act:
            if b.kind in FACE_TYPES and not b.faces:
                return f"„{b.label()}“ hat keine Flächen. Bitte im 3D-Fenster Flächen anklicken."
        if st.kind == STATIC:
            if not any(b.kind in ("fixed", "displacement") for b in act):
                return "Keine Lagerung definiert. Bitte „Feste Einspannung“ oder „Lager“ hinzufügen."
            if not any(b.kind in ("force", "pressure", "gravity", "thermal_strain") or
                       (b.kind == "displacement" and any(v for v in (b.ux, b.uy, b.uz))) for b in act):
                return "Keine Last definiert."
        if st.kind == THERMAL and not any(b.kind in ("temperature", "convection") for b in act):
            return "Thermik braucht mindestens eine Temperatur- oder Konvektions-Randbedingung."
        return None

    def run_solve(self):
        if self._busy():
            return
        if not self.geo:
            self._error("Kein Modell", "Bitte zuerst eine CAD-Datei öffnen.")
            return
        msg = self._check_study()
        if msg:
            QMessageBox.warning(self, "Studie unvollständig", msg)
            return
        if self.fe is None:
            self.run_mesh(then=self.run_solve)
            return
        st = self.study
        thermal = None
        if st.kind == STATIC and any(b.enabled and b.kind == "thermal_strain" and b.source == "thermal"
                                     for b in st.bcs):
            ths = [s for s in self.studies if s.kind == THERMAL and id(s) in self.results]
            if not ths:
                self._error("Thermik fehlt", "Für die Temperaturlast zuerst die thermische Studie rechnen.")
                return
            thermal = self.results[id(ths[-1])]
            self.log(f"Temperaturfeld aus „{ths[-1].name}“")

        def job(fe, st, thermal, log):
            fe.log = log
            log(f"Starte {STUDY_NAMES[st.kind]}: „{st.name}“")
            return solve(fe, st, thermal)

        def done(r: Result):
            self.results[id(st)] = r
            self.log(f"Fertig in {time.perf_counter() - self._t0:.1f} s")
            self._set_status(f"Gerechnet in {time.perf_counter() - self._t0:.1f} s")
            if self.study is st:
                self._fill_result_ui(r, fresh=True)
        self._start(job, (self.fe, st, thermal), done, "Rechne …")

    # ========================================================= Ergebnisse
    def _fill_result_ui(self, r: Result, fresh=False):
        self.resultbar.setEnabled(True)
        self._updating = True
        prev = self.cmb_field.currentText()
        self.cmb_field.blockSignals(True)
        self.cmb_mode.blockSignals(True)
        self.cmb_field.clear()
        for name, arr in r.fields.items():
            if arr.ndim == 1:
                u = unit_for(name, r.kind)
                self.cmb_field.addItem(f"{name} [{u}]" if u else name, name)
        default = {STATIC: "Von-Mises-Spannung", MODAL: "Verschiebung |u|", THERMAL: "Temperatur"}[r.kind]
        if "Sicherheitsfaktor gesamt" in r.fields:
            default = "Sicherheitsfaktor gesamt"
        i = self.cmb_field.findData(prev.split(" [")[0]) if not fresh else -1
        self.cmb_field.setCurrentIndex(i if i >= 0 else max(0, self.cmb_field.findData(default)))
        self.cmb_mode.clear()
        self.cmb_mode.setVisible(r.kind == MODAL)
        if r.kind == MODAL:
            for j, fq in enumerate(r.frequencies):
                self.cmb_mode.addItem(f"Mode {j + 1}: {fq:.4g} Hz", j)
        self.btn_anim.setVisible(r.kind != THERMAL)
        self.cmb_scale.setEnabled(r.kind != THERMAL)
        self.cmb_field.blockSignals(False)
        self.cmb_mode.blockSignals(False)
        self._updating = False
        # Tabelle
        rows = list(r.summary.items())
        if r.kind == MODAL and r.eff_mass is not None:
            rows.append(("", ""))
            rows.append(("Effektive Masse", "X / Y / Z  [%]"))
            for j, (fq, em) in enumerate(zip(r.frequencies, r.eff_mass)):
                rows.append((f"Mode {j + 1}  ({fq:.4g} Hz)", " / ".join(f"{100 * e:.1f}" for e in em)))
            rows.append(("Summe", " / ".join(f"{100 * e:.1f}" for e in r.eff_mass.sum(0))))
        self.tbl_summary.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            a, b = QTableWidgetItem(k), QTableWidgetItem(v)
            a.setForeground(QColor(255, 255, 255, 150))
            self.tbl_summary.setItem(i, 0, a)
            self.tbl_summary.setItem(i, 1, b)
        self.tbl_summary.resizeRowsToContents()
        self.viewer.prepare_result(r.mesh.nodes, r.mesh.face_tris)
        self._show_result(reset_camera=False)

    def _current_result(self) -> Result | None:
        return self.results.get(id(self.study))

    def _show_result(self, reset_camera=False):
        if self._updating:
            return
        r = self._current_result()
        if r is None:
            return
        name = self.cmb_field.currentData()
        if not name:
            return
        disp = None
        if r.kind == MODAL:
            j = max(0, self.cmb_mode.currentIndex())
            mode = r.modes[j]
            disp = mode
            vals = np.linalg.norm(mode, axis=1) if name == "Verschiebung |u|" else \
                mode[:, "XYZ".index(name[-1])] if name.startswith("Verschiebung ") else r.fields[name]
        else:
            vals = r.fields[name]
            disp = r.fields.get("Verschiebung")
        scale = 0.0
        if disp is not None and self.cmb_scale.isEnabled():
            mx = float(np.abs(disp).max()) or 1.0
            diag = self.geo.diagonal if self.geo else 1.0
            scale = {0: 0.06 * diag / mx, 1: 0.0, 2: 1.0, 3: 10.0, 4: 100.0, 5: 1000.0}[self.cmb_scale.currentIndex()]
            if self.cmb_scale.currentIndex() == 0 and r.kind == STATIC:
                self.cmb_scale.setToolTip(f"Faktor {scale:.3g}")
        u = unit_for(name, r.kind)
        title = f"{name} [{u}]" if u else name
        if r.kind == MODAL:
            title += f"\nMode {self.cmb_mode.currentIndex() + 1}: {r.frequencies[self.cmb_mode.currentIndex()]:.4g} Hz"
        clim, cmap = None, None
        if "Sicherheitsfaktor" in name:       # rot = kritisch, Skala bis 10 begrenzt
            clim = (0.0, float(min(max(vals.max(), 1.0), 10.0)))
            cmap = style.COLORMAP + "_r"
        self.viewer.show_result(vals, title, disp=disp, scale=scale,
                                show_undeformed=self.chk_undeformed.isChecked(),
                                banded=self.chk_banded.isChecked(), show_edges=self.chk_redges.isChecked(),
                                reset_camera=reset_camera, clim=clim, cmap=cmap)
        if self.btn_anim.isChecked():
            self.viewer.start_animation()

    def _toggle_anim(self, on):
        if on:
            if self.viewer.mode != "result":
                self._show_result()
            self.viewer.start_animation()
        else:
            self.viewer.stop_animation()

    # ============================================================ Export
    def save_screenshot(self):
        p, _ = QFileDialog.getSaveFileName(self, "Bild speichern", "", "PNG (*.png)")
        if p:
            self.viewer.screenshot(p)
            self.log(f"Bild gespeichert: {p}")

    def export_vtu(self):
        r = self._current_result()
        if not r:
            return
        p, _ = QFileDialog.getSaveFileName(self, "VTU speichern", "", "VTK UnstructuredGrid (*.vtu)")
        if not p:
            return
        import pyvista as pv
        import vtk
        m = r.mesh
        cells = np.hstack([np.full((m.n_elements, 1), 10), m.tets[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]]).ravel()
        grid = pv.UnstructuredGrid(cells, np.full(m.n_elements, vtk.VTK_QUADRATIC_TETRA, dtype=np.uint8), m.nodes)
        for k, v in r.fields.items():
            grid.point_data[k] = v
        for j, md in enumerate(r.modes):
            grid.point_data[f"Mode {j + 1} ({r.frequencies[j]:.4g} Hz)"] = md
        grid.cell_data["Körper"] = m.tet_volume
        grid.save(p)
        self.log(f"VTU exportiert: {p}")

    def export_csv(self):
        r = self._current_result()
        if not r:
            return
        p, _ = QFileDialog.getSaveFileName(self, "CSV speichern", "", "CSV (*.csv)")
        if not p:
            return
        names = [k for k, v in r.fields.items() if v.ndim == 1]
        data = np.column_stack([np.arange(r.mesh.n_nodes), r.mesh.nodes] + [r.fields[k] for k in names])
        hdr = ";".join(["Knoten", "X [mm]", "Y [mm]", "Z [mm]"] +
                       [f"{k} [{unit_for(k, r.kind)}]" for k in names])
        np.savetxt(p, data, delimiter=";", header=hdr, comments="", fmt="%.6g", encoding="utf-8-sig")
        self.log(f"CSV exportiert: {p}")

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            if QMessageBox.question(self, "Beenden", "Berechnung läuft noch. Trotzdem beenden?") != QMessageBox.Yes:
                e.ignore()
                return
            self.worker.terminate()
        self.viewer.close()
        super().closeEvent(e)
