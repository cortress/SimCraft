"""Updater ohne großen Download: Versionsvergleich, GitHub-Abfrage, Entpacken und Austausch eines kleinen
Test-Releases in einem Testordner (Einstellungen bleiben), Rückfall auf den alten Stand bei gesperrter Datei."""
import json
import os
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
FAIL = []


def ok(name, cond, info=""):
    print(f"  [{'OK ' if cond else 'XX '}] {name} {info}")
    if not cond:
        FAIL.append(name)


def make_app(d):
    os.makedirs(os.path.join(d, "_internal"))
    open(os.path.join(d, "SimCraft.exe"), "w").write("alt")
    open(os.path.join(d, "_internal", "alt.txt"), "w").write("alt")
    os.makedirs(os.path.join(d, "cache"))
    open(os.path.join(d, "settings.json"), "w").write('{"theme": "light"}')
    open(os.path.join(d, "eigene.txt"), "w").write("bleibt")


def make_zip(path):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("SimCraft/SimCraft.exe", "neu")
        z.writestr("SimCraft/_internal/neu.txt", "neu")
        z.writestr("SimCraft/samples/a.step", "x")
        z.writestr("SimCraft/README.md", "neu")


def install_sync(u, src):
    """Skript wie launch_install, aber synchron (Test wartet)."""
    script = u.write_script()
    subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, "-ProcId", "999999",
                    "-App", u.app_dir(), "-Src", src, "-Restart", "0"], check=True)


def main():
    tmp = tempfile.mkdtemp(prefix="simcraft_upd_")
    os.environ["SIMCRAFT_UPDATE_DIR"] = tmp
    os.environ["SIMCRAFT_FAKE_VERSION"] = "0.1.0"
    from simcraft import updater as u
    print("1) Versionen")
    ok("0.10.0 > 0.9.9", u.parse_version("v0.10.0") > u.parse_version("0.9.9"))
    ok("0.7.0 == v0.7", u.parse_version("0.7.0") == u.parse_version("v0.7"))
    print("2) GitHub-Abfrage (öffentliches Repo, ohne Anmeldung)")
    try:
        info = u.check()
        ok("neueres Release als 0.1.0 gefunden", info is not None and info["sha256"] != "",
           f"{info and info['version']} ({info and info['size'] // 2**20} MB)")
    except Exception as ex:  # noqa: BLE001
        print(f"  [-- ] ohne Netz übersprungen: {ex}")
    print("3) Entpacken und Austausch")
    make_app(tmp)
    ok("Schreibrecht", u.can_install()[0], u.can_install()[1])
    zp = os.path.join(u.update_dir(), "SimCraft-9.9.9-win64.zip")
    make_zip(zp)
    src = u.stage(zp, {"version": "9.9.9"})
    ok("bereit nach dem Entpacken", (u.ready() or {}).get("version") == "9.9.9")
    install_sync(u, src)
    ok("neue EXE", open(os.path.join(tmp, "SimCraft.exe")).read() == "neu")
    ok("neues _internal, altes weg", os.path.exists(os.path.join(tmp, "_internal", "neu.txt"))
       and not os.path.exists(os.path.join(tmp, "_internal", "alt.txt")))
    ok("Einstellungen erhalten", json.load(open(os.path.join(tmp, "settings.json"))) == {"theme": "light"})
    ok("eigene Datei erhalten", open(os.path.join(tmp, "eigene.txt")).read() == "bleibt")
    ok("Numba-Cache entfernt", not os.path.exists(os.path.join(tmp, "cache")))
    ok("Zwischenordner aufgeräumt", not os.path.exists(os.path.join(u.update_dir(), "new"))
       and not os.path.exists(os.path.join(u.update_dir(), "old")) and u.ready() is None)
    print("4) Gesperrte Datei: alter Stand bleibt")
    zp = os.path.join(u.update_dir(), "SimCraft-9.9.10-win64.zip")
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("SimCraft/SimCraft.exe", "neuer")
        z.writestr("SimCraft/_internal/x.txt", "x")
    src = u.stage(zp, {"version": "9.9.10"})
    lock = subprocess.Popen(["powershell.exe", "-NoProfile", "-Command",
                             f"$f=[IO.File]::Open('{os.path.join(tmp, '_internal', 'neu.txt')}','Open','Read','None');"
                             "Start-Sleep 20; $f.Close()"])
    import time
    time.sleep(2)
    install_sync(u, src)
    lock.kill()
    log = open(os.path.join(u.update_dir(), "update.log"), encoding="utf-8-sig").read()
    ok("Fehler protokolliert", "FEHLER" in log)
    ok("EXE wieder die alte", open(os.path.join(tmp, "SimCraft.exe")).read() == "neu")
    ok("_internal wieder das alte", os.path.exists(os.path.join(tmp, "_internal", "neu.txt")))
    print("\nUPDATER-TEST BESTANDEN" if not FAIL else f"\nUPDATER-TEST FEHLGESCHLAGEN: {FAIL}")
    return not FAIL


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
