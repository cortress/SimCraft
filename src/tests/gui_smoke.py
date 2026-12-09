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
from femsim.gui import style                         # noqa: E402
app.setStyleSheet(style.stylesheet())
from femsim.gui.main_window import MainWindow       # noqa: E402
from femsim.model import BC, STATIC, MODAL, THERMAL  # noqa: E402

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
p = os.path.join(os.environ.get("TEMP", "."), "femsim_smoke.femsim")
w.project_path = p
w.save_project()
print("Projekt gespeichert:", os.path.getsize(p), "Bytes")
print("Fehlerdialoge:", errors or "keine")
ok = bool(rt and rs and rm is not None and not errors)
print("GUI-TEST BESTANDEN" if ok else "GUI-TEST FEHLGESCHLAGEN")
w.close()
sys.exit(0 if ok else 1)
