"""Skript-Test der Oberflaeche: laedt ein Teil, legt Studien an, rechnet alle drei
Analysearten und koppelt Thermik -> Waermedehnung. Aufruf: python tests\\gui_smoke.py <cad>"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("QT_API", "pyside6")
import numpy as np                                   # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer        # noqa: E402

app = QApplication(sys.argv)
from simcraft.gui import style                         # noqa: E402
app.setStyleSheet(style.stylesheet())
from simcraft.gui.main_window import MainWindow       # noqa: E402
from simcraft.model import BC, STATIC, MODAL, THERMAL  # noqa: E402

errors = []
QMessageBox.critical = staticmethod(lambda *a: errors.append(a[2]))
QMessageBox.warning = staticmethod(lambda *a: errors.append(a[2]))
w = MainWindow()
w.show()


def wait_worker():
    loop = QEventLoop()
    def poll():
        if not (w.worker and w.worker.isRunning()):
            loop.quit()
    t = QTimer()
    t.timeout.connect(poll)
    t.start(100)
    loop.exec()
    app.processEvents()


w._warm.wait()
w.load_cad(sys.argv[1])
wait_worker()
geo = w.geo
print("geladen:", len(geo.faces), "Flaechen")
# groesste und kleinste z-Flaeche bestimmen: unterste Flaeche = Einspannung
w.run_mesh()
wait_worker()
m = w.mesh
zmin = {f: m.nodes[t.ravel(), 2].mean() for f, t in m.face_tris.items()}
bottom = min(zmin, key=zmin.get)
top = max(zmin, key=zmin.get)
print("Netz:", m.n_nodes, "Knoten; unten Flaeche", bottom, "oben", top)

# Thermik
w.new_study(THERMAL)
w.study.bcs = [BC("temperature", faces=[bottom], value=20.0),
               BC("heat_power", faces=[top], value=5.0),
               BC("convection", faces=[f for f in geo.faces if f not in (bottom, top)], value=10.0, value2=20.0)]
w._refresh_study()
w.run_solve()
wait_worker()
rt = w.results.get(id(w.study))
print("Thermik:", rt and rt.summary)

# Statik mit Waermedehnung aus Thermik + Schwerkraft
w.cur = 0
w._refresh_study()
w.study.bcs = [BC("fixed", faces=[bottom]), BC("gravity", fz=-9.81),
               BC("thermal_strain", source="thermal", value2=20.0)]
w._refresh_study()
w.run_solve()
wait_worker()
rs = w.results.get(id(w.study))
print("Statik:", rs and rs.summary)
for i in range(w.cmb_field.count()):       # alle Ergebnisfelder anzeigen
    w.cmb_field.setCurrentIndex(i)
    app.processEvents()

# 3D-Druck: PETG-CF, Druckrichtung Y -> Layer-Felder vorhanden
i = w.cmb_mat.findText("PETG-CF (3D-Druck)")
w.cmb_mat.setCurrentIndex(i)
w._on_material_chosen(i)
w.cmb_build.setCurrentIndex(1)
w.study.bcs = [BC("fixed", faces=[bottom]), BC("force", faces=[top], fy=-50.0)]
w.run_solve()
wait_worker()
rp = w.results.get(id(w.study))
print("3D-Druck:", {k: v for k, v in rp.summary.items() if "Layer" in k or "Empf" in k or "Versagt" in k or "Druck" in k})
assert w.cmb_field.currentData() == "Sicherheitsfaktor gesamt"
assert w.cmb_build.isVisible() and w.mat_fields["strength_z"].isVisible()

# Punktlast per simuliertem Klick, Richtung als Vektor
w.study.bcs = [BC("fixed", faces=[bottom])]
w._refresh_bc_list()
w.add_bc("force")
bf = w.study.bcs[-1]
bf.apply, bf.dir_mode, bf.magnitude, bf.dvec = "point", "vector", 80.0, [1.0, 0.0, -1.0]
w._build_bc_editor(bf)
w.viewer.last_pick = m.nodes[m.face_tris[top][0, 0]].copy()
w._on_face_clicked(top, False)
assert bf.faces == [top] and np.allclose(bf.point, w.viewer.last_pick)
assert any(n.startswith("ov_f") for n in w.viewer.plotter.actors), "Kraftpfeil fehlt"
w.run_solve()
wait_worker()
rpt = w.results.get(id(w.study))
print("Punktlast: Summe Lasten", rpt and rpt.summary["Summe Lasten"])
w._clear_selection()

# Modal
w.new_study(MODAL)
w.run_solve()
wait_worker()
rm = w.results.get(id(w.study))
print("Modal:", rm and np.round(rm.frequencies, 1))
w.btn_anim.setChecked(True)
for _ in range(20):
    app.processEvents()
w.btn_anim.setChecked(False)

# Projekt speichern / laden
p = os.path.join(os.environ.get("TEMP", "."), "femsim_smoke.simcraft")
w.project_path = p
w.save_project()
print("Projekt gespeichert:", os.path.getsize(p), "Bytes")

# Verschraubung + Schweissnaht am Beispielteil
sample = os.path.join(os.path.dirname(__file__), "..", "..", "samples", "winkel_verschraubt.step")
w.load_cad(sample)
wait_worker()
w.run_mesh()
wait_worker()
m = w.mesh
w.cur = 0
w.studies = [w.studies[0]]
w.study.bcs = []
w.study.default_material = __import__("simcraft.materials", fromlist=["LIBRARY"]).LIBRARY["Baustahl S235"]
w._refresh_study()


def hole_faces(xc, z0, z1):
    out = []
    for f, t in m.face_tris.items():
        P = m.nodes[t.ravel()]
        r = np.hypot(P[:, 0] - xc, P[:, 1] - 25)
        if np.allclose(r, 4.5, atol=0.05) and P[:, 2].min() >= z0 - 1e-6 and P[:, 2].max() <= z1 + 1e-6:
            out.append(f)
    return out


zc = {f: m.nodes[t.ravel(), 2] for f, t in m.face_tris.items()}
foot_bottom = [f for f, z in zc.items() if np.allclose(z, -20)]
rib_top = [f for f, z in zc.items() if np.allclose(z, 68)]
w.add_bc("fixed")
w.study.bcs[-1].faces = foot_bottom
for xc in (20, 80):
    w.add_bc("bolt")
    bb = w.study.bcs[-1]
    w._bolt_side = 0
    for f in hole_faces(xc, 0, 8):
        w._on_face_clicked(f, False)
    w._bolt_side = 1
    for f in hole_faces(xc, -20, -2):
        w._on_face_clicked(f, False)
    bb.bolt_size, bb.bolt_grade, bb.preload_on = "M8", "8.8", True
w.add_bc("weld")
bw = w.study.bcs[-1]
print("Schweissnaht zwischen", bw.volumes, "| beruehrende Paare:", w.geo.touching_pairs())
w.add_bc("force")
w.study.bcs[-1].faces = rib_top
w.study.bcs[-1].fz, w.study.bcs[-1].fx = 0.0, 2000.0
w._refresh_bc_list()
legend_ok = w.viewer.plotter.legend is not None
w.run_solve()
wait_worker()
rc = w.results.get(id(w.study))
for c in (rc.connectors if rc else []):
    print(f"  {c['name']}: SF {c['sf']:.3g}")
assert rc and len(rc.connectors) == 3, "Schrauben/Naht fehlen im Ergebnis"
assert legend_ok, "Farblegende fehlt"
# Bewertung, Zeitleiste, Ansichtsauswahl, PDF, Projektdatei mit eingebettetem CAD
assert w.assessment is not None and w.assessment.findings, "Bewertung fehlt"
print("Bewertung:", w.assessment.headline)
w._seek(0.3)
assert w.sld_time.value() == 30 and "30" in w.lbl_time.text()
w._seek(1.0)
w._space()
assert w.viewer.view_selector_visible() and len(w.viewer._sel["dirs"]) == 26, "Ansichtsauswahl"
w._escape()
assert not w.viewer.view_selector_visible()
pdf = w.export_pdf(os.path.join(os.environ.get("TEMP", "."), "simcraft_smoke.pdf"), open_after=False)
assert pdf and os.path.getsize(pdf) > 50_000, "PDF-Bericht fehlt"
import zipfile                                   # noqa: E402
w.project_path = os.path.join(os.environ.get("TEMP", "."), "simcraft_smoke2.simcraft")
w.save_project()
assert any(n.startswith("cad/") for n in zipfile.ZipFile(w.project_path).namelist()), "CAD nicht eingebettet"
print("Fehlerdialoge:", errors or "keine")
ok = bool(rt and rs and rm is not None and not errors)
print("GUI-TEST BESTANDEN" if ok else "GUI-TEST FEHLGESCHLAGEN")
w.close()
sys.exit(0 if ok else 1)
