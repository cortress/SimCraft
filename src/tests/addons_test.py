"""Test Zusatzpakete (simcraft/addons.py): Laden über einen lokalen Paketindex, Prüfsumme, Größe, unsichere Pfade,
Ersetzen, Entfernen. Ohne Netz – die GitHub-Abfrage wird über SIMCRAFT_ADDON_INDEX ersetzt.

Aufruf:  ..\\_tools\\python\\python.exe tests\\addons_test.py
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TMP = tempfile.mkdtemp(prefix="simcraft_addons_")
os.environ["SIMCRAFT_UPDATE_DIR"] = os.path.join(TMP, "app")          # Programmordner des Tests
os.makedirs(os.environ["SIMCRAFT_UPDATE_DIR"])
from simcraft import addons, updater  # noqa: E402

fails = []


def ok(name, cond, info=""):
    if not cond:
        fails.append(name)
    print(f"  [{'OK ' if cond else 'FEHLER'}] {name} {info}")


def make_zip(name, files, version=None):
    p = os.path.join(TMP, name)
    with zipfile.ZipFile(p, "w") as z:
        for n, data in files.items():
            z.writestr(n, data)
        z.writestr("openfoam/addon.json", json.dumps({"id": "openfoam", "version": version or
                                                      addons.CATALOG["openfoam"]["version"]}))
    data = open(p, "rb").read()
    return p, {"url": pathlib.Path(p).as_uri(), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def index(info):
    p = os.path.join(TMP, "index.json")
    json.dump({"openfoam": info}, open(p, "w"))
    os.environ["SIMCRAFT_ADDON_INDEX"] = p


try:
    print("Zusatzpakete")
    ok("Ordner addons bleibt bei Updates erhalten", "addons" not in updater.PROGRAM_ITEMS)
    ok("anfangs nicht installiert", addons.installed("openfoam") is None)
    zp, info = make_zip("good.zip", {"openfoam/bin/simpleFoam.exe": b"MZ" + b"x" * 5000, "openfoam/etc/a": b"1"})
    index(info)
    ok("Index gelesen", addons.remote_info("openfoam") == info)
    seen = []
    m = addons.install("openfoam", progress=lambda g, t: seen.append((g, t)))
    ok("installiert", m is not None and os.path.exists(os.path.join(addons.addon_dir("openfoam"), "bin",
                                                                       "simpleFoam.exe")))
    ok("Fortschritt gemeldet", seen and seen[-1] == (info["size"], info["size"]))
    ok("keine Reste (_download, .new, .old)",
       sorted(os.listdir(addons.root())) in (["_download", "openfoam"], ["openfoam"]) and
       not os.listdir(os.path.join(addons.root(), "_download")), str(os.listdir(addons.root())))
    ok("nicht veraltet", not addons.outdated("openfoam"))

    bad = dict(info, sha256="0" * 64)
    try:
        addons.install("openfoam", info=bad)
        ok("falsche Prüfsumme abgelehnt", False)
    except addons.AddonError as ex:
        ok("falsche Prüfsumme abgelehnt", "Prüfsumme" in str(ex))
    ok("altes Paket bleibt nach Fehler", addons.installed("openfoam") is not None)
    try:
        addons.install("openfoam", info=dict(info, size=info["size"] + 1))
        ok("falsche Größe abgelehnt", False)
    except addons.AddonError as ex:
        ok("falsche Größe abgelehnt", "unvollständig" in str(ex) or "Speicher" in str(ex), str(ex))
    _, evil = make_zip("evil.zip", {"openfoam/bin/simpleFoam.exe": b"MZ", "../../boese.txt": b"x"})
    try:
        addons.install("openfoam", info=evil)
        ok("Pfad außerhalb des Pakets abgelehnt", False)
    except addons.AddonError as ex:
        ok("Pfad außerhalb des Pakets abgelehnt", "Pfad" in str(ex))
    ok("nichts außerhalb geschrieben", not os.path.exists(os.path.join(TMP, "boese.txt")))
    _, broken = make_zip("broken.zip", {"openfoam/etc/a": b"1"})
    try:
        addons.install("openfoam", info=broken)
        ok("Paket ohne Programm abgelehnt", False)
    except addons.AddonError:
        ok("Paket ohne Programm abgelehnt", True)

    _, old = make_zip("old.zip", {"openfoam/bin/simpleFoam.exe": b"MZ"}, version="1.0")
    addons.install("openfoam", info=old)
    ok("ältere Fassung als veraltet erkannt", addons.outdated("openfoam"))
    addons.install("openfoam", info=info)
    ok("Aktualisieren ersetzt", not addons.outdated("openfoam"))
    try:
        addons.install("openfoam", info=info, stop=lambda: True)
        ok("Abbrechen", False)
    except addons.AddonError as ex:
        ok("Abbrechen", "abgebrochen" in str(ex))
    addons.remove("openfoam")
    ok("entfernt", addons.installed("openfoam") is None and not os.path.exists(addons.addon_dir("openfoam")))

    # Oberfläche: Installieren über den Dialog (Rückfragen automatisch „Ja“), Liste in den Einstellungen
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])
    asked = []
    QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.Yes)[1])
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    QMessageBox.warning = staticmethod(lambda *a, **k: asked.append("WARNUNG " + a[2]))
    from simcraft.gui import addons_ui
    ok("Oberfläche: Installieren", addons_ui.install(None, "openfoam") and addons.installed("openfoam") is not None,
       str(asked[-1:])[:80])
    ok("Rückfrage nennt Downloadgröße", asked and "MB" in asked[0])
    box = addons_ui.AddonsBox()
    lbl, btn = box.rows["openfoam"]
    ok("Liste zeigt installiert", "installiert" in lbl.text() and btn.text() == "Entfernen", btn.text())
    box._toggle("openfoam")
    ok("Oberfläche: Entfernen", addons.installed("openfoam") is None and btn.text() == "Installieren", btn.text())

    from simcraft.cfd import openfoam
    from simcraft.model import Study, FLUID, AERO
    st = Study(FLUID)
    st.flow.free_outlet = True
    ok("ohne Paket: automatisch SU2", not openfoam.wanted(st))
    st.flow.solver = "openfoam"
    ok("OpenFOAM gewählt", openfoam.wanted(st))
    st2 = Study(AERO)
    st2.flow.solver = "openfoam"
    ok("Umströmung immer SU2", not openfoam.wanted(st2))
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print()
print("ZUSATZPAKETE OK" if not fails else f"FEHLER: {fails}")
sys.exit(1 if fails else 0)
