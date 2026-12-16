"""Hauptfenster der SimCraft-Oberflaeche."""
from __future__ import annotations

import json
import shutil
import os
import time
import traceback
from dataclasses import replace

import numpy as np
from PySide6.QtCore import Qt, QThread, Signal, QSize, QTimer
from PySide6.QtGui import QAction, QKeySequence, QColor
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QFrame, QLabel, QPushButton, QToolButton, QHBoxLayout, QVBoxLayout,
    QGridLayout, QComboBox, QListWidget, QListWidgetItem, QDoubleSpinBox, QSpinBox, QCheckBox,
    QLineEdit, QFileDialog, QMessageBox, QMenu, QSplitter, QScrollArea, QTabWidget,
    QTableWidget, QTableWidgetItem, QPlainTextEdit, QProgressBar, QHeaderView,
    QFormLayout, QButtonGroup, QStackedWidget, QSlider, QApplication, QSizePolicy,
)

import sys

from .. import __version__, settings
from ..i18n import tr
from .. import interpret
from .. import project as proj
from .. import geometry as geom
from .. import gmsh_worker
from ..cad_import import open_cad, FILE_FILTER, ImportError_, find_solidcraft_cli
from ..materials import LIBRARY, Material
from ..model import Study, BC, BC_TYPES, FACE_TYPES, FORCE_DIR_MODES, STATIC, MODAL, THERMAL, STUDY_NAMES
from ..model import AERO, FLUID, INLET_SPECS, FLOW_DIRS, GROUND_MODES, FLUID_DOMAINS, TURB_MODELS, FLOW_MESH_LEVELS, \
    FLOW_SOLVERS
from ..fluids import FLUIDS, FLUID_LIB
from .. import connectors as cn
from ..solver import FEModel, solve, SolverError, Result
from .. import elements as el
from . import style
from .icons import icon, set_icon, refresh_icons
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
    progress = Signal(object)            # Strömung: (Iteration, Werte) je SU2-Iteration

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
RIBBON_ICON = QSize(22, 22)


def card(title: str | None = None, glow=False) -> tuple[QFrame, QVBoxLayout]:
    """Abschnitt in einem Seitenpanel (flach, durch Linie getrennt)."""
    f = QFrame()
    f.setObjectName("section")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(14, 10, 12, 12)
    lay.setSpacing(8)
    if title:
        t = QLabel(title)
        t.setProperty("class", "cardTitle")
        lay.addWidget(t)
    return f, lay


def panel(title: str, icon_name: str | None = None) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    """Seitenpanel mit Kopfzeile wie der SolidCraft-Browser."""
    f = QFrame()
    f.setObjectName("panel")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(1, 1, 1, 1)
    lay.setSpacing(0)
    head = QFrame()
    head.setObjectName("panelHead")
    hl = QHBoxLayout(head)
    hl.setContentsMargins(14, 8, 10, 8)
    hl.setSpacing(8)
    if icon_name:
        ic = QLabel()
        set_icon(ic, icon_name)
        hl.addWidget(ic)
    t = QLabel(title)
    t.setProperty("class", "panelTitle")
    hl.addWidget(t)
    hl.addStretch(1)
    lay.addWidget(head)
    return f, lay, hl


def hint(text: str) -> QLabel:
    l = QLabel(text)
    l.setProperty("class", "hint")
    l.setWordWrap(True)
    return l


def button(text, icon_name=None, primary=False, round_=False, tip=None) -> QPushButton:
    b = QPushButton("" if round_ else text)
    if icon_name:
        set_icon(b, icon_name, primary)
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


def ribbon_button(text, icon_name, tip=None, primary=False, checkable=False) -> QToolButton:
    b = QToolButton()
    b.setObjectName("ribbonPrimary" if primary else "ribbonBtn")
    b.setText(text)
    set_icon(b, icon_name, primary, 44)
    b.setIconSize(RIBBON_ICON)
    b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
    b.setCursor(Qt.PointingHandCursor)
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.NoFocus)
    if tip:
        b.setToolTip(tip)
    return b


def ribbon_group(title, *widgets) -> QWidget:
    g = QWidget()
    v = QVBoxLayout(g)
    v.setContentsMargins(2, 2, 2, 0)
    v.setSpacing(0)
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(2)
    for w in widgets:
        row.addWidget(w)
    v.addLayout(row, 1)
    lab = QLabel(title)
    lab.setProperty("class", "groupLabel")
    lab.setAlignment(Qt.AlignHCenter)
    v.addWidget(lab)
    return g


def vsep() -> QFrame:
    s = QFrame()
    s.setProperty("class", "vsep")
    return s


def dspin(lo, hi, val, dec=3, suffix="", step=1.0) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setValue(val)
    s.setSingleStep(step)
    if suffix:
        s.setSuffix(" " + suffix)
    s.setKeyboardTracking(False)
    s.setMinimumWidth(56)          # sonst erzwingt der Wertebereich eine breite Seitenleiste
    return s


def make_shrinkable(root: QWidget):
    """Eingabefelder duerfen schmaler werden als ihr Inhalt: die Seitenleiste wird nie abgeschnitten."""
    for cb in root.findChildren(QComboBox):
        cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        cb.setMinimumContentsLength(6)
        cb.setMinimumWidth(60)
    for w in root.findChildren(QLineEdit) + root.findChildren(QSpinBox) + root.findChildren(QDoubleSpinBox):
        w.setMinimumWidth(min(w.minimumWidth() or 56, 56))
    for fl in root.findChildren(QFormLayout):
        fl.setRowWrapPolicy(QFormLayout.WrapLongRows)
        fl.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)


# ============================================================ Hauptfenster
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"SimCraft {__version__}")
        self.resize(1600, 960)
        self.cad_path = ""
        self.geo = None
        self.mesh = None
        self.fe: FEModel | None = None
        self.preview = None              # (points, {face: tris3})
        self.studies: list[Study] = [Study(STATIC, name="Statik 1")]
        self.results: dict[int, Result] = {}
        self.domains: dict[int, tuple] = {}    # id(Studie) -> (FlowDomain, Vorschau, Signatur)
        self.flow_meshes: dict[int, tuple] = {}  # id(Studie) -> (FlowMesh, Anzeigedaten, Signatur)
        self.flow_results: dict[int, tuple] = {}  # id(Studie) -> (FlowResult, Signatur des Netzes)
        self.flow_fields: dict = {}              # id(Studie) -> cfd.fields.FlowField (Anzeige, Phase 5)
        self._stop_flow = False
        self.cur = 0
        self.selection: set[int] = set()
        self.worker: Worker | None = None
        self.project_path = ""
        self.assessment = None
        self._sync = False
        self._t0 = 0.0
        self._build()
        self._refresh_study()
        self._set_status("Bereit – CAD-Datei öffnen")
        self.log(f"SimCraft {__version__} – {os.cpu_count()} logische Prozessoren verfügbar")
        from .. import updater
        if updater.frozen() and settings.get("auto_update", True):
            QTimer.singleShot(4000, self._check_update)
        cli = find_solidcraft_cli()
        self.log(f"SolidCraft-CLI: {cli or 'nicht gefunden (Datei › Pfad zu SolidCraft)'}")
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
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_titlebar())
        root.addWidget(self._build_ribbon())

        body = QWidget()
        bl = QHBoxLayout(body)
        bl.setContentsMargins(8, 8, 8, 8)
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(8)
        split.setChildrenCollapsible(False)
        bl.addWidget(split)
        split.addWidget(self._build_left())

        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(6)
        vf = QFrame()
        vf.setObjectName("viewport")           # eckig: das native 3D-Fenster kann keine runden Ecken
        vl = QVBoxLayout(vf)
        vl.setContentsMargins(1, 1, 1, 1)
        self.viewer = Viewer(vf)
        vl.addWidget(self.viewer.widget)
        self.viewer.face_clicked.connect(self._on_face_clicked)
        self.viewer.probe.connect(lambda s: self.probe_label.setText(s))
        self.viewer.frame_changed.connect(self._on_anim_frame)
        cl.addWidget(vf, 1)
        cl.addWidget(self._build_viewbar(), 0, Qt.AlignHCenter)
        split.addWidget(center)
        split.addWidget(self._build_right())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([340, 1000, 340])
        root.addWidget(body, 1)
        root.addWidget(self._build_timeline())
        root.addWidget(self._build_statusbar())

        for seq, fn in ((QKeySequence.Open, self.open_cad_dialog), (QKeySequence.Save, self.save_project),
                        (QKeySequence("F5"), self.run_solve), (QKeySequence("Esc"), self._escape),
                        (QKeySequence("Space"), self._space),
                        (QKeySequence("Ctrl+,"), self.open_settings),
                        (QKeySequence("P"), lambda: self._set_projection(not self.viewer.parallel))):
            a = QAction(self)
            a.setShortcut(seq)
            a.triggered.connect(lambda _=False, fn=fn: fn())
            self.addAction(a)
        from .. import settings
        self._set_projection(bool(settings.get("parallel_projection", False)), save=False)
        if style.THEME != "dark":
            self.set_theme(style.THEME, save=False)       # beim Start schon gesetzt (simcraft_app): Knopf anpassen

    def _build_titlebar(self):
        bar = QFrame()
        bar.setObjectName("titlebar")
        bar.setFixedHeight(44)
        l = QHBoxLayout(bar)
        l.setContentsMargins(12, 0, 12, 0)
        l.setSpacing(6)
        ic = QApplication.windowIcon()
        if not ic.isNull():
            logo = QLabel()
            logo.setPixmap(ic.pixmap(20, 20))
            l.addWidget(logo)
        brand = QHBoxLayout()
        brand.setSpacing(1)
        b1 = QLabel("Sim")
        b1.setObjectName("brand")
        b2 = QLabel("Craft")
        b2.setObjectName("brandAccent")
        brand.addWidget(b1)
        brand.addWidget(b2)
        l.addLayout(brand)
        l.addSpacing(10)
        fm = QToolButton()
        fm.setObjectName("titleBtn")
        fm.setText("Datei")
        fm.setPopupMode(QToolButton.InstantPopup)
        fm.setCursor(Qt.PointingHandCursor)
        m = QMenu(fm)
        m.addAction("CAD-Datei öffnen …\tStrg+O", self.open_cad_dialog)
        m.addAction("Projekt öffnen …", self.open_project)
        m.addAction("Projekt speichern\tStrg+S", self.save_project)
        m.addAction("Projekt speichern unter …", lambda: self.save_project(ask=True))
        m.addSeparator()
        m.addAction("PDF-Bericht erstellen …", self.export_pdf)
        m.addSeparator()
        m.addAction(".simcraft-Dateien mit SimCraft öffnen", self.register_file_type)
        m.addAction("Pfad zu SolidCraft festlegen …", self.set_solidcraft_path)
        m.addSeparator()
        m.addAction("Einstellungen …\tStrg+,", self.open_settings)
        m.addAction("Nach Updates suchen …", lambda: self._check_update(manual=True))
        self.act_auto_update = m.addAction("Beim Start automatisch aktualisieren")
        self.act_auto_update.setCheckable(True)
        self.act_auto_update.setChecked(bool(settings.get("auto_update", True)))
        self.act_auto_update.toggled.connect(lambda on: settings.set("auto_update", on))
        m.addSeparator()
        m.addAction("Über SimCraft", self.about)
        fm.setMenu(m)
        l.addWidget(fm)
        for nm, fn, tip in (("save", self.save_project, "Projekt speichern (Strg+S)"),
                            ("open", self.open_project, "Projekt öffnen")):
            b = QPushButton()
            b.setObjectName("titleBtn")
            set_icon(b, nm)
            b.setIconSize(QSize(16, 16))
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            l.addWidget(b)
        l.addSpacing(8)
        self.doc_tab = QLabel("Ohne Titel")
        self.doc_tab.setObjectName("docTab")
        l.addWidget(self.doc_tab)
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
        self.btn_update = QPushButton()           # Update: lädt im Hintergrund, dann „jetzt neu starten“
        self.btn_update.setObjectName("primary")
        self.btn_update.setCursor(Qt.PointingHandCursor)
        self.btn_update.setFocusPolicy(Qt.NoFocus)
        self.btn_update.clicked.connect(self._restart_for_update)
        self.btn_update.hide()
        l.addWidget(self.btn_update)
        ver = QLabel(f"v{__version__}")
        ver.setObjectName("version")
        l.addWidget(ver)
        return bar

    # ---------------------------------------------------------- Menueband
    def _build_ribbon(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        tabs = QFrame()
        tabs.setObjectName("ribbonTabs")
        tl = QHBoxLayout(tabs)
        tl.setContentsMargins(10, 2, 10, 6)
        tl.setSpacing(4)
        rb = QFrame()
        rb.setObjectName("ribbon")
        rb.setFixedHeight(84)
        rl = QHBoxLayout(rb)
        rl.setContentsMargins(8, 2, 8, 2)
        self.ribbon_stack = QStackedWidget()
        rl.addWidget(self.ribbon_stack)
        self._ribbon_tabs = QButtonGroup(self)
        pages = (("Studie", self._rib_study()), ("Lasten && Lager", self._rib_loads()),
                 ("Ergebnisse", self._rib_results()), ("Ansicht", self._rib_view()))
        for i, (name, page) in enumerate(pages):
            b = QPushButton(name)
            b.setObjectName("ribbonTab")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
            self._ribbon_tabs.addButton(b, i)
            tl.addWidget(b)
            self.ribbon_stack.addWidget(page)
        tl.addStretch(1)
        self._ribbon_tabs.idClicked.connect(self.ribbon_stack.setCurrentIndex)
        self._set_ribbon(0)
        v.addWidget(tabs)
        v.addWidget(rb)
        return w

    def _set_ribbon(self, i):
        self._ribbon_tabs.button(i).setChecked(True)
        self.ribbon_stack.setCurrentIndex(i)

    @staticmethod
    def _ribbon_page(*items):
        p = QWidget()
        l = QHBoxLayout(p)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(4)
        for it in items:
            l.addWidget(it)
        l.addStretch(1)
        return p

    def _rib_study(self):
        self.btn_open = ribbon_button("CAD öffnen", "open", "STEP, IGES, BREP, SolidCraft (.sc) – Strg+O")
        self.btn_open.clicked.connect(lambda: self.open_cad_dialog())
        bp = ribbon_button("Projekt", "project", "SimCraft-Projekt öffnen (.simcraft)")
        bp.clicked.connect(lambda: self.open_project())
        bs = ribbon_button("Speichern", "save", "Projekt speichern – Strg+S")
        bs.clicked.connect(lambda: self.save_project())
        news = []
        for k, txt, ic in ((STATIC, "Statik", "static"), (MODAL, "Modal", "modal"), (THERMAL, "Thermik", "thermal"),
                           (AERO, "Aero", "wind"), (FLUID, "Strömung", "flow")):
            b = ribbon_button(txt, ic, f"Neue Studie: {STUDY_NAMES[k]}")
            b.clicked.connect(lambda _=False, k=k: self.new_study(k))
            news.append(b)
        bd = ribbon_button("Löschen", "trash", "Aktuelle Studie löschen")
        bd.clicked.connect(lambda: self.delete_study())
        self.btn_mesh = ribbon_button("Vernetzen", "mesh", "Netz erzeugen")
        self.btn_mesh.clicked.connect(lambda: self.run_mesh())
        self.btn_solve = ribbon_button("Rechnen", "play", "Studie rechnen – F5", primary=True)
        self.btn_solve.clicked.connect(lambda: self.run_solve())
        self.btn_domain = ribbon_button("Gebiet", "domain", "Strömungsgebiet erzeugen und anzeigen "
                                        "(Windkanal bzw. Innenraum)")
        self.btn_domain.clicked.connect(lambda: self.build_domain())
        self.btn_stop = ribbon_button("Stopp", "stop", "Strömungsrechnung abbrechen (Zwischenstand bleibt)")
        self.btn_stop.clicked.connect(lambda: self.stop_flow())
        self.btn_stop.setEnabled(False)
        return self._ribbon_page(ribbon_group("Datei", self.btn_open, bp, bs), vsep(),
                                 ribbon_group("Neue Studie", *news, bd), vsep(),
                                 ribbon_group("Berechnen", self.btn_domain, self.btn_mesh, self.btn_solve,
                                              self.btn_stop))

    _BC_SHORT = {"fixed": ("Einspannung", "fixed"), "displacement": ("Lager", "displacement"),
                 "force": ("Kraft", "force"), "pressure": ("Druck", "pressure"),
                 "gravity": ("Schwerkraft", "gravity"), "thermal_strain": ("Wärmedehnung", "thermal_strain"),
                 "temperature": ("Temperatur", "temperature"), "heat_flux": ("Wärmestrom", "heat_flux"),
                 "heat_power": ("Leistung", "heat_power"), "convection": ("Konvektion", "convection"),
                 "volume_heat": ("Wärmequelle", "volume_heat"), "bolt": ("Schraube", "bolt"),
                 "weld": ("Schweißnaht", "weld"), "inlet": ("Einlass", "inlet"), "outlet": ("Auslass", "outlet"),
                 "slip_wall": ("Reibungsfrei", "slip"), "symmetry": ("Symmetrie", "symmetry")}

    def _rib_loads(self):
        self._bc_btns, self._bc_groups = {}, []
        items = []
        for title, kinds in (("Lagerung", ("fixed", "displacement")),
                             ("Lasten", ("force", "pressure", "gravity", "thermal_strain")),
                             ("Wärme", ("temperature", "heat_flux", "heat_power", "convection", "volume_heat")),
                             ("Verbindungen", ("bolt", "weld")),
                             ("Strömung", ("inlet", "outlet", "slip_wall", "symmetry"))):
            btns = []
            for k in kinds:
                txt, ic = self._BC_SHORT[k]
                b = ribbon_button(txt, ic, BC_TYPES[k][0])
                b.clicked.connect(lambda _=False, k=k: self.add_bc(k))
                self._bc_btns[k] = b
                btns.append(b)
            g, s = ribbon_group(title, *btns), vsep()
            self._bc_groups.append((g, s, kinds))
            items += [g, s]
        clr = ribbon_button("Auswahl leeren", "clear", "Flächenauswahl aufheben – Esc")
        clr.clicked.connect(lambda: self._clear_selection())
        rm = ribbon_button("Entfernen", "trash", "Markierte Randbedingung löschen")
        rm.clicked.connect(lambda: self.delete_bc())
        items.append(ribbon_group("Bearbeiten", clr, rm))
        return self._ribbon_page(*items)

    def _rib_results(self):
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(4, 4, 4, 0)
        bl.setSpacing(4)
        self.cmb_field = QComboBox()
        self.cmb_field.setMinimumWidth(240)
        self.cmb_field.setMaxVisibleItems(25)
        self.cmb_field.currentIndexChanged.connect(lambda _: self._show_result())
        self.cmb_mode = QComboBox()
        self.cmb_mode.setMinimumWidth(240)
        self.cmb_mode.hide()
        self.cmb_mode.currentIndexChanged.connect(lambda _: self._show_result())
        bl.addWidget(self.cmb_field)
        bl.addWidget(self.cmb_mode)
        bl.addStretch(1)
        dar = QWidget()
        g = QGridLayout(dar)
        g.setContentsMargins(4, 4, 4, 0)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(4)
        g.addWidget(QLabel("Verformung"), 0, 0)
        self.cmb_scale = QComboBox()
        self.cmb_scale.addItems(["Automatisch", "Unverformt", "1 : 1", "10 ×", "100 ×", "1000 ×"])
        self.cmb_scale.currentIndexChanged.connect(lambda _: self._show_result())
        g.addWidget(self.cmb_scale, 0, 1, 1, 2)
        self.chk_undeformed = QCheckBox("Umriss")
        self.chk_undeformed.toggled.connect(lambda _: self._show_result())
        self.chk_banded = QCheckBox("Stufen")
        self.chk_banded.setChecked(True)
        self.chk_banded.toggled.connect(lambda _: self._show_result())
        self.chk_redges = QCheckBox("Netz")
        self.chk_redges.toggled.connect(lambda _: self._show_result())
        for i, c in enumerate((self.chk_undeformed, self.chk_banded, self.chk_redges)):
            g.addWidget(c, 1, i)
        anim = ribbon_button("Animieren", "anim", "Last von 0 bis zur simulierten Last aufbringen")
        anim.clicked.connect(lambda: self.btn_anim.toggle())
        pdf = ribbon_button("PDF-Bericht", "pdf", "Bericht mit Ausgangslage, Ansichten und Fazit")
        pdf.clicked.connect(lambda: self.export_pdf())
        shot = ribbon_button("Bild", "camera", "Aktuelle Ansicht als PNG speichern")
        shot.clicked.connect(lambda: self.save_screenshot())
        vtu = ribbon_button("VTU", "export", "Ergebnis für ParaView")
        vtu.clicked.connect(lambda: self.export_vtu())
        csv = ribbon_button("CSV", "export", "Knotenwerte als Tabelle")
        csv.clicked.connect(lambda: self.export_csv())
        # Strömung (Phase 5): Schnittebene mit Regler, Stromlinien
        fl = QWidget()
        fg = QGridLayout(fl)
        fg.setContentsMargins(4, 4, 4, 0)
        fg.setHorizontalSpacing(8)
        fg.setVerticalSpacing(4)
        fg.addWidget(QLabel("Schnitt"), 0, 0)
        self.cmb_cut = QComboBox()
        self.cmb_cut.addItems(["aus", "⊥ X", "⊥ Y", "⊥ Z"])
        self.cmb_cut.setToolTip("Schnittebene durch das Strömungsgebiet (Normale)")
        self.cmb_cut.currentIndexChanged.connect(lambda _: self._on_cut_axis())
        fg.addWidget(self.cmb_cut, 0, 1)
        self.sld_cut = QSlider(Qt.Horizontal)
        self.sld_cut.setRange(0, 200)
        self.sld_cut.setMinimumWidth(170)
        self.sld_cut.setToolTip("Lage der Schnittebene")
        self._cut_timer = QTimer(self)
        self._cut_timer.setSingleShot(True)
        self._cut_timer.timeout.connect(lambda: self._show_result())
        self.sld_cut.valueChanged.connect(lambda _: (self._update_cut_label(), self._cut_timer.start(120)))
        fg.addWidget(self.sld_cut, 0, 2)
        self.lbl_cut = QLabel("")
        self.lbl_cut.setMinimumWidth(80)
        fg.addWidget(self.lbl_cut, 0, 3)
        self.chk_stream = QCheckBox("Stromlinien")
        self.chk_stream.toggled.connect(lambda _: self._show_result())
        self.chk_fedges = QCheckBox("Netz")
        self.chk_fedges.toggled.connect(lambda _: self._show_result())
        fg.addWidget(self.chk_stream, 1, 1)
        fg.addWidget(self.chk_fedges, 1, 2)
        self.grp_fem_dar = ribbon_group("Darstellung", dar)
        self.grp_fem_anim = ribbon_group("Animation", anim)
        self.grp_flow = ribbon_group("Strömung", fl)
        self._sep_fem_dar, self._sep_fem_anim, self._sep_flow = vsep(), vsep(), vsep()
        self.btn_pdf, self.btn_csv = pdf, csv
        page = self._ribbon_page(ribbon_group("Ergebnis", box), self._sep_fem_dar, self.grp_fem_dar,
                                 self._sep_fem_anim, self.grp_fem_anim, self._sep_flow, self.grp_flow, vsep(),
                                 ribbon_group("Bericht und Export", pdf, shot, vtu, csv))
        self.grp_flow.hide()
        self._sep_flow.hide()
        self.resultbar = page
        page.setEnabled(False)
        return page

    def _rib_view(self):
        sel = ribbon_button("Ansichten", "cube", "Ansichtsauswahl – Leertaste")
        sel.clicked.connect(lambda: self._space())
        views = []
        for nm, txt in (("iso", "Isometrisch"), ("front", "Vorne"), ("back", "Hinten"), ("left", "Links"),
                        ("right", "Rechts"), ("top", "Oben"), ("bottom", "Unten")):
            b = ribbon_button(txt, nm)
            b.clicked.connect(lambda _=False, n=nm: self.viewer.view(n))
            views.append(b)
        fit = ribbon_button("Einpassen", "fit", "Ganzes Modell zeigen")
        fit.clicked.connect(lambda: self._fit())
        geo = ribbon_button("Geometrie", "select", "Geometrie und Randbedingungen zeigen")
        geo.clicked.connect(lambda: self._show_geometry(reset_camera=False))
        res = ribbon_button("Ergebnis", "result", "Ergebnis zeigen")
        res.clicked.connect(lambda: self._show_result())
        edges = ribbon_button("Netzlinien", "edges", "Netzlinien ein/aus")
        edges.clicked.connect(lambda: (self.chk_mesh_edges if self.viewer.mode == "geometry"
                                       else self.chk_redges).toggle())
        self.btn_persp = ribbon_button("Perspektive", "persp", "Perspektivische Darstellung (mit Fluchtpunkt)",
                                       checkable=True)
        self.btn_ortho = ribbon_button("Parallel", "ortho", "Parallele (orthografische) Darstellung – maßhaltig, "
                                       "wie Zeichnungsansichten", checkable=True)
        self._proj_group = QButtonGroup(self)
        self._proj_group.setExclusive(True)
        self._proj_group.addButton(self.btn_persp, 0)
        self._proj_group.addButton(self.btn_ortho, 1)
        self.btn_persp.clicked.connect(lambda: self._set_projection(False))
        self.btn_ortho.clicked.connect(lambda: self._set_projection(True))
        self.btn_theme = ribbon_button("Hell", "sun", "Oberfläche hell/dunkel umschalten")
        self.btn_theme.clicked.connect(lambda: self.set_theme("dark" if style.THEME == "light" else "light"))
        return self._ribbon_page(ribbon_group("Ausrichtung", sel, *views), vsep(),
                                 ribbon_group("Zoom", fit), vsep(),
                                 ribbon_group("Projektion", self.btn_persp, self.btn_ortho), vsep(),
                                 ribbon_group("Anzeige", geo, res, edges), vsep(),
                                 ribbon_group("Design", self.btn_theme))

    def set_theme(self, name: str, save=True):
        """Oberfläche hell oder dunkel: Stylesheet, Icons, 3D-Fenster und angezeigte Szene neu."""
        from PySide6.QtWidgets import QApplication
        style.set_theme(name)
        app = QApplication.instance()
        app.setPalette(style.palette())
        app.setStyleSheet(style.stylesheet())
        refresh_icons(self)
        light = style.THEME == "light"
        self.btn_theme.setText("Dunkel" if light else "Hell")
        set_icon(self.btn_theme, "moon" if light else "sun", size=44)
        self.viewer.apply_theme()
        try:
            if self.viewer.mode == "result":
                self._show_result()
            elif self.geo is not None:
                self._show_geometry(reset_camera=False)
            if self.study is not None and self.study.is_flow:
                self._update_advice()
        except Exception:  # noqa: BLE001 – Themenwechsel darf nie an der Szene scheitern
            pass
        self.update()
        if save:
            from .. import settings
            settings.set("theme", style.THEME)

    def _set_projection(self, parallel: bool, save=True):
        self.viewer.set_projection(parallel)
        for b, on in ((self.btn_persp, not parallel), (self.btn_ortho, parallel)):
            b.blockSignals(True)
            b.setChecked(on)
            b.blockSignals(False)
        vb = getattr(self, "btn_proj", None)
        if vb is not None:
            set_icon(vb, "ortho" if parallel else "persp")
            vb.setToolTip(("Parallel" if parallel else "Perspektivisch") + " – klicken zum Umschalten (P)")
        if save:
            from .. import settings
            settings.set("parallel_projection", bool(parallel))
            self.log(f"Projektion: {'parallel' if parallel else 'perspektivisch'}")

    def _fit(self):
        self.viewer.plotter.reset_camera()
        self.viewer.plotter.render()

    # ------------------------------------------------------- Seitenpanels
    def _build_left(self):
        pf, pl, _ = panel("Studie", "project")
        pf.setMinimumWidth(280)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        sc.setFrameShape(QFrame.NoFrame)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(0)
        sc.setWidget(w)
        pl.addWidget(sc, 1)

        # --- Studie
        c, cl = card("Studie")
        row = QHBoxLayout()
        self.cmb_study = QComboBox()
        self.cmb_study.currentIndexChanged.connect(self._on_study_changed)
        row.addWidget(self.cmb_study, 1)
        add = QPushButton()
        add.setProperty("class", "round")
        set_icon(add, "plus")
        add.setIconSize(QSize(16, 16))
        add.setToolTip("Neue Studie")
        am = QMenu(add)
        for k in (STATIC, MODAL, THERMAL, AERO, FLUID):
            am.addAction(STUDY_NAMES[k], lambda k=k: self.new_study(k))
        add.clicked.connect(lambda: am.exec(add.mapToGlobal(add.rect().bottomLeft())))
        dele = button("", "trash", round_=True, tip="Studie löschen")
        dele.clicked.connect(lambda: self.delete_study())
        row.addWidget(add)
        row.addWidget(dele)
        cl.addLayout(row)
        self.lbl_study_kind = hint("")
        cl.addWidget(self.lbl_study_kind)
        lay.addWidget(c)

        lay.addWidget(self._build_flow_card())

        # --- Werkstoff
        self.card_mat, cl = card("Werkstoff")
        g = QFormLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        self.cmb_body = QComboBox()
        self.cmb_body.currentIndexChanged.connect(self._refresh_material)
        g.addRow(QLabel("Körper"), self.cmb_body)
        self.cmb_mat = QComboBox()
        self.cmb_mat.setMaxVisibleItems(25)
        self._fill_material_combo()
        self.cmb_mat.activated.connect(self._on_material_chosen)
        g.addRow(QLabel("Werkstoff"), self.cmb_mat)
        self.lbl_build = QLabel("Druckrichtung")
        self.cmb_build = QComboBox()
        self.cmb_build.addItems(["X  (Layer in YZ-Ebene)", "Y  (Layer in XZ-Ebene)", "Z  (Layer in XY-Ebene)"])
        self.cmb_build.setCurrentIndex(2)
        self.cmb_build.setToolTip("Aufbaurichtung beim Drucken im Koordinatensystem des CAD-Modells.\n"
                                  "Die Layer liegen senkrecht dazu.")
        self.cmb_build.currentIndexChanged.connect(self._on_build_axis)
        g.addRow(self.lbl_build, self.cmb_build)
        cl.addLayout(g)
        print_at = cl.count()          # Druckeinstellungen direkt unter Werkstoff/Druckrichtung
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
        self.lbl_print_hint = hint("Werte für massives Material (100 % Füllung). Layerhaftung hängt stark von "
                                   "Düsentemperatur, Kühlung und Trocknung ab – eigene Zugproben sind genauer.")
        cl.addWidget(self.lbl_print_hint)
        # Slicer-Einstellungen: Wände/Deck-/Bodenlagen massiv, Kern mit Füllung
        self.print_box = QWidget()
        pv = QVBoxLayout(self.print_box)
        pv.setContentsMargins(0, 4, 0, 8)
        pv.setSpacing(4)
        t = QLabel("Druckeinstellungen")
        t.setProperty("class", "cardTitle")
        pv.addWidget(t)
        grow = QHBoxLayout()
        grow.setSpacing(6)
        self.btn_gcode = button("G-Code laden …", "open", tip="Bahnen aus einem Slicer-G-Code übernehmen "
                                "(PrusaSlicer, OrcaSlicer, Bambu Studio .gcode.3mf, Cura). Wände, Füllung und Lagen kommen dann "
                                "aus dem G-Code statt aus den Feldern unten.")
        self.btn_gcode.clicked.connect(self._choose_gcode)
        self.btn_gcode_clear = button("", "clear", round_=True, tip="G-Code entfernen, wieder mit den Feldern rechnen")
        self.btn_gcode_clear.clicked.connect(lambda: self._set_gcode(""))
        self.btn_gcode.setMinimumWidth(0)
        self.btn_gcode.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        grow.addWidget(self.btn_gcode, 1)
        grow.addWidget(self.btn_gcode_clear)
        pv.addLayout(grow)
        self.lbl_gcode = hint("")
        pv.addWidget(self.lbl_gcode)
        psf = QFormLayout()
        self.ps_form = psf
        psf.setHorizontalSpacing(8)
        psf.setVerticalSpacing(4)
        self.ps_wall = dspin(0, 50, 0.8, 2, "mm", 0.4)
        self.ps_wall.setToolTip("Wandstärke = Anzahl Wände × Linienbreite (z. B. 2 × 0,4 mm)")
        self.ps_infill = dspin(0, 100, 15, 0, "%", 5)
        self.ps_pattern = QComboBox()
        from ..materials import INFILL_PATTERNS
        self.ps_pattern.addItems(list(INFILL_PATTERNS))
        self.ps_pattern.setToolTip("Gyroid: in allen Richtungen ähnlich steif.\nGitter/Dreiecke: quer zu den Layern "
                                   "deutlich steifer als in der Ebene.\nKubisch: weich, wenig Material.")
        self.ps_top = QSpinBox()
        self.ps_top.setRange(0, 100)
        self.ps_bottom = QSpinBox()
        self.ps_bottom.setRange(0, 100)
        self.ps_layer = dspin(0.02, 2.0, 0.2, 2, "mm", 0.04)
        for lab, wid in (("Wandstärke", self.ps_wall), ("Fülldichte", self.ps_infill), ("Füllmuster", self.ps_pattern),
                       ("Decklagen (oben)", self.ps_top), ("Bodenlagen (unten)", self.ps_bottom),
                       ("Schichthöhe", self.ps_layer)):
            psf.addRow(QLabel(lab), wid)
        for wid in (self.ps_wall, self.ps_infill, self.ps_top, self.ps_bottom, self.ps_layer):
            wid.valueChanged.connect(self._on_print_settings)
        self.ps_pattern.currentIndexChanged.connect(self._on_print_settings)
        pv.addLayout(psf)
        self.lbl_ps_hint = hint("Wände, Deck- und Bodenlagen rechnen massiv, der Kern mit der Füllung (Richtwerte je "
                                "Muster). Alternativ G-Code laden: dann zählen die echten Bahnen.")
        pv.addWidget(self.lbl_ps_hint)
        cl.insertWidget(print_at, self.print_box)
        lay.addWidget(self.card_mat)

        # --- Randbedingungen
        c, cl = card("Randbedingungen & Lasten")
        row = QHBoxLayout()
        self.btn_add_bc = QToolButton()
        self.btn_add_bc.setText("Hinzufügen")
        set_icon(self.btn_add_bc, "plus")
        self.btn_add_bc.setIconSize(QSize(16, 16))
        self.btn_add_bc.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_add_bc.setPopupMode(QToolButton.InstantPopup)
        self.btn_add_bc.setCursor(Qt.PointingHandCursor)
        self.menu_bc = QMenu(self.btn_add_bc)
        self.btn_add_bc.setMenu(self.menu_bc)
        row.addWidget(self.btn_add_bc)
        row.addStretch(1)
        rm = button("", "trash", round_=True, tip="Ausgewählte Randbedingung löschen")
        rm.clicked.connect(lambda: self.delete_bc())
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

        # --- Statik: große Verformung
        self.card_static, cl = card("Rechnung")
        self.chk_nl = QCheckBox("Große Verformung (nichtlinear)")
        self.chk_nl.toggled.connect(lambda on: setattr(self.study, "nonlinear", on))
        cl.addWidget(self.chk_nl)
        cl.addWidget(hint("Für weiche oder dünne Teile, die sich stark biegen (Clips, Schnapphaken, Blattfedern). "
                          "Die Last wird in Stufen aufgebracht und folgt der Drehung des Teils; dauert etwa 5- bis "
                          "20-mal so lange. Fließen und Bruch werden nicht nachgebildet."))
        lay.addWidget(self.card_static)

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
        f.addRow(QLabel("Elemente je 360°"), self.sp_curv)
        cl.addLayout(f)
        self.chk_mesh_edges = QCheckBox("Netzlinien anzeigen")
        self.chk_mesh_edges.toggled.connect(lambda _: self._show_geometry(reset_camera=False))
        cl.addWidget(self.chk_mesh_edges)
        self.lbl_mesh = hint("Noch kein Netz.")
        cl.addWidget(self.lbl_mesh)
        lay.addWidget(c)
        lay.addStretch(1)
        make_shrinkable(w)
        return pf

    def _build_viewbar(self):
        bar = QFrame()
        bar.setObjectName("viewbar")
        l = QHBoxLayout(bar)
        l.setContentsMargins(8, 3, 8, 3)
        l.setSpacing(2)
        for name, tip, fn in (("cube", "Ansichtsauswahl (Leertaste)", self._space),
                              ("iso", "Isometrisch", lambda: self.viewer.view("iso")),
                              ("fit", "Einpassen", self._fit),
                              ("front", "Vorne", lambda: self.viewer.view("front")),
                              ("top", "Oben", lambda: self.viewer.view("top")),
                              ("right", "Rechts", lambda: self.viewer.view("right")),
                              ("persp", "Projektion umschalten (P)",
                               lambda: self._set_projection(not self.viewer.parallel)),
                              (None, None, None),
                              ("select", "Geometrie und Randbedingungen", lambda: self._show_geometry(False)),
                              ("result", "Ergebnis", lambda: self._show_result()),
                              ("clear", "Auswahl aufheben (Esc)", self._clear_selection),
                              ("camera", "Bild speichern", self.save_screenshot)):
            if name is None:
                s = QFrame()
                s.setProperty("class", "vsep")
                l.addWidget(s)
                continue
            b = button("", name, round_=True, tip=tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            l.addWidget(b)
            if name == "persp":
                self.btn_proj = b
        return bar

    def _build_right(self):
        pf, pl, _ = panel("Auswertung", "result")
        pf.setMinimumWidth(270)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(8, 6, 8, 8)
        tabs = QTabWidget()
        self.right_tabs = tabs
        self.assess_area = QScrollArea()
        self.assess_area.setWidgetResizable(True)
        self.assess_area.setFrameShape(QFrame.NoFrame)
        self.assess_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        aw = QWidget()
        self.assess_lay = QVBoxLayout(aw)
        self.assess_lay.setContentsMargins(4, 8, 4, 8)
        self.assess_lay.setSpacing(10)
        self.assess_area.setWidget(aw)
        tabs.addTab(self.assess_area, "Bewertung")
        self.tbl_summary = QTableWidget(0, 2)
        self.tbl_summary.horizontalHeader().setVisible(False)
        self.tbl_summary.verticalHeader().setVisible(False)
        self.tbl_summary.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tbl_summary.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tbl_summary.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl_summary.setWordWrap(True)
        self.tbl_summary.setShowGrid(False)
        self.tbl_summary.setAlternatingRowColors(True)
        tabs.addTab(self.tbl_summary, "Werte")
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        tabs.addTab(self.txt_log, "Protokoll")
        from .convergence import ConvergencePlot
        self.conv_plot = ConvergencePlot()
        tabs.addTab(self.conv_plot, "Verlauf")
        self._conv_tab = tabs.indexOf(self.conv_plot)
        tabs.setTabVisible(self._conv_tab, False)
        il.addWidget(tabs)
        pl.addWidget(inner, 1)
        self._show_assessment(None)
        return pf

    def _build_timeline(self):
        bar = QFrame()
        bar.setObjectName("timeline")
        bar.setFixedHeight(46)
        l = QHBoxLayout(bar)
        l.setContentsMargins(14, 4, 18, 4)
        l.setSpacing(4)
        t = QLabel("Animation")
        t.setProperty("class", "panelTitle")
        l.addWidget(t)
        l.addSpacing(10)
        self.btn_first = button("", "first", round_=True, tip="Unbelastet (0 %)")
        self.btn_prev = button("", "prev", round_=True, tip="Schritt zurück")
        self.btn_anim = button("", "play", round_=True, tip="Animation abspielen / anhalten")
        self.btn_anim.setCheckable(True)
        self.btn_next = button("", "next", round_=True, tip="Schritt vor")
        self.btn_last = button("", "last", round_=True, tip="Volle Last (100 %)")
        for b in (self.btn_first, self.btn_prev, self.btn_anim, self.btn_next, self.btn_last):
            b.setFocusPolicy(Qt.NoFocus)
            l.addWidget(b)
        self.btn_anim.toggled.connect(self._toggle_anim)
        self.btn_first.clicked.connect(lambda: self._seek(0.0))
        self.btn_last.clicked.connect(lambda: self._seek(1.0))
        self.btn_prev.clicked.connect(lambda: self._seek(self.viewer.frame - 0.05))
        self.btn_next.clicked.connect(lambda: self._seek(self.viewer.frame + 0.05))
        l.addSpacing(10)
        self.sld_time = QSlider(Qt.Horizontal)
        self.sld_time.setRange(0, 100)
        self.sld_time.setValue(100)
        self.sld_time.setCursor(Qt.PointingHandCursor)
        self.sld_time.setFocusPolicy(Qt.NoFocus)
        self.sld_time.valueChanged.connect(self._on_slider)
        l.addWidget(self.sld_time, 1)
        l.addSpacing(10)
        self.lbl_time = QLabel("Last 100 %")
        self.lbl_time.setObjectName("timeLabel")
        l.addWidget(self.lbl_time)
        self.timeline = bar
        bar.setEnabled(False)
        return bar

    def _build_statusbar(self):
        bar = QFrame()
        bar.setObjectName("statusbar")
        bar.setFixedHeight(26)
        l = QHBoxLayout(bar)
        l.setContentsMargins(14, 0, 14, 0)
        self.probe_label = QLabel("")
        l.addWidget(self.probe_label, 1)
        l.addWidget(QLabel("Leertaste: Ansichtsauswahl   ·   P: Perspektive/Parallel   ·   F5: Rechnen   ·   "
                           "Esc: Auswahl aufheben"))
        return bar

    # ------------------------------------------------------ Bewertung
    def _show_assessment(self, a):
        lay = self.assess_lay
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if a is None:
            lay.addWidget(hint("Noch kein Ergebnis. Nach dem Rechnen steht hier in Klartext, ob das Bauteil "
                               "hält, knapp ist oder deutlich überdimensioniert."))
            lay.addStretch(1)
            return
        v = QFrame()
        v.setObjectName("verdict")
        v.setStyleSheet(f"QFrame#verdict {{ border-left: 4px solid {a.color}; }}")
        vl = QVBoxLayout(v)
        vl.setContentsMargins(14, 10, 12, 12)
        vl.setSpacing(4)
        b = QLabel(a.badge.upper())
        b.setObjectName("verdictBadge")
        b.setStyleSheet(f"color: {a.color};")
        h = QLabel(a.headline)
        h.setObjectName("verdictHead")
        h.setWordWrap(True)
        t = QLabel(a.conclusion)
        t.setObjectName("verdictText")
        t.setWordWrap(True)
        for w in (b, h, t):
            vl.addWidget(w)
        lay.addWidget(v)
        for f in a.findings:
            from ..interpret import LEVELS
            col = LEVELS[f.level][1]
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(2, 0, 0, 0)
            rl.setSpacing(8)
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {col}; font-size: 13px;")
            dot.setAlignment(Qt.AlignTop)
            rl.addWidget(dot)
            col_w = QWidget()
            cl = QVBoxLayout(col_w)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setSpacing(1)
            tt = QLabel(f.title)
            tt.setProperty("class", "findingTitle")
            tt.setWordWrap(True)
            tx = QLabel(f.text)
            tx.setProperty("class", "findingText")
            tx.setWordWrap(True)
            cl.addWidget(tt)
            cl.addWidget(tx)
            rl.addWidget(col_w, 1)
            lay.addWidget(row)
        if getattr(a, "pdf", True):
            pdf = button("PDF-Bericht erstellen", "pdf")
            pdf.clicked.connect(lambda: self.export_pdf())
            lay.addWidget(pdf, 0, Qt.AlignLeft)
        lay.addStretch(1)

    def _bc_nodes(self, r) -> dict:
        out = {}
        for b in self.study.bcs:
            if b.enabled and b.kind in ("fixed", "displacement", "force", "pressure", "bolt"):
                s = set()
                for f in list(b.faces) + list(b.faces2):
                    t = r.mesh.face_tris.get(f)
                    if t is not None:
                        s.update(int(x) for x in t.ravel())
                out[b.label()] = s
        return out

    # ------------------------------------------------------ Tastatur
    def _space(self):
        if self.geo is None:
            return
        self.btn_anim.setChecked(False)
        self.viewer.toggle_view_selector()

    def _escape(self):
        if self.viewer.view_selector_visible():
            self.viewer.hide_view_selector()
        else:
            self._clear_selection()

    # ------------------------------------------------------ Animation
    def _toggle_anim(self, on):
        set_icon(self.btn_anim, "pause" if on else "play")
        if on:
            if self.viewer.mode != "result":
                self._show_result()
            if not self.viewer.can_animate():
                self.btn_anim.setChecked(False)
                return
            self.viewer.start_animation()
        else:
            self.viewer.stop_animation()

    def _seek(self, f):
        self.btn_anim.setChecked(False)
        f = min(max(f, 0.0), 1.0)
        self.viewer.set_frame(f)
        self._on_anim_frame(f)

    def _on_slider(self, v):
        if self._sync:
            return
        self.btn_anim.setChecked(False)
        self.viewer.set_frame(v / 100)
        self._time_label(v / 100)

    def _on_anim_frame(self, f):
        self._sync = True
        self.sld_time.setValue(int(round(f * 100)))
        self._sync = False
        self._time_label(f)

    def _time_label(self, f):
        if self.viewer._particles is not None:
            self.lbl_time.setText(f"Teilchen t = {f * self.viewer.particle_period / 1000:.3g} s")
            return
        r = self._current_result()
        if r is not None and r.kind == MODAL:
            self.lbl_time.setText(f"Ausschlag {np.sin(np.pi * (f - 0.5)) * 100:+.0f} %")
        else:
            self.lbl_time.setText(f"Last {f * getattr(self, '_load_cap', 1.0) * 100:.0f} %")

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
        self.worker.progress.connect(self._on_flow_progress)
        self.worker.done.connect(on_done)
        self.worker.failed.connect(lambda m: self._error("Fehler", m))
        self.worker.finished.connect(self._worker_finished)
        self.worker.start()

    def _worker_finished(self):
        for b in (self.btn_open, self.btn_mesh, self.btn_solve):
            b.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.progress.hide()

    # =========================================================== Datei
    def open_cad_dialog(self):
        if self._busy():
            return
        p, _ = QFileDialog.getOpenFileName(self, "CAD-Datei öffnen", os.path.dirname(self.cad_path), FILE_FILTER)
        if p:
            self.project_path = ""          # neues Modell = neues Projekt
            self.load_cad(p, keep_studies=False)

    def load_cad(self, path, keep_studies=False, then=None):
        def job(path, log):
            geo, src = open_cad(path, log=log)
            if geo.kind == "stl":                       # Vorschau = Dreiecke der Datei, ohne gmsh
                pts, ftris = geom.face_triangulation()
            else:                                       # gmsh im Hilfsprozess: Absturz reißt SimCraft nicht mit
                pts, ftris = gmsh_worker.preview(geo, log=log)
            return geo, src, pts, ftris

        def done(r):
            geo, src, pts, ftris = r
            self.geo, self.cad_path = geo, geo.path
            self.mesh = self.fe = None
            self.results.clear()
            self.domains.clear()
            self.flow_meshes.clear()
            self.flow_results.clear()
            self.flow_fields.clear()
            self.preview = (pts, ftris)
            if not keep_studies:
                self.studies = [Study(STATIC, name="Statik 1")]
                self.cur = 0
            for s in self.studies:
                s.cad_path = geo.path
            self.selection.clear()
            self._update_title()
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

    def open_settings(self):
        from .settings_dialog import SettingsDialog
        SettingsDialog(self).exec()

    def set_solidcraft_path(self):
        p, _ = QFileDialog.getOpenFileName(self, "solidcraft-cli.exe auswählen", "", "solidcraft-cli.exe (solidcraft-cli.exe)")
        if p:
            from .. import settings
            settings.set("solidcraft_cli", p)
            self.log(f"SolidCraft-CLI: {p}")

    def _update_title(self):
        if self.project_path:
            name = os.path.basename(self.project_path)
        elif self.cad_path:
            name = os.path.basename(self.cad_path)
        else:
            name = "Ohne Titel"
        self.doc_tab.setText(name)
        self.setWindowTitle(f"SimCraft – {name}")

    def save_project(self, ask=False):
        if not self.cad_path:
            QMessageBox.information(self, "Nichts zu speichern", "Bitte zuerst eine CAD-Datei öffnen.")
            return
        if not self.project_path or ask or not self.project_path.lower().endswith(proj.EXT):
            start = self.project_path if self.project_path.lower().endswith(proj.EXT) else \
                os.path.splitext(self.project_path or self.cad_path)[0] + proj.EXT
            p, _ = QFileDialog.getSaveFileName(self, "Projekt speichern", start, "SimCraft-Projekt (*.simcraft)")
            if not p:
                return
            if not p.lower().endswith(proj.EXT):
                p += proj.EXT
            self.project_path = p
        d = {"version": __version__, "cad_path": self.cad_path,
             "mesh": {"auto": self.chk_auto.isChecked(), "size": self.sp_size.value(),
                      "fine": self.sp_fine.currentIndex(), "curvature": self.sp_curv.value()},
             "studies": [json.loads(s.to_json()) for s in self.studies], "current": self.cur}
        extra = self._flow_files_for_project()
        try:
            proj.save(self.project_path, d, self.cad_path, extra)
        except OSError as ex:
            self._error("Speichern fehlgeschlagen", str(ex))
            return
        n_flow = len({k.split("/")[1] for k in extra})
        self.log(f"Projekt gespeichert (mit eingebettetem CAD-Modell"
                 + ((f" und {n_flow} Strömungsergebnissen" if n_flow > 1 else " und 1 Strömungsergebnis")
                    if n_flow else "")
                 + f"): {self.project_path}")
        self._set_status("Projekt gespeichert")
        self._update_title()

    def open_project(self, p=None):
        if self._busy():
            return
        if not p:
            p, _ = QFileDialog.getOpenFileName(self, "Projekt öffnen", os.path.dirname(self.project_path),
                                               proj.FILTER)
        if not p:
            return
        try:
            d, cad = proj.load(p)
        except Exception as ex:  # noqa: BLE001
            self._error("Projekt nicht lesbar", f"{os.path.basename(p)}: {ex}")
            return
        if not cad:
            QMessageBox.warning(self, "CAD fehlt", f"CAD-Datei nicht gefunden:\n{d.get('cad_path', '')}\n"
                                "Bitte neu auswählen.")
            cad, _ = QFileDialog.getOpenFileName(self, "CAD-Datei", "", FILE_FILTER)
            if not cad:
                return
        # alte .femsim-Projekte werden beim naechsten Speichern als .simcraft angelegt
        self.project_path = p if p.lower().endswith(proj.EXT) else ""
        self.studies = [Study.from_json(json.dumps(s)) for s in d["studies"]] or [Study()]
        self.cur = min(d.get("current", 0), len(self.studies) - 1)
        m = d.get("mesh", {})
        self.chk_auto.setChecked(m.get("auto", True))
        self.sp_size.setValue(m.get("size", 5.0))
        self.sp_fine.setCurrentIndex(m.get("fine", 1))
        self.sp_curv.setValue(m.get("curvature", 12))
        self.load_cad(cad, keep_studies=True, then=lambda: self._restore_flow(p))

    # Strömungsergebnisse im Projekt: Gebiet, Netz und Ergebnis je Studie unter flow/<Index>/ – nach dem Öffnen
    # muss nicht neu gerechnet werden (SU2 braucht dafür Minuten).
    FLOW_MESH_FILES = ("domain.json", "domain.brep", "mesh.json", "mesh.su2", "mesh_view.npz")
    FLOW_CASE_FILES = ("restart.csv", "history.csv", "result.json")

    def _flow_files_for_project(self) -> dict[str, str]:
        extra = {}
        for i, st in enumerate(self.studies):
            fr, me, de = (self.flow_results.get(id(st)), self.flow_meshes.get(id(st)), self.domains.get(id(st)))
            if not st.is_flow or not (fr and me and de) or fr[1] != self._mesh_signature(st):
                continue
            mdir, case = os.path.dirname(me[0].su2), fr[0].case_dir
            for f in self.FLOW_MESH_FILES:
                extra[f"flow/{i}/{f}"] = os.path.join(mdir, f)
            for f in self.FLOW_CASE_FILES:
                extra[f"flow/{i}/solve/{f}"] = os.path.join(case, f)
        return extra

    def _restore_flow(self, project_path):
        """Gespeicherte Strömungsergebnisse aus dem Projekt laden (Hintergrund)."""
        import tempfile
        from ..cfd import domain as cfd_domain, mesh as cfd_mesh, run as cfd_run, fields as cfd_fields
        base = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "SimCraft", "cfd")
        studies = [(i, st) for i, st in enumerate(self.studies) if st.is_flow]
        if not studies:
            return
        sigs = {id(st): (self._domain_signature(st), self._mesh_signature(st)) for _, st in studies}

        def job(log):
            out = []
            for i, st in studies:
                d = os.path.join(base, f"{os.getpid()}_{id(st)}")
                shutil.rmtree(d, ignore_errors=True)
                names = proj.extract(project_path, f"flow/{i}/", d)
                if "solve/result.json" not in names or "mesh.json" not in names:
                    continue
                try:
                    dom = cfd_domain.FlowDomain.load(os.path.join(d, "domain.json"))
                    dom.brep = os.path.join(d, "domain.brep")
                    m = cfd_mesh.FlowMesh.load(os.path.join(d, "mesh.json"))
                    m.su2 = os.path.join(d, "mesh.su2")
                    r = cfd_run.FlowResult.load(os.path.join(d, "solve", "result.json"))
                    r.case_dir = os.path.join(d, "solve")
                    ff = cfd_fields.load(r.case_dir, d, st.kind, st.flow.fluid.rho, st.flow.fluid.mu, r.q_ref, dom)
                    ff.grid()
                    out.append((st, dom, cfd_domain.preview(dom), m, self._flow_mesh_view(m, dom), r, ff))
                    log(f"Strömungsergebnis „{st.name}“ geladen ({r.iterations} Iterationen)")
                except Exception as ex:  # noqa: BLE001 – dann eben neu rechnen
                    log(f"Strömungsergebnis „{st.name}“ nicht lesbar: {ex}")
            return out

        def done(out):
            for st, dom, prev, m, view, r, ff in out:
                dsig, msig = sigs[id(st)]
                self.domains[id(st)] = (dom, prev, dsig)
                self.flow_meshes[id(st)] = (m, view, msig)
                self.flow_results[id(st)] = (r, msig)
                self.flow_fields[id(st)] = ff
            if out:
                self._set_status(f"{len(out)} Strömungsergebnisse geladen" if len(out) > 1
                                 else "1 Strömungsergebnis geladen")
                self._refresh_study()
        self._start(job, (), done, "Lade Strömungsergebnisse …")

    def register_file_type(self):
        if not getattr(sys, "frozen", False):
            QMessageBox.information(self, "Dateityp", "Nur in der fertigen SimCraft.exe verfügbar.")
            return
        exe = sys.executable
        ico = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(exe)), "simcraft.ico")
        try:
            proj.register_file_type(exe, ico)
        except Exception as ex:  # noqa: BLE001
            self._error("Dateityp", str(ex))
            return
        self.log(f".simcraft-Dateien öffnen jetzt mit {exe} (nur für diesen Benutzer)")
        QMessageBox.information(self, "Dateityp", ".simcraft-Projekte öffnen sich jetzt per Doppelklick mit "
                                f"SimCraft.\n\n{exe}\n\nWird der Ordner verschoben, einfach erneut ausführen.")

    def about(self):
        QMessageBox.about(self, "Über SimCraft",
                          f"<b>SimCraft {__version__}</b><br>Lineare FEM: Statik, Modal, stationäre Thermik.<br>"
                          "Quadratische Tetraeder (Tet10), Löser Intel MKL PARDISO (mehrkernig), "
                          "Vernetzung gmsh/OpenCASCADE.<br><br>Einheiten: mm, N, MPa, s, °C, W.<br>"
                          "Projekte: .simcraft (enthält das CAD-Modell).<br><br>"
                          "Freie Software unter der GNU GPL v3. Verwendete Open-Source-Komponenten und ihre Lizenzen: "
                          "LICENSES.md im Programmordner.<br>"
                          "<a href='https://github.com/cortress/SimCraft'>github.com/cortress/SimCraft</a>")

    # ========================================================== Studien
    def new_study(self, kind):
        n = sum(1 for s in self.studies if s.kind == kind) + 1
        short = {STATIC: "Statik", MODAL: "Modal", THERMAL: "Thermik", AERO: "Aero", FLUID: "Strömung"}[kind]
        st = Study(kind, name=f"{short} {n}", cad_path=self.cad_path)
        base = self.study
        st.materials = dict(base.materials)
        st.default_material = base.default_material
        st.build_axis = base.build_axis
        st.printing = replace(base.printing)
        if kind in (STATIC, MODAL):   # Lagerungen uebernehmen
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
        self.card_static.setVisible(st.kind == STATIC)
        self.chk_nl.blockSignals(True)
        self.chk_nl.setChecked(bool(getattr(st, "nonlinear", False)))
        self.chk_nl.blockSignals(False)
        self.card_flow.setVisible(st.is_flow)
        self.card_mat.setVisible(not st.is_flow)
        self.btn_domain.setVisible(st.is_flow)
        self.btn_stop.setVisible(st.is_flow)
        self.right_tabs.setTabVisible(self._conv_tab, st.is_flow)
        self.btn_mesh.setToolTip("Strömungsnetz erzeugen (Tetraeder + Wandschichten)" if st.is_flow
                                 else "Netz erzeugen")
        if st.is_flow:
            self._fill_flow_card()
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
                if k == "bolt":
                    self.menu_bc.addSeparator()
                self.menu_bc.addAction(name, lambda k=k: self.add_bc(k))
        for k, b in self._bc_btns.items():
            b.setVisible(st.kind in BC_TYPES[k][1])
        for g, s, kinds in self._bc_groups:
            vis = any(st.kind in BC_TYPES[k][1] for k in kinds)
            g.setVisible(vis)
            s.setVisible(vis)
        self._updating = False
        self._refresh_material()
        self._refresh_bc_list()
        r = self.results.get(id(st))
        if r:
            self._fill_result_ui(r)
        else:
            self.resultbar.setEnabled(False)
            self.timeline.setEnabled(False)
            self.tbl_summary.setRowCount(0)
            self.assessment = None
            self._show_assessment(None)
            if self.viewer.mode == "result":
                self._show_geometry(reset_camera=False)
            fr = self.flow_results.get(id(st)) if st.is_flow else None
            if fr is not None:
                self.conv_plot.clear()
                self._show_flow_result(fr[0])

    # ========================================================= Strömung
    def _build_flow_card(self):
        """Karte „Strömung“ (nur AERO/FLUID): Fluid, Anströmung/Windkanal bzw. Fluidraum, Turbulenz."""
        self.card_flow, cl = card("Strömung")
        f = QFormLayout()
        f.setHorizontalSpacing(8)
        f.setVerticalSpacing(6)
        self.flow_form = f
        self.cmb_fluid = QComboBox()
        for fl in FLUIDS:
            self.cmb_fluid.addItem(fl.name)
        self.cmb_fluid.activated.connect(lambda i: self._on_flow("fluid", FLUID_LIB[self.cmb_fluid.itemText(i)]))
        f.addRow(QLabel("Fluid"), self.cmb_fluid)
        self.lbl_fluid = hint("")
        f.addRow(self.lbl_fluid)

        def cb(items, attr):
            c = QComboBox()
            for k, txt in items:
                c.addItem(txt, k)
            c.currentIndexChanged.connect(lambda _: self._on_flow(attr, c.currentData()))
            return c

        def sp(lo, hi, dec, suf, attr, step=1.0):
            s = dspin(lo, hi, 0, dec, suf, step)
            s.valueChanged.connect(lambda v: self._on_flow(attr, v))
            return s
        self.flow_w = {
            "velocity": sp(0.0, 1000.0, 2, "m/s", "velocity"),
            "direction": cb([(d, f"{d}  (Strömung nach {d})") for d in FLOW_DIRS], "direction"),
            "ground": cb(list(GROUND_MODES.items()), "ground"),
            "upstream": sp(0.5, 50, 1, "× L", "upstream", 0.5),
            "downstream": sp(1, 100, 1, "× L", "downstream", 1),
            "side": sp(0.5, 50, 1, "× L", "side", 0.5),
            "domain": cb(list(FLUID_DOMAINS.items()), "domain"),
            "turbulence": cb(list(TURB_MODELS.items()), "turbulence"),
            "mesh_level": cb(list(FLOW_MESH_LEVELS.items()), "mesh_level"),
            "solver": cb(list(FLOW_SOLVERS.items()), "solver"),
        }
        labels = {"velocity": "Anströmung", "direction": "Richtung", "ground": "Boden", "upstream": "Vorlauf",
                  "downstream": "Nachlauf", "side": "Seitlich/oben", "domain": "Fluidraum",
                  "turbulence": "Strömungsart", "mesh_level": "Netz", "solver": "Löser"}
        self.flow_w["mesh_level"].setToolTip(
            "Feinheit des Strömungsnetzes. Grob zum Ausprobieren, Mittel als Standard, Fein für das Endergebnis.\n"
            "Alle Größen skalieren gemeinsam (Wand, Nachlauf, außen).")
        self.flow_w["domain"].setToolTip(
            "Hohlraum im Bauteil: Das Fluid fließt im Inneren (Rohr, Kanal). Für Einlass und Auslass die ebene "
            "Stirnfläche um die Öffnung anklicken – SimCraft setzt die Deckel selbst.\n"
            "Bauteil = Fluidkörper: Im CAD wurde der Innenraum selbst als Volumen modelliert.")
        self.flow_w["turbulence"].setToolTip("Automatisch: laminar unter Re 1000 (Aero, Bauteillänge) bzw. 2300 "
                                             "(Durchströmung, Einlass-Ø), sonst turbulent mit SST-Modell.")
        for k, tip in (("upstream", "Abstand des Einlasses vor dem Bauteil in Bauteillängen L"),
                       ("downstream", "Abstand des Auslasses hinter dem Bauteil in Bauteillängen L"),
                       ("side", "Abstand der Kanalwände seitlich und oben in Bauteillängen L")):
            self.flow_w[k].setToolTip(tip)
        self.flow_w["solver"].setToolTip(
            "SU2 (eingebaut, alle Prozessorkerne) rechnet Rohre, Kanäle und Umströmung.\n"
            "OpenFOAM (Zusatzpaket, ein Kern) rechnet Düsen und Sprinkler mit Austritt ins Freie stabil, an denen "
            "SU2 scheitert.\nAutomatisch: OpenFOAM bei Austritt ins Freie, wenn installiert, sonst SU2.")
        self._flow_aero_rows = ("velocity", "direction", "ground", "upstream", "downstream", "side")
        for k, w in self.flow_w.items():
            f.addRow(QLabel(labels[k]), w)
            if k == "domain":
                self.chk_free = QCheckBox("Austritt ins Freie (Düse, Sprinkler)")
                self.chk_free.setToolTip(
                    "Der Strahl tritt in einen Umgebungsraum um das Bauteil aus (Umgebungsdruck an dessen Rand).\n"
                    "Nur den Einlass anklicken – ein Auslass ist nicht nötig. Geht auch, wenn die Austrittsöffnung "
                    "auf einer gekrümmten Fläche liegt (Schlitz, Fächerdüse).")
                self.chk_free.toggled.connect(lambda v: self._on_flow("free_outlet", bool(v)))
                f.addRow(self.chk_free)
        cl.addLayout(f)
        self.lbl_flow_info = hint("")
        cl.addWidget(self.lbl_flow_info)
        self.chk_domain = QCheckBox("Strömungsgebiet anzeigen")
        self.chk_domain.setChecked(True)
        self.chk_domain.toggled.connect(lambda _: self._draw_overlays())
        cl.addWidget(self.chk_domain)
        self.lbl_domain = hint("Noch kein Gebiet – „Gebiet“ im Menüband erzeugt es.")
        cl.addWidget(self.lbl_domain)
        self.chk_layers = QCheckBox("Wandschichten (Prismen)")
        self.chk_layers.setToolTip(
            "Dünne Zellschichten an den haftenden Wänden. Nötig für genaue Wandreibung, Druckverlust und "
            "Widerstand.\nTurbulent: erste Zellhöhe für y⁺ ≈ 1 aus Geschwindigkeit, Fluid und Bauteilgröße. "
            "Wo kein Platz ist (Spalte, Berührstellen), laufen die Schichten aus.")
        self.chk_layers.toggled.connect(lambda v: self._on_flow("layers", bool(v)))
        cl.addWidget(self.chk_layers)
        self.chk_flow_mesh = QCheckBox("Netz anzeigen (Schnitt)")
        self.chk_flow_mesh.setChecked(True)
        self.chk_flow_mesh.toggled.connect(lambda _: self._draw_overlays())
        cl.addWidget(self.chk_flow_mesh)
        self.lbl_flow_mesh = hint("Noch kein Netz – „Vernetzen“ im Menüband erzeugt es.")
        cl.addWidget(self.lbl_flow_mesh)
        t = QLabel("Empfehlungen")
        t.setStyleSheet("font-weight: 600; margin-top: 6px;")
        cl.addWidget(t)
        self.lbl_advice = QLabel("")
        self.lbl_advice.setWordWrap(True)
        self.lbl_advice.setTextFormat(Qt.RichText)
        cl.addWidget(self.lbl_advice)
        self.btn_advice = button("Empfehlungen übernehmen", "check", primary=True)
        self.btn_advice.clicked.connect(self._apply_advice)
        cl.addWidget(self.btn_advice)
        self.btn_general = button("Allgemeine Hinweise ▸")
        self.btn_general.setCheckable(True)
        from ..cfd.advice import GENERAL
        self.lbl_general = hint("".join(f"• {g}\n" for g in GENERAL).strip())
        self.lbl_general.setVisible(False)
        self.btn_general.toggled.connect(lambda v: (self.lbl_general.setVisible(v), self.btn_general.setText(
            "Allgemeine Hinweise ▾" if v else "Allgemeine Hinweise ▸")))
        cl.addWidget(self.btn_general)
        cl.addWidget(self.lbl_general)
        self._advice = []
        return self.card_flow

    @staticmethod
    def _advice_color(level):
        return {"warn": "#E8A33D", "tip": style.ACCENT_INK, "info": f"rgba({style.FG},150)",
                "ok": style.ACCENT_INK}[level]
    ADVICE_MARKS = {"warn": "⚠", "tip": "➜", "info": "•", "ok": "✓"}

    def _update_advice(self):
        """Empfehlungen aus Gebiet, Netz und Ergebnis der aktuellen Studie neu bestimmen und anzeigen."""
        st = self.study
        if not st.is_flow:
            return
        from ..cfd import advice
        dom = self.domains.get(id(st), (None,))[0]
        m = self.flow_meshes.get(id(st), (None,))[0]
        r = self.flow_results.get(id(st), (None,))[0]
        try:
            self._advice = advice.recommend(st, dom, m, r, n_bodies=len(self.geo.volumes) if self.geo else 1)
        except Exception as ex:  # noqa: BLE001 – Empfehlungen dürfen die Oberfläche nie stören
            self._advice = []
            self.lbl_advice.setText(f"Empfehlungen nicht verfügbar ({ex}).")
            self.btn_advice.setVisible(False)
            return
        if not self._advice:
            self.lbl_advice.setText(f"<span style='color:rgba({style.FG},150)'>Keine – Einstellungen passen. "
                                    "Nach „Gebiet“, „Vernetzen“ und „Rechnen“ kommen weitere hinzu.</span>")
        else:
            rows = []
            for a in self._advice:
                c = self._advice_color(a.level)
                extra = f"<br><i style='color:{style.ACCENT_INK}'>Übernehmen: {a.describe_apply()}</i>" if a.apply else ""
                rows.append(f"<p style='margin:0 0 6px 0'><b style='color:{c}'>{self.ADVICE_MARKS[a.level]} "
                            f"{tr(a.title)}</b><br><span style='color:{style.TEXT_BODY}'>{tr(a.text)}</span>"
                            f"{extra}</p>")
            self.lbl_advice.setText("".join(rows))
        n = len(advice.merged_apply(self._advice))
        self.btn_advice.setVisible(n > 0)
        self.btn_advice.setText(f"Empfehlungen übernehmen ({n})")

    def _apply_advice(self):
        from ..cfd import advice
        done = advice.apply(self.study, self._advice)
        if done:
            self.log("Empfehlungen übernommen: " + "; ".join(done))
            self._fill_flow_card()
            self._update_domain_label()
            self._update_mesh_label()
            self._draw_overlays()

    def _fill_flow_card(self):
        st = self.study
        fs = st.flow
        self._updating = True
        i = self.cmb_fluid.findText(fs.fluid.name)
        if i < 0:
            self.cmb_fluid.addItem(fs.fluid.name)
            i = self.cmb_fluid.count() - 1
        self.cmb_fluid.setCurrentIndex(i)
        for k, w in self.flow_w.items():
            v = getattr(fs, k)
            if isinstance(w, QComboBox):
                w.setCurrentIndex(max(0, w.findData(v)))
            else:
                w.setValue(v)
        aero = st.kind == AERO
        for k in self._flow_aero_rows:
            self.flow_form.setRowVisible(self.flow_w[k], aero)
        self.flow_form.setRowVisible(self.flow_w["domain"], not aero)
        self.flow_form.setRowVisible(self.flow_w["solver"], not aero)
        self.flow_form.setRowVisible(self.chk_free, not aero)
        self.chk_free.setChecked(fs.free_outlet)
        self.chk_free.setEnabled(fs.domain == "cavity")
        self.chk_layers.setChecked(fs.layers)
        self._updating = False
        self._update_flow_info()
        self._update_domain_label()

    def _on_flow(self, attr, value):
        if self._updating:
            return
        setattr(self.study.flow, attr, value)
        if attr == "domain":
            self.chk_free.setEnabled(value == "cavity")
        self._update_flow_info()
        self._update_domain_label()
        if (attr == "velocity" and id(self.study) in self.domains) or id(self.study) in self.flow_meshes:
            self._draw_overlays()

    def _flow_numbers(self):
        """Kennzahlen der Strömung: (Re, Ma, Bezugslänge [m], Geschwindigkeit [m/s]) oder None."""
        st, fs = self.study, self.study.flow
        fl = fs.fluid
        if st.kind == AERO:
            if not self.geo:
                return None
            x0, y0, z0, x1, y1, z1 = self.geo.bbox
            L = max(x1 - x0, y1 - y0, z1 - z0) / 1000
            U = fs.velocity
        else:
            dom = self.domains.get(id(st), (None,))[0]
            inl = [(i, b) for i, b in enumerate(st.bcs) if b.enabled and b.kind == "inlet"]
            if dom is None or not inl:
                return None
            i, b = inl[0]
            A = dom.areas.get(f"inlet_{i}", 0.0) * 1e-6
            if A <= 0:
                return None
            U = {"velocity": b.value, "volume": b.value / 60000 / A, "mass": b.value / fl.rho / A}[b.flow_spec]
            L = (4 * A / np.pi) ** 0.5                          # hydraulischer Durchmesser (Kreis)
        Re = fl.rho * U * L / fl.mu
        Ma = U / fl.c_sound if fl.c_sound else 0.0
        return Re, Ma, L, U

    def _update_flow_info(self):
        st = self.study
        if not st.is_flow:
            return
        fl = st.flow.fluid
        self.lbl_fluid.setText(f"ρ = {fl.rho:.4g} kg/m³ · μ = {fl.mu:.4g} Pa·s · ν = {fl.nu * 1e6:.4g} mm²/s")
        n = self._flow_numbers()
        if n is None:
            self.lbl_flow_info.setText("Reynoldszahl: nach „Gebiet“ (Einlassfläche nötig)." if st.kind == FLUID
                                       else "")
            self._update_advice()
            return
        Re, Ma, L, U = n
        lam = Re < (1000 if st.kind == AERO else 2300)
        mode = {"auto": "laminar" if lam else "turbulent (SST)", "laminar": "laminar",
                "sst": "turbulent (SST)"}[st.flow.turbulence]
        from ..i18n import grp
        re_s = grp(Re)
        txt = (f"Re = {re_s} (Bezug {'Bauteillänge' if st.kind == AERO else 'Einlass-Ø'} "
               f"{L * 1000:.4g} mm, {U:.4g} m/s) → {mode}")
        if fl.gas:
            txt += f" · Ma = {Ma:.3f}"
            if Ma > 0.3:
                txt += " ⚠ über 0,3: Luft verhält sich kompressibel, die Rechnung (inkompressibel) wird ungenau."
        if st.flow.turbulence == "laminar" and not lam:
            txt += " ⚠ Bei dieser Reynoldszahl ist die Strömung praktisch turbulent."
        self.lbl_flow_info.setText(txt)
        self._update_advice()

    def _domain_signature(self, st) -> str:
        d = json.loads(st.to_json())
        d.pop("name", None)
        for b in d.get("bcs", []):
            b.pop("name", None)
            if b.get("kind") in ("inlet", "outlet"):
                b.pop("value", None)
                b.pop("flow_spec", None)
        if d.get("flow"):
            for k in ("velocity", "turbulence", "iterations", "mesh_level", "layers", "v_wall", "solver"):
                d["flow"].pop(k, None)
            d["flow"]["fluid"] = None
        return json.dumps(d, sort_keys=True)

    def _mesh_signature(self, st) -> str:
        """Alles, was das Strömungsnetz bestimmt: Gebiet, Netzstufe, Schichten und (über y⁺) Geschwindigkeit,
        Fluid, Strömungsart und Einlasswerte."""
        fs = st.flow
        inl = [(b.value, b.flow_spec) for b in st.bcs if b.enabled and b.kind == "inlet"]
        return self._domain_signature(st) + json.dumps(
            [fs.mesh_level, fs.layers, fs.velocity, fs.fluid.to_dict(), fs.turbulence, inl, fs.v_wall],
            sort_keys=True)

    def _update_mesh_label(self):
        st = self.study
        if not st.is_flow:
            return
        ent = self.flow_meshes.get(id(st))
        if ent is None:
            self.lbl_flow_mesh.setText("Noch kein Netz – „Vernetzen“ im Menüband erzeugt es.")
            return
        m = ent[0]
        txt = m.summary() + f" ({m.seconds:.0f} s)"
        if m.n_pyramids:
            txt += f"\nSchichten an {100 * m.layer_collapsed:.1f} % der Wand ausgelaufen (kein Platz)"
        if m.warnings:
            txt += "\n⚠ " + "\n⚠ ".join(m.warnings)
        if ent[2] != self._mesh_signature(st):
            txt = "⚠ Einstellungen geändert – neu vernetzen.\n" + txt
        self.lbl_flow_mesh.setText(txt)

    def _update_domain_label(self):
        st = self.study
        if not st.is_flow:
            return
        self._update_mesh_label()
        ent = self.domains.get(id(st))
        if ent is None:
            self.lbl_domain.setText("Noch kein Gebiet – „Gebiet“ im Menüband erzeugt es.")
        elif ent[2] != self._domain_signature(st):
            self.lbl_domain.setText("⚠ Einstellungen geändert – „Gebiet“ neu erzeugen.\n" + ent[0].summary())
        else:
            self.lbl_domain.setText(ent[0].summary() + ("\n⚠ " + "\n⚠ ".join(ent[0].warnings)
                                                         if ent[0].warnings else ""))

    def build_domain(self, then=None):
        """Phase 2: Strömungsgebiet aus dem CAD erzeugen (Hintergrund) und anzeigen."""
        if self._busy():
            return
        if not self.geo:
            self._error("Kein Modell", "Bitte zuerst eine CAD-Datei öffnen.")
            return
        st = self.study
        if not st.is_flow:
            return
        msg = self._check_study()
        if msg:
            QMessageBox.warning(self, "Studie unvollständig", msg)
            return
        from ..cfd import domain as cfd_domain
        import tempfile
        base = os.environ.get("LOCALAPPDATA", tempfile.gettempdir())
        out = os.path.join(base, "SimCraft", "cfd", f"{os.getpid()}_{id(st)}")
        sig = self._domain_signature(st)
        cad = self.cad_path

        def job(log):
            t = time.perf_counter()
            log(f"Strömungsgebiet ({STUDY_NAMES[st.kind]}) …")
            dom = cfd_domain.build(cad, st, out)
            prev = cfd_domain.preview(dom)
            log(dom.summary() + f" ({time.perf_counter() - t:.1f} s)")
            for w in dom.warnings:
                log("WARNUNG: " + w)
            return dom, prev

        def done(r):
            dom, prev = r
            self.domains[id(st)] = (dom, prev, sig)
            self._set_status(f"Strömungsgebiet fertig ({time.perf_counter() - self._t0:.1f} s)")
            self._update_flow_info()
            self._update_domain_label()
            self.chk_domain.setChecked(True)
            self._draw_overlays()
            if callable(then):
                then()
        self._start(job, (), done, "Erzeuge Strömungsgebiet …")

    def build_flow_mesh(self, then=None):
        """Phase 3: Strömungsnetz (Tetraeder + Prismenschichten) im Hintergrund; erzeugt vorher das Gebiet,
        falls es fehlt oder veraltet ist."""
        if self._busy():
            return
        st = self.study
        if not st.is_flow or not self.geo:
            return
        ent = self.domains.get(id(st))
        if ent is None or ent[2] != self._domain_signature(st):
            self.build_domain(then=lambda: self.build_flow_mesh(then))
            return
        from ..cfd import mesh as cfd_mesh
        dom = ent[0]
        out = os.path.dirname(dom.brep)
        sig = self._mesh_signature(st)
        level, layers = st.flow.mesh_level, st.flow.layers

        def job(log):
            m = cfd_mesh.build(dom, st, out, level, layers=layers, log=log)
            log(m.summary() + f" ({m.seconds:.1f} s)")
            for w in m.warnings:
                log("WARNUNG: " + w)
            return m, self._flow_mesh_view(m, dom)

        def done(r):
            m, view = r
            self.flow_meshes[id(st)] = (m, view, sig)
            self._set_status(f"Strömungsnetz fertig ({time.perf_counter() - self._t0:.1f} s)")
            self._update_mesh_label()
            self._update_advice()
            self.chk_flow_mesh.setChecked(True)
            self._draw_overlays()
            if callable(then):
                then()
        self._start(job, (), done, "Vernetze Strömungsgebiet …")

    @staticmethod
    def _flow_mesh_view(m, dom) -> dict:
        """Anzeigedaten: Zellen, die eine Schnittebene durch die Bauteilmitte schneiden (je Zelltyp), und die
        Wandoberfläche. Schnittebene: Aero quer zur Strömung seitlich (Seitenansicht), Fluid senkrecht zur
        kleinsten Ausdehnung des Gebiets."""
        z = np.load(os.path.join(os.path.dirname(m.su2), "mesh_view.npz"))
        X = z["X"].astype(float)                               # mesh_view.npz speichert mm
        bb = np.array(dom.body_bbox if dom.kind == AERO else dom.bbox)
        c = (bb[:3] + bb[3:]) / 2
        if dom.kind == AERO:
            ax = 0 if dom.flow_axis == 1 else 1
        else:
            ax = int(np.argmin(bb[3:] - bb[:3]))
        s = X[:, ax] - c[ax]
        cut = {}
        for key, vtk in (("tets", 10), ("prisms", 13), ("pyramids", 14)):
            el = z[key] if key in z else np.zeros((0, 4), np.int32)
            if not len(el):
                continue
            v = s[el]
            hit = (v.min(axis=1) <= 0) & (v.max(axis=1) >= 0)
            cut[key] = (vtk, el[hit])
        wall = z["tri_wall"] if "tri_wall" in z else np.zeros((0, 3), np.int32)
        return {"X": X, "cut": cut, "wall": wall, "axis": ax, "center": c}

    def _draw_flow_mesh(self, pl, ent) -> list:
        """Schnitt durch das Strömungsnetz: Prismen grün, Pyramiden orange, Tetraeder grau. Legendeneinträge."""
        import pyvista as pv
        m, view, _ = ent
        X = view["X"]
        legend = []
        colors = {"prisms": (89, 178, 51), "pyramids": (229, 160, 61), "tets": (120, 132, 148)}
        names = {"prisms": f"Wandschichten ({m.layers.get('n', 0)})", "pyramids": "Auslauf der Schichten",
                 "tets": "Tetraeder (Kern)"}
        for key, (vtk, el) in view["cut"].items():
            if not len(el):
                continue
            cells = np.hstack([np.full((len(el), 1), el.shape[1]), el]).ravel()
            grid = pv.UnstructuredGrid(cells, np.full(len(el), vtk, np.uint8), X)
            col = [c / 255 for c in colors[key]]
            pl.add_mesh(grid, color=col, show_edges=True, edge_color="#1b1d21", line_width=0.5,
                        opacity=1.0, pickable=False, name=f"dom_mesh_{key}", lighting=True)
            legend.append((names[key], colors[key]))
        if len(view["wall"]):
            poly = pv.PolyData(X, np.hstack([np.full((len(view["wall"]), 1), 3), view["wall"]]).ravel())
            pl.add_mesh(poly, color="#d9dde3", opacity=0.18, show_edges=True, edge_color="#6b7280",
                        line_width=0.3, pickable=False, name="dom_mesh_wall")
        return legend

    def _draw_domain(self) -> list:
        """Zeichnet das Strömungsgebiet der aktuellen Studie (falls vorhanden). Rückgabe: Legendeneinträge."""
        pl = self.viewer.plotter
        for name in list(pl.actors):
            if name.startswith("dom_"):
                pl.remove_actor(name, render=False)
        actor = getattr(self.viewer, "_face_actor", None)
        st = self.study
        ment = self.flow_meshes.get(id(st)) if st.is_flow else None
        if ment is not None and self.chk_flow_mesh.isChecked() and self.viewer.mode == "geometry":
            if actor is not None:
                actor.GetProperty().SetOpacity(0.25)
            return self._draw_flow_mesh(pl, ment)
        ent = self.domains.get(id(st)) if st.is_flow else None
        show = ent is not None and self.chk_domain.isChecked() and self.viewer.mode == "geometry"
        if actor is not None:
            actor.GetProperty().SetOpacity(0.35 if show and st.kind == FLUID else 1.0)
        if not show:
            return []
        import pyvista as pv
        dom, (pts, groups), _ = ent
        names = {"inlet": "Einlass", "outlet": "Auslass", "far": "Kanalwände (reibungsfrei)", "ground": "Boden",
                 "wall": "Fluidraum" if st.kind == FLUID else None, "slip_wall": "Reibungsfreie Wand",
                 "symmetry": "Symmetrie"}
        legend, seen = [], set()
        for g, tri in groups.items():
            base = g.rsplit("_", 1)[0] if g[-1].isdigit() else g
            if st.kind == AERO and base == "wall":
                continue                                        # Bauteil ist schon zu sehen
            col = style.DOMAIN_COLORS.get(base) or style.BC_COLORS.get(base) or (200, 200, 200)
            if st.kind == FLUID and base == "wall":
                col, op = style.DOMAIN_COLORS["fluid"], 0.45
            else:
                op = 0.10 if base in ("far", "ground") else 0.45
            poly = pv.PolyData(pts, np.hstack([np.full((len(tri), 1), 3), tri]).ravel())
            pl.add_mesh(poly, color=[c / 255 for c in col], opacity=op, lighting=base != "far",
                        pickable=False, name=f"dom_{g}", show_edges=False)
            if base in ("far", "ground", "inlet", "outlet") and st.kind == AERO:
                pl.add_mesh(poly.extract_feature_edges(30), color="#9aa3ad", opacity=0.6, line_width=1,
                            pickable=False, name=f"dom_{g}_edges")
            lab = names.get(base)
            if lab and lab not in seen:
                seen.add(lab)
                legend.append((lab, col))
        if st.kind == AERO:                                     # Strömungsrichtung
            x0, y0, z0, x1, y1, z1 = dom.body_bbox
            d = np.zeros(3)
            d[dom.flow_axis] = dom.flow_sign
            c = np.array([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2])
            Lr = dom.ref_length
            start = c - d * (0.5 * Lr + 1.2 * Lr)
            pl.add_mesh(pv.Arrow(start=start, direction=d, scale=Lr, tip_length=0.25, shaft_radius=0.03,
                                 tip_radius=0.08), color=[c / 255 for c in style.DOMAIN_COLORS["inlet"]],
                        name="dom_arrow", pickable=False)
            pl.add_point_labels([start + d * Lr * 0.5], [f"{st.flow.velocity:g} m/s"], font_size=12,
                                text_color=style.VIEW_TEXT, shape_color=style.LEGEND_BG, shape_opacity=0.85,
                                show_points=False, always_visible=True, name="dom_arrow_label",
                                shape="rounded_rect")
        return legend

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
        self.print_box.setVisible(any_printed and self.study.kind in (STATIC, MODAL, THERMAL))
        ps = self.study.printing
        self.ps_wall.setValue(ps.wall)
        self.ps_infill.setValue(ps.infill)
        self.ps_pattern.setCurrentText(ps.pattern)
        self.ps_top.setValue(ps.top_layers)
        self.ps_bottom.setValue(ps.bottom_layers)
        self.ps_layer.setValue(ps.layer_height)
        self._show_gcode_state(ps)
        self._updating = False

    def _show_gcode_state(self, ps):
        has = bool(ps.gcode)
        for wdg in (self.ps_wall, self.ps_infill, self.ps_pattern, self.ps_top, self.ps_bottom, self.ps_layer):
            self.ps_form.setRowVisible(wdg, not has)
        self.lbl_ps_hint.setVisible(not has)
        self.btn_gcode_clear.setVisible(has)
        self.lbl_gcode.setVisible(has)
        if has:      # langer Dateiname darf das Panel nicht verbreitern
            fm = self.btn_gcode.fontMetrics()
            self.btn_gcode.setText(fm.elidedText(os.path.basename(ps.gcode), Qt.ElideMiddle, 170))
            self.btn_gcode.setToolTip(ps.gcode)
        else:
            self.btn_gcode.setText("G-Code laden …")
        if has:
            txt = "Datei nicht gefunden"
            if os.path.exists(ps.gcode):
                from .. import gcode
                try:
                    txt = gcode.load(ps.gcode).describe()
                except Exception as ex:      # noqa: BLE001
                    txt = str(ex)
            self.lbl_gcode.setText(f"{txt}. Wände, Füllung und Lagen kommen aus dem G-Code. Druckrichtung und Lage im "
                                   "Drucker sucht SimCraft beim Rechnen selbst (Zusammenfassung „G-Code-Lage“).")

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

    def _on_print_settings(self, *_):
        if self._updating:
            return
        from ..materials import PrintSettings
        ps = PrintSettings(wall=self.ps_wall.value(), infill=self.ps_infill.value(),
                           pattern=self.ps_pattern.currentText(), top_layers=self.ps_top.value(),
                           bottom_layers=self.ps_bottom.value(), layer_height=self.ps_layer.value(),
                           gcode=self.study.printing.gcode)
        for st in self.studies:      # gilt fuer das Bauteil, also alle Studien
            st.printing = replace(ps)
        self.log(f"Druckeinstellungen: {ps.describe()}")

    def _choose_gcode(self):
        start = os.path.dirname(self.study.printing.gcode or self.cad_path or "")
        p, _ = QFileDialog.getOpenFileName(self, "G-Code öffnen", start, "G-Code (*.gcode *.gco *.g *.3mf);;Alle Dateien (*)")
        if p:
            self._set_gcode(p)

    def _set_gcode(self, path: str):
        if path:
            from .. import gcode
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                tp = gcode.load(path)
            except Exception as ex:      # noqa: BLE001 – Meldung an den Nutzer
                QApplication.restoreOverrideCursor()
                QMessageBox.warning(self, "G-Code", f"G-Code kann nicht verwendet werden:\n{ex}")
                return
            QApplication.restoreOverrideCursor()
            self.log(f"G-Code geladen: {tp.name} – {tp.describe()}")
        for st in self.studies:
            st.printing = replace(st.printing, gcode=path)
        self._refresh_material()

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
        if b.kind == "bolt":
            t += f"  ·  {b.bolt_size} {b.bolt_grade}  ·  {len(b.faces)}/{len(b.faces2)} Fl."
        elif b.kind == "weld":
            vs = "–".join(f"K{v}" for v in b.volumes[:2])
            t += f"  ·  {vs}  a={b.weld_a:g}"
        elif b.kind == "force" and b.apply == "point":
            t += "  ·  Punkt"
        elif b.kind in FACE_TYPES:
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
        if kind == "force":
            b.fz, b.magnitude = -100.0, 100.0
        if kind == "bolt":
            self._bolt_side = 0
        if kind == "inlet":
            b.value, b.flow_spec = 1.0, "velocity"
        if kind == "outlet":
            b.value = 0.0
        if kind == "weld":
            pairs = self.geo.touching_pairs() if self.geo else []
            b.volumes = list(pairs[0]) if pairs else (self.geo.volumes[:2] if self.geo else [])
        self.study.bcs.append(b)
        self._refresh_bc_list(select=len(self.study.bcs) - 1)
        if kind == "bolt":
            self.log(f"{b.name}: Flächen der Kopfseite anklicken, dann „Mutterseite“ wählen und deren Flächen anklicken.")
        elif kind in FACE_TYPES and not b.faces:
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
        if self._current_bc() is not None and self.viewer.mode == "result":
            self._show_geometry(reset_camera=False)     # Randbedingungen werden an der Geometrie bearbeitet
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
        if b.kind in FACE_TYPES and b.kind != "bolt":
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
            s.valueChanged.connect(lambda v: (setattr(b, attr, v), changed(), self._draw_overlays()))
            self.bc_form.addRow(QLabel(label), s)
            return s

        def vec3(label, lst, dec, tip):
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(4)
            spins = []
            for i in range(3):
                s = dspin(-1e9, 1e9, lst[i], dec, "", 1.0)
                s.setToolTip(f"{'XYZ'[i]} {tip}")
                s.setMinimumWidth(10)
                s.valueChanged.connect(lambda v, i=i: (lst.__setitem__(i, v), self._draw_overlays()))
                rl.addWidget(s, 1)
                spins.append(s)
            self.bc_form.addRow(QLabel(label), row)
            return row, spins

        def combo(label, items, current, on_change):
            cb = QComboBox()
            for key, txt in items:
                cb.addItem(txt, key)
            cb.setCurrentIndex(max(0, cb.findData(current)))
            cb.currentIndexChanged.connect(lambda _: (on_change(cb.currentData()), changed(),
                                                      self._draw_overlays()))
            self.bc_form.addRow(QLabel(label), cb)
            return cb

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
            rows = {}

            def vis():
                pt = b.apply == "point"
                for w in rows["point"]:
                    self.bc_form.setRowVisible(w, pt)
                for w in rows["comp"]:
                    self.bc_form.setRowVisible(w, b.dir_mode == "components")
                self.bc_form.setRowVisible(rows["mag"], b.dir_mode != "components")
                self.bc_form.setRowVisible(rows["vec"], b.dir_mode == "vector")
                hint_txt.setText(
                    "Punkt im 3D-Fenster anklicken. Die Kraft wird auf die Oberfläche im Einflussradius "
                    "verteilt – ein einzelner Knoten ergäbe eine unrealistische Spannungsspitze." if pt else
                    "Gesamtkraft, gleichmäßig auf die gewählten Flächen verteilt.")

            def set_apply(v):
                b.apply = v
                vis()
            combo("Angriff", [("face", "An Flächen (verteilt)"), ("point", "An einem Punkt")], b.apply, set_apply)
            prow, self._pt_spins = vec3("Punkt [mm]", b.point, 3, "[mm]")
            rad = num("Einflussradius", "radius", 0, 1e6, 2, "mm", 0.5)
            rad.setSpecialValueText("automatisch")
            rows["point"] = [prow, rad]

            def set_dir(v):
                b.dir_mode = v
                vis()
            combo("Richtung", list(FORCE_DIR_MODES.items()), b.dir_mode, set_dir)
            rows["comp"] = [num(f"F{ax}", "f" + ax, -1e12, 1e12, 3, "N", 10) for ax in "xyz"]
            rows["mag"] = num("Betrag", "magnitude", -1e12, 1e12, 3, "N", 10)
            rows["vec"], _ = vec3("Richtung (x, y, z)", b.dvec, 3, "-Anteil der Richtung")
            hint_txt = hint("")
            self.bc_form.addRow(hint_txt)
            vis()
        elif k == "bolt":
            side = QWidget()
            sl = QHBoxLayout(side)
            sl.setContentsMargins(0, 0, 0, 0)
            sl.setSpacing(6)
            grp = QButtonGroup(side)
            self._bolt_btns = []
            for i, txt in enumerate(("Kopfseite", "Mutterseite")):
                bt = QPushButton()
                bt.setCheckable(True)
                bt.setChecked(getattr(self, "_bolt_side", 0) == i)
                grp.addButton(bt, i)
                sl.addWidget(bt, 1)
                self._bolt_btns.append(bt)
            grp.idClicked.connect(lambda i: (setattr(self, "_bolt_side", i), self._update_face_colors()))
            self._refresh_bolt_buttons(b)
            self.bc_form.addRow(QLabel("Flächen"), side)
            pre_sp = None

            def upd_pre():
                if pre_sp is not None:
                    pre_sp.blockSignals(True)
                    pre_sp.setValue(b.preload or cn.default_preload(b.bolt_size, b.bolt_grade))
                    pre_sp.blockSignals(False)
                    bp = cn.bolt_props(b.bolt_size, b.bolt_grade)
                    info.setText(f"d = {bp['d']:g} mm, P = {bp['P']:g} mm, A_s = {bp['As']:g} mm², "
                                 f"R_m = {bp['Rm']:.0f} MPa, R_p0,2 = {bp['Rp']:.0f} MPa")

            def set_size(v):
                b.bolt_size, b.preload = v, 0.0
                upd_pre()

            def set_grade(v):
                b.bolt_grade, b.preload = v, 0.0
                upd_pre()
            combo("Gewinde", [(s, s) for s in cn.THREADS], b.bolt_size, set_size)
            combo("Festigkeitsklasse", [(g, g) for g in cn.GRADES], b.bolt_grade, set_grade)
            info = hint("")
            self.bc_form.addRow(info)
            pre = QCheckBox("Vorspannung")
            pre.setChecked(b.preload_on)
            pre_sp = dspin(0, 1e7, 0, 0, "N", 100)
            pre_sp.setEnabled(b.preload_on)
            pre.toggled.connect(lambda on: (setattr(b, "preload_on", on), pre_sp.setEnabled(on)))
            pre_sp.valueChanged.connect(lambda v: setattr(b, "preload", v))
            self.bc_form.addRow(pre, pre_sp)
            upd_pre()
            self.bc_form.addRow(hint("Erst die Seite wählen, dann Flächen anklicken: Bohrungswand oder Auflage "
                                     "unter Kopf bzw. Mutter. Vorgabe-Vorspannung = 70 % von R_p0,2 · A_s. "
                                     "Nachweis: σ_v = √(σ² + 3τ²) aus Längs-, Quer-, Biege- und Torsionslast."))
        elif k == "weld":
            vols = list(self.geo.volumes) if self.geo else []
            pairs = self.geo.touching_pairs() if self.geo else []
            if len(b.volumes) < 2 and len(vols) >= 2:
                b.volumes = list(pairs[0]) if pairs else vols[:2]
            items = [(v, f"Körper {v}") for v in vols]

            def set_vol(i, v):
                while len(b.volumes) < 2:
                    b.volumes.append(v)
                b.volumes[i] = v
                touch.setVisible(tuple(sorted(b.volumes[:2])) not in pairs)
            combo("Teil 1", items, b.volumes[0] if b.volumes else None, lambda v: set_vol(0, v))
            combo("Teil 2", items, b.volumes[1] if len(b.volumes) > 1 else None, lambda v: set_vol(1, v))
            touch = hint("⚠ Diese Körper berühren sich nicht – die Naht braucht eine gemeinsame Kontaktfläche.")
            touch.setStyleSheet("color: rgb(255,172,64);")
            self.bc_form.addRow(touch)
            touch.setVisible(len(vols) >= 2 and tuple(sorted(b.volumes[:2])) not in pairs)
            if len(vols) < 2:
                self.bc_form.addRow(hint("Das Modell hat nur einen Körper. Eine Schweißnaht verbindet zwei sich "
                                         "berührende Körper – im CAD als Mehrkörperteil/Baugruppe exportieren."))
            combo("Nahtart", list(cn.WELD_TYPES.items()), b.weld_type, lambda v: setattr(b, "weld_type", v))
            num("a-Maß / Dicke", "weld_a", 0.5, 100, 2, "mm", 0.5)
            ln = num("Nahtlänge", "weld_len", 0, 1e6, 1, "mm", 5)
            ln.setSpecialValueText("Umfang (automatisch)")
            combo("Grundwerkstoff", [(m, m) for m in cn.WELD_METALS], b.weld_metal,
                  lambda v: setattr(b, "weld_metal", v))
            self.bc_form.addRow(hint("Die Teile sind über die Kontaktfläche verbunden. Ausgewertet wird die "
                                     "übertragene Kraft und das Moment, verteilt auf die Nahtfläche a · l "
                                     "(EN 1993-1-8 vereinfacht: σ_w ≤ f_u/(√3·β_w·γM2); Stumpfnaht: "
                                     "√(σ²+3τ²) ≤ f_y). Ergebnis in der Zusammenfassung."))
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
        elif k == "inlet":
            units = {"velocity": "m/s", "volume": "l/min", "mass": "kg/s"}
            sp = num("Wert", "value", 0, 1e9, 4, units[b.flow_spec], 0.1)

            def set_spec(v):
                b.flow_spec = v
                sp.setSuffix(" " + units[v])
                self._update_flow_info()
            combo("Vorgabe", list(INLET_SPECS.items()), b.flow_spec, set_spec)
            sp.valueChanged.connect(lambda _: self._update_flow_info())
            self.bc_form.addRow(hint("Volumen- und Massenstrom werden beim Rechnen eingeregelt (SU2 kennt nur "
                                     "Geschwindigkeiten am Einlass). Im Hohlraum-Modus die ebene Stirnfläche um "
                                     "die Öffnung anklicken (z. B. Ringfläche am Rohrende) – SimCraft setzt den "
                                     "Deckel selbst."))
        elif k == "outlet":
            num("Statischer Druck", "value", -1e9, 1e9, 1, "Pa", 100)
            self.bc_form.addRow(hint("Überdruck gegenüber Umgebung, meist 0 Pa. Fläche wie beim Einlass wählen."))
        elif k == "slip_wall":
            self.bc_form.addRow(hint("Wand ohne Reibung: Fluid gleitet entlang (z. B. Kanalwand, deren Grenzschicht "
                                     "nicht interessiert). Alle übrigen Bauteilflächen sind haftende Wände."))
        elif k == "symmetry":
            self.bc_form.addRow(hint("Ebene Bauteilfläche, die auf einer Symmetrieebene liegt (Halbmodell). "
                                     "Kräfte und Durchfluss gelten dann für die Hälfte."))

    # ============================================================ Auswahl
    def _refresh_bolt_buttons(self, b: BC):
        for bt, txt, fl in zip(getattr(self, "_bolt_btns", []), ("Kopfseite", "Mutterseite"), (b.faces, b.faces2)):
            try:
                bt.setText(f"{txt} ({len(fl)})")
            except RuntimeError:
                pass

    def _on_face_clicked(self, tag, ctrl):
        b = self._current_bc()
        if b is not None and b.kind == "force" and b.apply == "point" and self.viewer.last_pick is not None:
            b.point[:] = [float(x) for x in self.viewer.last_pick]
            b.faces = [tag]
            for s, v in zip(getattr(self, "_pt_spins", []), b.point):
                try:
                    s.blockSignals(True)
                    s.setValue(v)
                    s.blockSignals(False)
                except RuntimeError:
                    pass
            self.log(f"{b.label()}: Punkt ({b.point[0]:.2f}, {b.point[1]:.2f}, {b.point[2]:.2f}) mm auf Fläche {tag}")
            self._update_face_colors()
            return
        if b is not None and b.kind == "bolt":
            side = getattr(self, "_bolt_side", 0)
            mine, other = (b.faces, b.faces2) if side == 0 else (b.faces2, b.faces)
            if tag in mine:
                mine.remove(tag)
            else:
                mine.append(tag)
                mine.sort()
                if tag in other:
                    other.remove(tag)
            self._refresh_bolt_buttons(b)
            it = self.lst_bc.currentItem()
            self._updating = True
            it.setText(self._bc_text(b))
            self._updating = False
            self._update_face_colors()
            return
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

    def _bc_face_colors(self, cur=None, selection=True) -> dict:
        """Flaeche -> Farbe der Randbedingung (markierte kraeftig, uebrige gedaempft)."""
        colors = {}

        def mix(c):
            return tuple(int(0.6 * x + 0.4 * y) for x, y in zip(c, style.FACE_BASE))
        damp = mix if cur is not None or selection else (lambda c: c)
        for b in self.study.bcs:
            if b.enabled and b.kind in FACE_TYPES and b is not cur:
                if b.kind == "force" and b.apply == "point":
                    continue
                c = style.BC_COLORS.get(b.kind, (200, 200, 200))
                for f in b.faces:
                    colors[f] = damp(c)
                for f in b.faces2:
                    colors[f] = damp(style.BC_COLORS["bolt2"])
        if cur is not None and cur.kind in FACE_TYPES and not (cur.kind == "force" and cur.apply == "point"):
            for f in cur.faces:
                colors[f] = style.BC_COLORS.get(cur.kind, style.FACE_SELECTED)
            for f in cur.faces2:
                colors[f] = style.BC_COLORS["bolt2"]
        if selection:
            for f in self.selection:
                colors[f] = style.FACE_SELECTED
        return colors

    def _update_face_colors(self):
        if self.viewer.mode != "geometry":
            return
        self.viewer.set_face_colors(self._bc_face_colors(self._current_bc()))
        self._draw_overlays()

    # ------------------------------------------------- Symbole + Legende
    def _surface(self):
        """Aktuelle Oberflaeche: (Punkte, {Flaeche: Dreiecke (n,3)})."""
        if self.mesh is not None:
            return self.mesh.nodes, {f: t[:, :3] for f, t in self.mesh.face_tris.items()}
        if self.preview is not None:
            return self.preview
        return None, None

    @staticmethod
    def _faces_info(pts, tris, faces):
        t = [tris[f] for f in faces if f in tris]
        if not t:
            return None, None
        t = np.vstack(t)
        p0, p1, p2 = pts[t[:, 0]], pts[t[:, 1]], pts[t[:, 2]]
        cr = np.cross(p1 - p0, p2 - p0)
        a = np.linalg.norm(cr, axis=1)
        c = ((p0 + p1 + p2) / 3 * a[:, None]).sum(0) / max(a.sum(), 1e-30)
        return c, cr.sum(0)

    @staticmethod
    def _perimeter(pts, tris3):
        e = np.vstack([tris3[:, [0, 1]], tris3[:, [1, 2]], tris3[:, [2, 0]]])
        e.sort(axis=1)
        u, cnt = np.unique(e, axis=0, return_counts=True)
        return u[cnt == 1]

    def _overlay_items(self, cur=None):
        """Symbole der Randbedingungen: ([(name, mesh, kwargs)], [(name, punkte, texte)], legende)."""
        import pyvista as pv
        items, labels, legend = [], [], {}
        if not self.geo:
            return items, labels, []
        pts, tris = self._surface()
        if pts is None:
            return items, labels, []
        diag = self.geo.diagonal
        for i, b in enumerate(self.study.bcs):
            if not b.enabled:
                continue
            col = style.BC_COLORS.get(b.kind)
            if col and b.kind in FACE_TYPES and b.kind != "bolt" and (b.faces or b.apply == "point"):
                legend.setdefault(BC_TYPES[b.kind][0], col)
            rgb = [c / 255 for c in col] if col else None
            if b.kind == "force":
                if b.apply == "point":
                    anchor = np.asarray(b.point, dtype=float)
                    _, nrm = self._faces_info(pts, tris, b.faces)
                    items.append((f"ov_pt{i}", pv.Sphere(radius=0.012 * diag, center=anchor), dict(color=rgb)))
                else:
                    anchor, nrm = self._faces_info(pts, tris, b.faces)
                if anchor is None:
                    continue
                if b.dir_mode == "vector":
                    d = np.asarray(b.dvec, dtype=float) * np.sign(b.magnitude or 1)
                elif b.dir_mode == "normal":
                    d = -nrm * np.sign(b.magnitude or 1) if nrm is not None else np.zeros(3)
                else:
                    d = np.array([b.fx, b.fy, b.fz])
                if np.linalg.norm(d) < 1e-12:
                    continue
                d = d / np.linalg.norm(d)
                L = 0.16 * diag * (1.25 if b is cur else 1.0)
                items.append((f"ov_f{i}", pv.Arrow(start=anchor - d * L, direction=d, scale=L, tip_length=0.28,
                                                    tip_radius=0.09, shaft_radius=0.035), dict(color=rgb)))
            elif b.kind == "bolt" and (b.faces or b.faces2):
                legend.setdefault("Schraube Kopfseite", col)
                if b.faces2:
                    legend.setdefault("Schraube Mutterseite", style.BC_COLORS["bolt2"])
                ca, _ = self._faces_info(pts, tris, b.faces)
                cb_, _ = self._faces_info(pts, tris, b.faces2)
                if ca is None or cb_ is None:
                    continue
                bp = cn.bolt_props(b.bolt_size, b.bolt_grade)
                axis = cb_ - ca
                Lb = np.linalg.norm(axis)
                if Lb < 1e-9:
                    continue
                r = max(bp["d"] / 2, 0.004 * diag)
                items.append((f"ov_b{i}", pv.Cylinder(center=(ca + cb_) / 2, direction=axis, radius=r,
                                                       height=Lb + 2 * r), dict(color=rgb, opacity=0.95)))
                labels.append((f"ov_bl{i}", [cb_], [f"{b.bolt_size} {b.bolt_grade}"]))
            elif b.kind == "weld" and len(b.volumes) >= 2:
                fs = [f for f, vs in self.geo.face_vols.items() if b.volumes[0] in vs and b.volumes[1] in vs]
                if not fs:
                    continue
                legend.setdefault("Schweißnaht", col)
                t = np.vstack([tris[f] for f in fs if f in tris])
                e = self._perimeter(pts, t)
                if e.size:
                    lines = np.hstack([np.full((e.shape[0], 1), 2), e]).ravel()
                    items.append((f"ov_w{i}", pv.PolyData(pts, lines=lines).tube(radius=0.004 * diag),
                                  dict(color=rgb)))
        return items, labels, list(legend.items())

    def _draw_overlays(self):
        """Kraftpfeile, Schrauben, Schweissnaehte und Farblegende im Geometrie-Modus."""
        pl = self.viewer.plotter
        for name in list(pl.actors):
            if name.startswith(("ov_", "dom_")):
                pl.remove_actor(name, render=False)
        if self.viewer.mode != "geometry" or not self.geo:
            return
        items, labels, legend = self._overlay_items(self._current_bc())
        for name, m, kw in items:
            pl.add_mesh(m, name=name, **kw)
        for name, p, t in labels:
            pl.add_point_labels(p, t, font_size=11, text_color=style.VIEW_TEXT, shape_color=style.LEGEND_BG,
                                shape_opacity=0.85, show_points=False, always_visible=True, name=name,
                                shape="rounded_rect", margin=4)
        have = {n for n, _ in legend}
        legend += [e for e in self._draw_domain() if e[0] not in have and
                   not (e[0] in ("Einlass", "Auslass") and {"Einlass", "Auslass (Druck)"} & have)]
        if self.selection:
            legend.append(("Auswahl", style.FACE_SELECTED))
        self.viewer.set_legend(legend)
        pl.render()

    def _report_setup(self) -> dict:
        """Szene der Ausgangslage fuer den PDF-Bericht (ohne Auswahl-Hervorhebung)."""
        if self.mesh is not None:
            pts, tris = self.mesh.nodes, {f: tri6_to_tri3(t) for f, t in self.mesh.face_tris.items()}
        else:
            pts, tris = self.preview
        items, _, legend = self._overlay_items()
        return {"points": pts, "tris": tris, "face_colors": self._bc_face_colors(None, selection=False),
                "items": [(m, kw) for _, m, kw in items], "legend": legend}

    def _show_geometry(self, reset_camera=False):
        self.btn_anim.setChecked(False)
        self.timeline.setEnabled(False)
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
                                font_size=12, text_color=style.VIEW_TEXT, shape_color=style.LEGEND_BG, shape_opacity=0.85,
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
        if self.study.is_flow:
            msg = self._check_study()
            if msg:
                QMessageBox.warning(self, "Studie unvollständig", msg)
                return
            self.build_flow_mesh(then)
            return
        size = self._mesh_size()
        curv = self.sp_curv.value()

        def job(size, curv, log):
            t = time.perf_counter()
            m = gmsh_worker.mesh(self.geo, size, curvature=curv, log=log)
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
            if b.kind == "force" and b.apply == "point":
                if not b.faces:
                    return f"„{b.label()}“: Bitte den Kraftangriffspunkt im 3D-Fenster anklicken."
            elif b.kind in FACE_TYPES and not b.faces:
                return f"„{b.label()}“ hat keine Flächen. Bitte im 3D-Fenster Flächen anklicken."
            if b.kind == "bolt" and not b.faces2:
                return f"„{b.label()}“: Mutterseite fehlt. „Mutterseite“ wählen und deren Flächen anklicken."
            if b.kind == "weld":
                if len(b.volumes) < 2 or b.volumes[0] == b.volumes[1]:
                    return f"„{b.label()}“: zwei verschiedene Körper wählen."
                if self.geo and tuple(sorted(b.volumes[:2])) not in self.geo.touching_pairs():
                    return (f"„{b.label()}“: Körper {b.volumes[0]} und {b.volumes[1]} berühren sich nicht. "
                            "Eine Schweißnaht braucht eine gemeinsame Kontaktfläche.")
        if st.kind == STATIC:
            if not any(b.kind in ("fixed", "displacement") for b in act):
                return "Keine Lagerung definiert. Bitte „Feste Einspannung“ oder „Lager“ hinzufügen."
            if not any(b.kind in ("force", "pressure", "gravity", "thermal_strain") or
                       (b.kind == "bolt" and b.preload_on) or
                       (b.kind == "displacement" and any(v for v in (b.ux, b.uy, b.uz))) for b in act):
                return "Keine Last definiert."
        if st.kind == THERMAL and not any(b.kind in ("temperature", "convection") for b in act):
            return "Thermik braucht mindestens eine Temperatur- oder Konvektions-Randbedingung."
        if st.kind == FLUID:
            if not any(b.kind == "inlet" for b in act):
                return "Kein Einlass festgelegt. Unter „Lasten & Lager › Strömung“ einen Einlass hinzufügen."
            free = st.flow.free_outlet and st.flow.domain == "cavity"
            if not free and not any(b.kind == "outlet" for b in act):
                return ("Kein Auslass festgelegt. Unter „Lasten & Lager › Strömung“ einen Auslass hinzufügen – oder "
                        "bei Düsen/Sprinklern in der Karte Strömung „Austritt ins Freie“ einschalten.")
        if st.kind == AERO and st.flow.velocity <= 0:
            return "Die Anströmgeschwindigkeit muss größer als 0 sein."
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
        if self.study.is_flow:
            st = self.study
            ent = self.flow_meshes.get(id(st))
            if ent is not None and ent[2] == self._mesh_signature(st):
                self.run_flow()
            else:
                self.build_flow_mesh(then=self.run_flow)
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
            if getattr(st, "printing", None) and st.printing.gcode:   # Druckrichtung kam aus dem G-Code
                for s2 in self.studies:
                    s2.build_axis = st.build_axis
                self._refresh_material()
            self.log(f"Fertig in {time.perf_counter() - self._t0:.1f} s")
            self._set_status(f"Gerechnet in {time.perf_counter() - self._t0:.1f} s")
            if self.study is st:
                self._fill_result_ui(r, fresh=True)
        self._start(job, (self.fe, st, thermal), done, "Rechne …")

    # ================================================== Strömung rechnen
    def _check_flow_solver(self, st) -> bool:
        """OpenFOAM gewählt, aber nicht installiert -> anbieten. Austritt ins Freie ohne OpenFOAM -> einmal
        empfehlen. False: nicht rechnen."""
        from ..cfd import openfoam
        from . import addons_ui
        fs = st.flow
        if openfoam.available() or st.kind != FLUID:
            return True
        if fs.solver == "openfoam":
            return addons_ui.install(self, "openfoam")
        if fs.solver == "auto" and fs.free_outlet and not settings.get("hint_openfoam_free", False):
            settings.set("hint_openfoam_free", True)
            if QMessageBox.question(
                    self, "OpenFOAM empfohlen",
                    "Bei Austritt ins Freie (Düse, Sprinkler) konvergiert SU2 oft nicht. Der zweite Löser OpenFOAM "
                    "rechnet solche Fälle stabil und ist als Zusatzpaket erhältlich (etwa 50 MB Download).<br>"
                    "Jetzt installieren? Mit „Nein“ rechnet SimCraft mit SU2.") == QMessageBox.Yes:
                addons_ui.install(self, "openfoam")
        return True

    def run_flow(self):
        """Phase 4: SU2 im Hintergrund auf dem aktuellen Strömungsnetz; Fortschritt im Reiter „Verlauf“."""
        if self._busy():
            return
        st = self.study
        ent, dent = self.flow_meshes.get(id(st)), self.domains.get(id(st))
        if ent is None or dent is None:
            return
        from ..cfd import run as cfd_run
        if not self._check_flow_solver(st):
            return
        fmesh, dom, sig = ent[0], dent[0], ent[2]
        self._stop_flow = False
        self.conv_plot.clear()
        self._conv_last, self._conv_off = -1, 0
        self.right_tabs.setTabVisible(self._conv_tab, True)
        self.right_tabs.setCurrentIndex(self._conv_tab)
        def job(log):
            w = self.worker
            r = cfd_run.solve(st, dom, fmesh, log=log, stop=lambda: self._stop_flow,
                              progress=lambda it, res, cd: w.progress.emit((it, res, cd)))
            ff = None
            try:                                       # Felder für die 3D-Anzeige (Phase 5)
                from ..cfd import fields as cfd_fields
                ff = cfd_fields.load(r.case_dir, os.path.dirname(fmesh.su2), st.kind, st.flow.fluid.rho,
                                     st.flow.fluid.mu, r.q_ref, dom)
                ff.grid()
            except Exception as ex:  # noqa: BLE001 – ohne Feld bleiben Kennwerte und Bewertung
                log(f"Ergebnisfelder nicht verfügbar: {ex}")
            return r, ff

        def done(out):
            r, ff = out
            self.flow_results[id(st)] = (r, sig)
            if ff is not None:
                self.flow_fields[id(st)] = ff
            else:
                self.flow_fields.pop(id(st), None)
            self.log(f"Strömung fertig: {r.iterations} Iterationen, {r.seconds:.0f} s"
                     + (" (abgebrochen)" if r.stopped else ""))
            self._set_status(f"Strömung gerechnet in {time.perf_counter() - self._t0:.0f} s")
            if self.study is st:
                self._show_flow_result(r)
                self._update_advice()
        self._start(job, (), done, "Rechne Strömung …")
        self.btn_stop.setEnabled(True)

    def stop_flow(self):
        if self.worker and self.worker.isRunning():
            self._stop_flow = True
            self._set_status("Breche ab …", busy=True)
            self.log("Abbruch angefordert – SU2 wird beendet, der Zwischenstand ausgewertet.")

    def _on_flow_progress(self, d):
        it, res, cd = d
        if it <= self._conv_last:                    # neue Regelrunde (Restart): Zählung fortsetzen
            self._conv_off += self._conv_last + 1
        self._conv_last = it
        self.conv_plot.add(it + self._conv_off, res, cd)
        self._set_status(f"Rechne Strömung … Iteration {it + self._conv_off}", busy=True)

    def _show_flow_result(self, r):
        from ..cfd import run as cfd_run
        rows = r.summary_rows()
        self.tbl_summary.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            a, b = QTableWidgetItem(k), QTableWidgetItem(v)
            a.setForeground(style.fg(200))
            self.tbl_summary.setItem(i, 0, a)
            self.tbl_summary.setItem(i, 1, b)
        self.tbl_summary.resizeRowsToContents()
        h = r.history
        if not self.conv_plot.it and h.get("iter"):
            self.conv_plot.set_history(range(len(h["iter"])), h["rms_p"], h.get("cd"))
        self.assessment = None
        self._show_assessment(cfd_run.assess(r))
        self.right_tabs.setCurrentIndex(0)
        self._fill_flow_result_ui(r)

    # ------------------------------------------------- Strömungsergebnis im 3D-Fenster (Phase 5)
    def _result_groups(self, flow: bool):
        for w in (self.grp_fem_dar, self._sep_fem_dar, self.grp_fem_anim, self._sep_fem_anim):
            w.setVisible(not flow)
        self.grp_flow.setVisible(flow)
        self._sep_flow.setVisible(flow)
        self.btn_pdf.setEnabled(not flow)                  # Strömungs-PDF folgt in Phase 8
        self.btn_csv.setEnabled(not flow)

    def _fill_flow_result_ui(self, r):
        ff = self.flow_fields.get(id(self.study))
        self._result_groups(True)
        self.timeline.setEnabled(False)
        if ff is None:
            self.resultbar.setEnabled(False)
            return
        from ..cfd import fields as cfd_fields
        self.resultbar.setEnabled(True)
        self._updating = True
        prev = self.cmb_field.currentData()
        self.cmb_field.blockSignals(True)
        self.cmb_field.clear()
        for inf in ff.infos:
            self.cmb_field.addItem(inf.title, inf.name)
        default = "Druckbeiwert c_p" if ff.info("Druckbeiwert c_p") else "Geschwindigkeit |v|"
        first = getattr(ff, "_ui_init", False) is False
        i = self.cmb_field.findData(prev) if (prev and not first) else -1
        self.cmb_field.setCurrentIndex(i if i >= 0 else max(0, self.cmb_field.findData(default)))
        self.cmb_field.blockSignals(False)
        self.cmb_mode.hide()
        if getattr(ff, "_ui_init", False) is False:     # erste Anzeige: Vorgabeschnitt, Stromlinien an
            ax, pos = cfd_fields.cut_default(ff)
            self.cmb_cut.blockSignals(True)
            self.cmb_cut.setCurrentIndex(ax + 1)
            self.cmb_cut.blockSignals(False)
            lo, hi = cfd_fields.cut_range(ff, ax)
            self.sld_cut.blockSignals(True)
            self.sld_cut.setValue(int(round(200 * (pos - lo) / (hi - lo))) if hi > lo else 100)
            self.sld_cut.blockSignals(False)
            self.chk_stream.blockSignals(True)
            self.chk_stream.setChecked(True)
            self.chk_stream.blockSignals(False)
            ff._ui_init = True
        self._update_cut_label()
        self._updating = False
        self._show_flow_field(reset_camera=True)

    def _flow_probe_text(self, ff, name, actor, pos):
        """Wert unter dem Mauszeiger: auf der Schnittebene interpoliert, an der Wand am nächsten Wandknoten."""
        inf = ff.info(name)
        if inf is None:
            return None
        if actor == "flow_cut":
            sl = self.viewer.plotter.actors["flow_cut"].GetMapper().GetInput()
            pts = np.asarray(sl.GetPoints().GetData()) if sl is not None and sl.GetPoints() else None
            arr = sl.GetPointData().GetArray("value") if pts is not None else None
            if arr is None or not len(pts):
                return None
            k = int(np.argmin(np.linalg.norm(pts - pos, axis=1)))
            v, where = float(arr.GetValue(k)), "Schnitt"
        else:
            if ff.wall is None or not len(ff.wall):
                return None
            tree = ff.__dict__.get("_wall_tree")
            if tree is None:
                from scipy.spatial import cKDTree
                ids = np.unique(ff.wall)
                tree = ff._wall_tree = (cKDTree(ff.X[ids]), ids)
            _, k = tree[0].query(pos)
            v, where = float(ff.values[name][tree[1][k]]), "Wand"
        unit = f" {inf.unit}" if inf.unit else ""
        return (f"{inf.name}: {v:.4g}{unit}   ({where}, {pos[0]:.2f}, {pos[1]:.2f}, {pos[2]:.2f}) mm")

    def _cut_position(self, ff):
        from ..cfd import fields as cfd_fields
        ax = self.cmb_cut.currentIndex() - 1
        if ax < 0:
            return None, None
        lo, hi = cfd_fields.cut_range(ff, ax)
        return ax, lo + (hi - lo) * self.sld_cut.value() / 200.0

    def _update_cut_label(self):
        ff = self.flow_fields.get(id(self.study)) if self.study.is_flow else None
        ax, pos = self._cut_position(ff) if ff else (None, None)
        self.sld_cut.setEnabled(ax is not None)
        self.lbl_cut.setText(f"{'XYZ'[ax]} = {pos:.4g} mm" if ax is not None else "")

    def _on_cut_axis(self):
        self.sld_cut.blockSignals(True)
        self.sld_cut.setValue(100)
        self.sld_cut.blockSignals(False)
        self._update_cut_label()
        self._show_result()

    def _show_flow_field(self, reset_camera=False):
        """Strömungsergebnis zeichnen: Bauteilwand (Wandfelder farbig, sonst grau; Fluid durchsichtig),
        Schnittebene und Stromlinien mit dem gewählten Feld."""
        import pyvista as pv
        ff = self.flow_fields.get(id(self.study))
        name = self.cmb_field.currentData()
        if ff is None or not name or name not in ff.values:
            return
        inf = ff.info(name)
        pl = self.viewer.plotter
        cam = pl.camera_position
        self.viewer.stop_animation()
        pl.clear_actors()
        try:
            pl.scalar_bars.clear()
        except Exception:
            pass
        self.viewer.set_legend(None)
        self.viewer.mode = "result"
        self.viewer._result = None                     # FEM-Antasten aus
        self.viewer.flow_probe = lambda act, pos, ff=ff, name=name: self._flow_probe_text(ff, name, act, pos)
        aero = ff.kind == AERO
        edges = self.chk_fedges.isChecked()
        parts = []                                     # (Objekt, farbig?)
        wall = pv.PolyData(ff.X, np.hstack([np.full((len(ff.wall), 1), 3), ff.wall]).ravel()) \
            if ff.wall is not None and len(ff.wall) else None
        wall_col = inf.where in ("wall", "both") and (aero or inf.where == "wall")
        if wall is not None:
            wall.point_data["value"] = ff.values[name]
        ax, pos = self._cut_position(ff)
        sl = None
        if ax is not None and inf.where != "wall":
            from ..cfd import fields as cfd_fields
            key = (ax, round(pos, 6))
            cache = ff.__dict__.setdefault("_slices", {})
            sl = cache.get(key)
            if sl is None:
                sl = cfd_fields.slice_plane(ff, ax, pos)
                if len(cache) > 30:
                    cache.clear()
                cache[key] = sl
            if sl.n_points:
                sl.point_data["value"] = sl.point_data[name]
            else:
                sl = None
        st_lines = None
        if self.chk_stream.isChecked():
            st_lines = ff.__dict__.get("_stream")
            if st_lines is None and not ff.__dict__.get("_stream_failed"):
                from ..cfd import fields as cfd_fields
                try:
                    st_lines = cfd_fields.streamlines(ff)
                except Exception as ex:  # noqa: BLE001
                    self.log(f"Stromlinien nicht möglich: {ex}")
                ff._stream = st_lines
                ff._stream_failed = st_lines is None
            if st_lines is not None and inf.where != "wall":
                st_lines.point_data["value"] = st_lines.point_data[name]
        # Farbbereich über alles, was farbig gezeigt wird
        vals = []
        if wall is not None and wall_col:
            vals.append(ff.values[name][np.unique(ff.wall)])
        if sl is not None:
            vals.append(sl.point_data["value"])
        if st_lines is not None and inf.where != "wall":
            vals.append(st_lines.point_data["value"])
        v = np.concatenate(vals) if vals else ff.values[name]
        v = v[np.isfinite(v)]
        lo, hi = (float(np.percentile(v, 0.5)), float(np.percentile(v, 99.5))) if len(v) else (0.0, 1.0)
        if inf.diverging and lo < 0 < hi and name != "Druck":
            m = max(-lo, hi)
            lo, hi = -m, m
        if hi - lo < 1e-30:
            hi = lo + 1e-30
        bar = dict(title=" ", color=style.VIEW_TEXT, fmt="%.4g", vertical=True, position_x=0.89, position_y=0.08,
                   width=0.05, height=0.74, title_font_size=1, label_font_size=12, n_labels=7, shadow=False)
        banded = self.chk_banded.isChecked()
        common = dict(scalars="value", cmap=style.COLORMAP, clim=(lo, hi), n_colors=12 if banded else 256,
                      nan_color="#5b6470")
        shown_bar = False

        def colored(obj, nm, **kw):
            nonlocal shown_bar
            pl.add_mesh(obj, name=nm, show_scalar_bar=not shown_bar, scalar_bar_args=bar, **common, **kw)
            shown_bar = True
        if wall is not None:
            if wall_col:
                colored(wall, "flow_wall", smooth_shading=True, show_edges=edges, edge_color=style.MESH_EDGE,
                        specular=0.2)
            else:
                pl.add_mesh(wall, color="#c9ced6", opacity=1.0 if aero else 0.18, smooth_shading=True,
                            show_edges=edges and aero, edge_color=style.MESH_EDGE, name="flow_wall", specular=0.2,
                            pickable=False)
        if sl is not None:
            colored(sl, "flow_cut", show_edges=edges, edge_color=style.MESH_EDGE, line_width=0.3, lighting=False)
        if st_lines is not None:
            if inf.where != "wall":
                colored(st_lines, "flow_stream", line_width=2, render_lines_as_tubes=False, lighting=False)
            else:
                pl.add_mesh(st_lines, color=style.STREAM, line_width=1.5, opacity=0.7, name="flow_stream",
                            lighting=False, pickable=False)
        if not shown_bar:                              # z. B. Wandfeld bei Fluid ohne Wand
            colored(wall if wall is not None else sl, "flow_wall")
        # Zeitleiste: Teilchen wandern entlang der Stromlinien (Zeit aus der Integration, mm / (m/s) = ms)
        f0 = self.viewer.frame if self.viewer._particles is not None else 0.0
        self.viewer.set_particles(st_lines)
        self.timeline.setEnabled(self.viewer.can_animate())
        if self.viewer._particles is not None:
            self.viewer.set_frame(f0)
            self._on_anim_frame(f0)
        title = inf.plot_title
        if ax is not None and inf.where != "wall":
            title += f"\nSchnitt {'XYZ'[ax]} = {pos:.4g} mm"
        pl.add_text(tr(title), position="upper_right", font_size=11, color=style.VIEW_TEXT, name="title")
        if reset_camera:                               # Blick senkrecht auf den Schnitt (sonst verdeckt er das Bauteil)
            self.viewer.view({0: "right", 1: "front", 2: "top"}.get(ax, "iso") if ax is not None else "iso")
            self._fit()
        else:
            pl.camera_position = cam
        pl.render()
        if self.btn_anim.isChecked() and self.viewer.can_animate():
            self.viewer.start_animation()

    # ========================================================= Ergebnisse
    def _fill_result_ui(self, r: Result, fresh=False):
        self._result_groups(False)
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
        sf_of = {c["name"]: c["sf"] for c in r.connectors}
        det_of = {c["name"]: c.get("details", []) for c in r.connectors}
        expanded = []
        for k, v in rows:
            expanded.append((k, v))
            for dk, dv in det_of.get(k, []):
                expanded.append(("      " + dk, dv))
        rows = expanded
        self.tbl_summary.setRowCount(len(rows))
        for i, (k, v) in enumerate(rows):
            a, b = QTableWidgetItem(k), QTableWidgetItem(v)
            a.setForeground(style.fg(150 if k.startswith("      ") else 200))
            if k in sf_of:
                sf = sf_of[k]
                b.setForeground(QColor(255, 110, 90) if sf < 1 else QColor(255, 190, 80) if sf < 1.5
                                else QColor(150, 230, 110))
                f = b.font()
                f.setBold(True)
                b.setFont(f)
                a.setFont(f)
            self.tbl_summary.setItem(i, 0, a)
            self.tbl_summary.setItem(i, 1, b)
        self.tbl_summary.resizeRowsToContents()
        self.viewer.prepare_result(r.mesh.nodes, r.mesh.face_tris)
        self._show_result(reset_camera=False)
        # Bewertung in Klartext
        try:
            self.assessment = interpret.assess(r, self.study, self.geo.diagonal if self.geo else 1.0,
                                               self._bc_nodes(r))
        except Exception as ex:  # noqa: BLE001  - Bewertung darf die Anzeige nie blockieren
            self.assessment = None
            self.log(f"Bewertung nicht möglich: {ex}")
        self._show_assessment(self.assessment)
        if fresh:
            self.right_tabs.setCurrentIndex(0)
            self._set_ribbon(2)
            if self.assessment:
                self.log(f"Bewertung: {self.assessment.headline} – {self.assessment.conclusion}")

    def _current_result(self) -> Result | None:
        return self.results.get(id(self.study))

    def _show_result(self, reset_camera=False):
        if self._updating:
            return
        if self.study.is_flow:
            self._show_flow_field(reset_camera)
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
        nl = r.kind == STATIC and getattr(r, "nonlinear", False)
        scale = 0.0
        if disp is not None and self.cmb_scale.isEnabled():
            mx = float(np.abs(disp).max()) or 1.0
            diag = self.geo.diagonal if self.geo else 1.0
            scale = {0: 0.06 * diag / mx, 1: 0.0, 2: 1.0, 3: 10.0, 4: 100.0, 5: 1000.0}[self.cmb_scale.currentIndex()]
            if self.cmb_scale.currentIndex() == 0 and r.kind == STATIC:
                self.cmb_scale.setToolTip(f"Faktor {scale:.3g}")
        note = None
        self._load_cap = 1.0
        sfk = "Sicherheitsfaktor gesamt" if "Sicherheitsfaktor gesamt" in r.fields else "Sicherheitsfaktor"
        sf_min = np.inf
        if r.kind == STATIC and sfk in r.fields:     # wie die Bewertung: ohne einzelne Ausreißer-Knoten
            sf_all = r.fields[sfk]
            keep = np.ones(len(sf_all), dtype=bool)
            keep[interpret.peak_outliers(r.mesh, sf_all)] = False
            sf_min = float(sf_all[keep].min())
        steps = None
        if nl and r.steps and scale:
            lam_end = 1.0
            if scale == 1.0 and r.fail:          # große Verformung: berechneter Zustand beim Versagen
                lam_end = r.fail["lam"]
                vals = r.fail["fields"].get(name, vals)
                disp = r.fail["fields"]["Verschiebung"]
                self._load_cap = lam_end
                note = f"Überlast: gezeigt im Moment des Versagens\n({100 * lam_end:.0f} % der Last, große Verformung)."
            lams = [l for l, _ in r.steps if l < lam_end - 1e-9] + [lam_end]
            Us = [U for l, U in r.steps if l < lam_end - 1e-9] + [disp]
            steps = (np.array(lams) / lam_end, Us)
        elif r.kind == STATIC and scale == 1.0 and sf_min < 1.0:
            # 1:1 zeigt die wirkliche Form: bei Überlast nur bis zur Last, bei der das Teil rechnerisch versagt
            self._load_cap = max(sf_min, 1e-6)
            disp = disp * self._load_cap
            mx *= self._load_cap
            note = f"Überlast: gezeigt im Moment des Versagens\n({100 * self._load_cap:.0f} % der Last)."
        if r.kind == STATIC and not (nl and scale == 1.0) and scale and self.cmb_scale.currentIndex() != 0 \
                and scale * mx > 0.1 * diag:
            # lineare Rechnung verschiebt geradlinig statt auf einem Bogen: große Verschiebungen "dehnen" das Teil
            rel = 100 * mx / diag
            if scale == 1.0:
                txt = (f"Lineare Rechnung: Verformung {rel:.0f} % der Bauteilgröße.\n"
                       "Dafür ist die 1:1-Form verzerrt\n(das Teil scheint sich zu dehnen).")
            else:
                txt = f"{scale:g}-fach überhöht: Form verzerrt, nur zur Anschauung."
            note = f"{note}\n{txt}" if note else txt
        u = unit_for(name, r.kind)
        title = f"{name} [{u}]" if u else name
        if r.kind == MODAL:
            title += f"\nMode {self.cmb_mode.currentIndex() + 1}: {r.frequencies[self.cmb_mode.currentIndex()]:.4g} Hz"
        clim, cmap = None, None
        # linear-elastisch: alle Felder wachsen proportional zur Last, der Sicherheitsfaktor mit 1/Last
        scaling = "linear" if r.kind == STATIC and name != "Temperaturdifferenz" and not nl else "none"
        if self._load_cap < 1.0 and not nl:
            vals = vals / self._load_cap if "Sicherheitsfaktor" in name else \
                vals * self._load_cap if scaling == "linear" else vals
        if "Sicherheitsfaktor" in name:       # rot = kritisch, Skala bis 10 begrenzt
            clim = (0.0, float(min(max(vals.max(), 1.0), 10.0)))
            cmap = style.COLORMAP.reversed()
            scaling = "inverse" if r.kind == STATIC else "none"
        self.viewer.show_result(vals, title, disp=disp, scale=scale,
                                show_undeformed=self.chk_undeformed.isChecked(),
                                banded=self.chk_banded.isChecked(), show_edges=self.chk_redges.isChecked(),
                                reset_camera=reset_camera, clim=clim, cmap=cmap,
                                scaling=scaling, anim="osc" if r.kind == MODAL else "load", note=note,
                                steps=steps)
        self._draw_result_connectors(r)
        self.timeline.setEnabled(self.viewer.can_animate())
        self._on_anim_frame(1.0)
        if self.btn_anim.isChecked():
            self.viewer.start_animation()

    def _draw_result_connectors(self, r: Result):
        """Schrauben und Naehte im Ergebnis: Farbe nach Sicherheitsfaktor, Beschriftung."""
        if not r.connectors:
            return
        import pyvista as pv
        pl = self.viewer.plotter
        diag = self.geo.diagonal if self.geo else 100.0
        pts, labels = [], []
        for i, c in enumerate(r.connectors):
            col = "#FF6E5A" if c["sf"] < 1 else "#FFBE50" if c["sf"] < 1.5 else "#96E66E"
            if c["type"] == "bolt":
                axis = c["b"] - c["a"]
                Lb = np.linalg.norm(axis)
                if Lb > 1e-9:
                    rr = max(c["d"] / 2, 0.004 * diag)
                    pl.add_mesh(pv.Cylinder(center=(c["a"] + c["b"]) / 2, direction=axis, radius=rr,
                                            height=Lb + 2 * rr), color=col, name=f"rc_{i}")
                pts.append(c["b"])
            else:
                seg = c["lines"]                            # (n,3,3) Polylinien
                n = seg.shape[0]
                P = seg.reshape(-1, 3)
                lines = np.hstack([np.full((n, 1), 3), np.arange(3 * n).reshape(n, 3)]).ravel()
                pl.add_mesh(pv.PolyData(P, lines=lines), color=col, line_width=6,
                            render_lines_as_tubes=True, name=f"rc_{i}")
                pts.append(P[np.argmax(P[:, 2])])
            labels.append(f"{c['name'].split(' (')[0]}: SF {c['sf']:.3g}")
        pl.add_point_labels(np.array(pts), labels, font_size=12, text_color=style.VIEW_TEXT,
                            shape_color=style.LEGEND_BG, shape_opacity=0.9, show_points=False,
                            always_visible=True, name="rc_labels", shape="rounded_rect", margin=5)
        pl.render()

    # ============================================================ Export
    def export_pdf(self, path=None, open_after=True):
        r = self._current_result()
        if r is None:
            QMessageBox.information(self, "PDF-Bericht", "Bitte zuerst die Studie rechnen.")
            return None
        if self._busy():
            return None
        if not path:
            base = os.path.splitext(self.project_path or self.cad_path)[0]
            path, _ = QFileDialog.getSaveFileName(self, "PDF-Bericht speichern", f"{base} - {self.study.name}.pdf",
                                                  "PDF (*.pdf)")
            if not path:
                return None
        from ..report import build_pdf
        self.btn_anim.setChecked(False)
        self._set_status("Erstelle Bericht …", busy=True)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            a = self.assessment or interpret.assess(r, self.study, self.geo.diagonal, self._bc_nodes(r))

            def log(s):
                self.log(s)
                QApplication.processEvents()
            build_pdf(path, study=self.study, result=r, assessment=a, geo=self.geo, setup=self._report_setup(),
                      cad_name=os.path.basename(self.cad_path), project_name=os.path.basename(self.project_path),
                      log=log, parallel=self.viewer.parallel)
            self._set_status("Bericht gespeichert")
        except Exception as ex:  # noqa: BLE001
            self._error("PDF-Bericht", f"{type(ex).__name__}: {ex}\n\n{traceback.format_exc()[-1200:]}")
            return None
        finally:
            QApplication.restoreOverrideCursor()
            self.progress.hide()
        if open_after:
            try:
                os.startfile(path)
            except OSError:
                pass
        return path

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
        from vtkmodules.vtkCommonDataModel import VTK_QUADRATIC_TETRA   # nicht „import vtk“: lädt alle VTK-Module
        m = r.mesh
        cells = np.hstack([np.full((m.n_elements, 1), 10), m.tets[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]]).ravel()
        grid = pv.UnstructuredGrid(cells, np.full(m.n_elements, VTK_QUADRATIC_TETRA, dtype=np.uint8), m.nodes)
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
                self._update_restart = False
                return
            self.worker.terminate()
        if getattr(self, "_update_src", None):           # geladenes Update beim Beenden einspielen
            from .. import updater
            try:
                updater.launch_install(self._update_src, restart=getattr(self, "_update_restart", False))
            except Exception as ex:  # noqa: BLE001
                self.log(f"Update konnte nicht gestartet werden: {ex}")
        self.viewer.close()
        super().closeEvent(e)

    # ------------------------------------------------------------ Updates
    def _check_update(self, manual=False):
        """Neuestes Release prüfen; in der EXE im Hintergrund laden und entpacken, dann Knopf „neu starten“."""
        from .. import updater
        if getattr(self, "_upd_worker", None) and self._upd_worker.isRunning():
            return
        if getattr(self, "_update_src", None):
            if manual:
                self._restart_for_update()
            return
        ok, why = updater.can_install()
        if manual and not ok and not updater.frozen():
            why = ""                                    # Quellcode: nur prüfen
        holder = {}

        def job(log):
            try:
                updater.cleanup()
            except OSError:
                pass
            rd = updater.ready() if ok else None
            if rd:
                return {"ready": rd["src"], "version": rd["version"]}
            info = updater.check()
            if info is None or not ok:
                return {"info": info}
            w = holder["w"]
            zp = updater.download(info, lambda g, n: w.progress.emit((info["version"], g, n)))
            return {"ready": updater.stage(zp, info), "version": info["version"]}

        w = Worker(job)
        holder["w"] = w
        self._upd_worker = w

        def prog(t):
            ver, g, n = t
            self.btn_update.setText(f"Update {ver}: {100 * g / max(n, 1):.0f} %")
            self.btn_update.setEnabled(False)
            self.btn_update.show()

        def done(r):
            if r.get("ready"):
                self._update_src = r["ready"]
                self.btn_update.setText(f"Update {r['version']} – neu starten")
                self.btn_update.setToolTip("Jetzt neu starten und installieren. Sonst wird das Update beim Beenden "
                                           "eingespielt.")
                self.btn_update.setEnabled(True)
                self.btn_update.show()
                self.log(f"Update auf SimCraft {r['version']} bereit (wird beim Beenden installiert)")
                if manual:
                    self._restart_for_update()
                return
            self.btn_update.hide()
            info = r.get("info")
            if not manual:
                return
            if info is None:
                QMessageBox.information(self, "Updates", f"SimCraft {__version__} ist die neueste Version.")
            else:
                QMessageBox.information(self, "Updates", f"SimCraft {info['version']} ist verfügbar.<br>"
                                        + (why or "Automatisch installieren geht nur in der EXE.")
                                        + f"<br><a href='{info['html_url']}'>{info['html_url']}</a>")

        def failed(msg):
            self.btn_update.hide()
            self.log(f"Update-Prüfung fehlgeschlagen: {msg.splitlines()[-1] if msg else ''}")
            if manual:
                QMessageBox.warning(self, "Updates", f"Keine Verbindung zu GitHub oder Update fehlgeschlagen:<br>"
                                    f"{(msg.splitlines() or [''])[-1]}")

        w.progress.connect(prog)
        w.done.connect(done)
        w.failed.connect(failed)
        w.start()

    def _restart_for_update(self):
        if not getattr(self, "_update_src", None):
            return
        if QMessageBox.question(self, "Update installieren",
                                "SimCraft jetzt beenden, das Update installieren und neu starten?<br>"
                                "Nicht gespeicherte Änderungen am Projekt gehen verloren.") != QMessageBox.Yes:
            return
        self._update_restart = True
        self.close()
