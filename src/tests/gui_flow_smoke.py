"""Oberflächentest Strömung (Phase 1/2): Studien Aero/Fluid anlegen, Randbedingungen setzen, Gebiet erzeugen,
Projekt speichern/laden. Optional Bildschirmfotos.
Aufruf:  ..\\_tools\\python\\python.exe tests\\gui_flow_smoke.py [Bildordner]"""
from __future__ import annotations

import os
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402

app = QApplication(sys.argv)
from simcraft.gui import style  # noqa: E402
app.setStyle("Fusion")
app.setPalette(style.palette())
app.setStyleSheet(style.stylesheet())
from simcraft.gui.main_window import MainWindow  # noqa: E402
from simcraft.model import AERO, FLUID  # noqa: E402
import gmsh  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = sys.argv[1] if len(sys.argv) > 1 else None
errors = []
QMessageBox.warning = lambda *a, **k: errors.append(a[2] if len(a) > 2 else a)
QMessageBox.critical = lambda *a, **k: errors.append(a[2] if len(a) > 2 else a)
QMessageBox.information = lambda *a, **k: None

w = MainWindow()
w.resize(1500, 920)
w.show()


def pump(n=20):
    for _ in range(n):
        app.processEvents()


def wait():
    loop = QEventLoop()
    t = QTimer()
    t.timeout.connect(lambda: (not (w.worker and w.worker.isRunning())) and loop.quit())
    t.start(100)
    loop.exec()
    pump()


def shot(name):
    if OUT:
        os.makedirs(OUT, exist_ok=True)
        pump()
        w.viewer.plotter.render()
        pump(5)
        w.grab().save(os.path.join(OUT, name))


w._warm.wait()

# ---------------------------------------------------------------- Durchströmung Rohrbogen
w.load_cad(os.path.join(ROOT, "samples", "rohrbogen.step"))
wait()
w.new_study(FLUID)
assert w.study.kind == FLUID and w.card_flow.isVisibleTo(w) and not w.card_mat.isVisibleTo(w)
assert not w._bc_btns["inlet"].isHidden() and w._bc_btns["force"].isHidden()
ends = [f for f in w.geo.faces if abs(gmsh.model.occ.getCenterOfMass(2, f)[0]) < 1e-6 or
        abs(gmsh.model.occ.getCenterOfMass(2, f)[1] - 100) < 1e-6]
fin = min(ends, key=lambda f: gmsh.model.occ.getCenterOfMass(2, f)[0])
fout = [f for f in ends if f != fin][0]
w.run_solve()                                     # ohne Einlass -> Hinweis
assert errors and "Einlass" in str(errors[-1]), errors
errors.clear()
w.selection = {fin}
w.add_bc("inlet")
b = w.study.bcs[-1]
b.flow_spec, b.value = "volume", 10.0             # 10 l/min
w.selection = {fout}
w.add_bc("outlet")
w.build_domain()
wait()
assert not errors, errors
dom = w.domains[id(w.study)][0]
assert {"inlet_0", "outlet_1", "wall"} <= set(dom.groups), dom.groups
re_txt = w.lbl_flow_info.text()
print("Fluid:", w.lbl_fluid.text())
print("Info:", re_txt)
assert "Re =" in re_txt, re_txt
import math  # noqa: E402
u = 10 / 60000 / (math.pi * 0.01 ** 2)
re_ref = 998.2 * u * 0.02 / 1.002e-3
re_val = float(re_txt.split("Re = ")[1].split(" ")[0].replace(".", ""))
assert abs(re_val - re_ref) / re_ref < 0.01, (re_val, re_ref)
assert any(n.startswith("dom_") for n in w.viewer.plotter.actors)
w.viewer.view("iso")
shot("fluid_rohrbogen.png")

# Phase 3: Vernetzen (Prismenschichten), Schnittanzeige
w.flow_w["mesh_level"].setCurrentIndex(0)                # grob: schneller Test
w.run_mesh()
wait()
assert not errors, errors
fm = w.flow_meshes[id(w.study)][0]
print("Netz Fluid:", fm.summary())
assert fm.n_prisms > 0 and fm.level == "coarse", fm
assert {"inlet_0", "outlet_1", "wall"} == set(fm.markers), fm.markers
assert any(n.startswith("dom_mesh_prisms") for n in w.viewer.plotter.actors)
assert "Wandschichten" in w.lbl_flow_mesh.text(), w.lbl_flow_mesh.text()
w.viewer.view("top")
w.viewer.plotter.reset_camera()
shot("fluid_rohrbogen_netz.png")
w.flow_w["mesh_level"].setCurrentIndex(1)
assert "neu vernetzen" in w.lbl_flow_mesh.text()
w.flow_w["mesh_level"].setCurrentIndex(0)
assert "neu vernetzen" not in w.lbl_flow_mesh.text()
w.chk_flow_mesh.setChecked(False)
assert not any(n.startswith("dom_mesh") for n in w.viewer.plotter.actors)
w.chk_flow_mesh.setChecked(True)

# Phase 4: Rechnen (wenige Iterationen), Verlauf, Kennwerte
w.study.flow.iterations = 40
w.run_solve()                                    # Netz ist aktuell -> rechnet direkt
wait()
assert not errors, errors
fr = w.flow_results[id(w.study)][0]
print("Strömung Fluid:", fr.iterations, "It.,", f"Δp = {fr.dp:.3g} Pa,",
      ", ".join(f"{k}: {o['Q'] * 60000:.3g} l/min" for k, o in fr.openings.items()))
# 40 Iterationen sind nur Einschwingen (Δp kann noch negativ sein, Bewertung kennzeichnet das) – hier zählt die Kette
assert fr.iterations > 0 and np.isfinite(fr.dp) and set(fr.openings) == {"inlet_0", "outlet_1"}, fr
assert len(w.conv_plot.it) >= 30, len(w.conv_plot.it)
assert w.tbl_summary.rowCount() >= 5 and "Druckverlust" in w.tbl_summary.item(2, 0).text()
assert w.right_tabs.isTabVisible(w._conv_tab)
shot("fluid_rohrbogen_ergebnis.png")
w.right_tabs.setCurrentIndex(w._conv_tab)
shot("fluid_rohrbogen_verlauf.png")
w.right_tabs.setCurrentIndex(0)

# Phase 5: Ergebnisfelder im 3D-Fenster (Schnitt, Stromlinien, Wandfelder)
assert id(w.study) in w.flow_fields, "keine Ergebnisfelder"
assert w.resultbar.isEnabled() and not w.grp_flow.isHidden() and w.grp_fem_anim.isHidden()
w._set_ribbon(2)                                         # Menüband „Ergebnisse“ fürs Bild
names = [w.cmb_field.itemData(i) for i in range(w.cmb_field.count())]
assert {"Geschwindigkeit |v|", "Druck", "Wandschubspannung", "y⁺"} <= set(names), names
assert w.cmb_cut.currentIndex() == 3 and w.chk_stream.isChecked()      # Rohrbogen: Schnitt ⊥ Z
acts = set(w.viewer.plotter.actors)
assert {"flow_cut", "flow_stream", "flow_wall"} <= acts, acts
shot("fluid_rohrbogen_geschwindigkeit.png")
# Teilchen-Animation in der Zeitleiste und Werte antasten
assert w.viewer._particles is not None and w.timeline.isEnabled(), "keine Teilchen"
assert "flow_particles" in w.viewer.plotter.actors
p0 = np.array(w.viewer._particles["poly"].points)
w._seek(0.5)
p1 = np.array(w.viewer._particles["poly"].points)
assert np.nanmax(np.abs(p1 - p0)) > 1.0 and "Teilchen t =" in w.lbl_time.text(), w.lbl_time.text()
shot("fluid_rohrbogen_teilchen.png")
ffl = w.flow_fields[id(w.study)]
cut = w.viewer.plotter.actors["flow_cut"].GetMapper().GetInput()
pc = np.asarray(cut.GetPoints().GetData())[len(np.asarray(cut.GetPoints().GetData())) // 2]
txt = w._flow_probe_text(ffl, "Geschwindigkeit |v|", "flow_cut", pc)
assert txt and txt.startswith("Geschwindigkeit |v|:") and "m/s" in txt and "Schnitt" in txt, txt
txt = w._flow_probe_text(ffl, "Geschwindigkeit |v|", "flow_wall", ffl.X[ffl.wall[0, 0]])
assert txt and "Wand" in txt, txt
print("Antasten:", txt)
assert any("Verlustbeiwert" in w.tbl_summary.item(i, 0).text() for i in range(w.tbl_summary.rowCount()))
w.cmb_field.setCurrentIndex(names.index("Druck"))
w.sld_cut.setValue(60)
pump(10)
w._cut_timer.stop()
w._show_result()
assert "Z = " in w.lbl_cut.text(), w.lbl_cut.text()
w.cmb_field.setCurrentIndex(names.index("y⁺"))
assert "flow_cut" not in w.viewer.plotter.actors          # Wandfeld: kein Schnitt
shot("fluid_rohrbogen_yplus.png")
w.cmb_field.setCurrentIndex(names.index("Geschwindigkeit |v|"))

# Änderung -> Gebiet als veraltet markiert
w.flow_w["domain"].setCurrentIndex(1)
assert "neu erzeugen" in w.lbl_domain.text()
w.flow_w["domain"].setCurrentIndex(0)
assert "neu erzeugen" not in w.lbl_domain.text()

# ---------------------------------------------------------------- Projekt speichern / laden
p = os.path.join(tempfile.gettempdir(), "simcraft_flow_test.simcraft")
w.project_path = p
w.save_project()
n_st = len(w.studies)
w.open_project(p)
wait()
st = [s for s in w.studies if s.kind == FLUID][0]
assert len(w.studies) == n_st and st.flow.fluid.name.startswith("Wasser") and st.bcs[0].flow_spec == "volume"
assert st.flow.mesh_level == "coarse" and st.flow.layers, (st.flow.mesh_level, st.flow.layers)
wait()                                           # Strömungsergebnis wird nach dem CAD geladen
wait()
assert not errors, errors
assert id(st) in w.flow_results and id(st) in w.flow_fields, "Strömungsergebnis nicht aus dem Projekt geladen"
assert w.flow_results[id(st)][0].iterations == fr.iterations
w.cur = w.studies.index(st)
w._refresh_study()
pump()
assert "neu vernetzen" not in w.lbl_flow_mesh.text() and w.resultbar.isEnabled()
assert "flow_cut" in w.viewer.plotter.actors or "flow_wall" in w.viewer.plotter.actors
print("Projekt mit Strömungsstudie und Ergebnis gespeichert und geladen")

# ---------------------------------------------------------------- Umströmung Körper
w.load_cad(os.path.join(ROOT, "samples", "koerper.step"))
wait()
w.new_study(AERO)
assert w.flow_w["velocity"].isVisibleTo(w) and not w.flow_w["domain"].isVisibleTo(w)
w.flow_w["velocity"].setValue(30.0)
w.flow_w["ground"].setCurrentIndex(1)
w.flow_w["mesh_level"].setCurrentIndex(0)
w.chk_flow_mesh.setChecked(False)
w.build_domain()
wait()
assert not errors, errors
dom = w.domains[id(w.study)][0]
assert {"inlet", "outlet", "far", "ground", "wall"} <= set(dom.groups), dom.groups
print("Aero:", w.lbl_flow_info.text())
assert "Ma = 0.087" in w.lbl_flow_info.text() or "Ma = 0,087" in w.lbl_flow_info.text(), w.lbl_flow_info.text()
w.viewer.view("iso")
w.viewer.plotter.reset_camera()
shot("aero_koerper.png")
w.build_flow_mesh()
wait()
assert not errors, errors
fm = w.flow_meshes[id(w.study)][0]
print("Netz Aero:", fm.summary(), "| Pyramiden:", fm.n_pyramids)
assert fm.n_prisms > 0 and {"inlet", "outlet", "far", "ground", "wall"} == set(fm.markers), fm.markers
assert any(n.startswith("dom_mesh_prisms") for n in w.viewer.plotter.actors)
x0, y0, z0, x1, y1, z1 = w.geo.bbox                  # Ausschnitt: Körper und Boden (Seitenansicht)
c = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
cam = w.viewer.plotter.camera


def look(focal, zoom):
    w.viewer.view("front")
    w.viewer.plotter.reset_camera()
    cam.focal_point = focal
    cam.position = (focal[0], cam.position[1], focal[2])
    cam.zoom(zoom)
    w.viewer.plotter.renderer.ResetCameraClippingRange()


look(c, 8)
shot("aero_koerper_netz.png")

# Rechnen mit Abbruch: nach 110 Iterationen „Stopp“ (Zwischenstand liegt ab It. 100), wird ausgewertet
w.study.flow.iterations = 2000
w.run_solve()
assert w.btn_stop.isEnabled()
loop_t = __import__("time").time()
while len(w.conv_plot.it) < 15 and __import__("time").time() - loop_t < 300:
    pump(5)
shot("aero_koerper_rechnet.png")
while len(w.conv_plot.it) < 110 and __import__("time").time() - loop_t < 600:
    pump(5)
w.stop_flow()
wait()
assert not errors, errors
fr = w.flow_results[id(w.study)][0]
print("Aero abgebrochen nach", fr.iterations, "It.: c_W =", round(fr.forces["cd"], 4))
assert fr.stopped and fr.iterations < 200 and not w.btn_stop.isEnabled(), (fr.stopped, fr.iterations)
assert "Widerstand" in w.tbl_summary.item(2, 0).text()
shot("aero_koerper_ergebnis.png")
# Phase 5: c_p auf dem Körper, Schnitt seitlich, Stromlinien
assert id(w.study) in w.flow_fields, "keine Ergebnisfelder (Zwischenstand It. 100)"
assert w.cmb_field.currentData() == "Druckbeiwert c_p", w.cmb_field.currentData()
assert w.cmb_cut.currentIndex() == 2                     # Strömung in X -> Schnitt ⊥ Y
assert {"flow_cut", "flow_stream", "flow_wall"} <= set(w.viewer.plotter.actors)
shot("aero_koerper_cp_iso.png")                         # Kamera wie in der Anwendung (eingepasst)
look(c, 4)
shot("aero_koerper_cp.png")
w.cmb_field.setCurrentIndex(w.cmb_field.findData("Geschwindigkeit |v|"))
shot("aero_koerper_geschwindigkeit.png")
w._set_ribbon(1)
shot("aero_ribbon_lasten.png")
w.new_study(1 and "static")
assert not w.card_flow.isVisibleTo(w) and w.card_mat.isVisibleTo(w)
assert not any(n.startswith("dom_") for n in w.viewer.plotter.actors)
print("Fehlerdialoge:", errors or "keine")
print("STRÖMUNGS-GUI-TEST BESTANDEN" if not errors else "FEHLER")
w.close()
sys.exit(1 if errors else 0)
