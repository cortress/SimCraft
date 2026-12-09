"""Projektdatei .simcraft: ZIP-Container mit project.json und eingebettetem CAD-Modell.

Damit ist ein Projekt eine einzige Datei, die sich weitergeben laesst. Alte
FEMSim-Projekte (.femsim, reines JSON mit verlinktem CAD) werden weiter gelesen.
"""
from __future__ import annotations

import hashlib
import json
import os
import zipfile

EXT = ".simcraft"
FILTER = "SimCraft-Projekt (*.simcraft);;Älteres FEMSim-Projekt (*.femsim)"
FORMAT = 1


def _cache_dir() -> str:
    d = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "SimCraft", "projekte")
    os.makedirs(d, exist_ok=True)
    return d


def save(path: str, data: dict, cad_path: str):
    """data: JSON-faehiges Projekt. Das CAD wird mit in die Datei gepackt."""
    data = dict(data, format=FORMAT, cad_name=os.path.basename(cad_path) if cad_path else "")
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json", json.dumps(data, indent=2, ensure_ascii=False))
        if cad_path and os.path.isfile(cad_path):
            z.write(cad_path, "cad/" + os.path.basename(cad_path))
    os.replace(tmp, path)          # erst nach vollstaendigem Schreiben ersetzen


def load(path: str) -> tuple[dict, str]:
    """-> (Projektdaten, Pfad zu einer lesbaren CAD-Datei oder "")."""
    if not zipfile.is_zipfile(path):               # FEMSim 0.1/0.2: JSON, CAD verlinkt
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        cad = d.get("cad_path", "")
        if not os.path.isfile(cad):
            alt = os.path.join(os.path.dirname(path), os.path.basename(cad))
            cad = alt if os.path.isfile(alt) else ""
        return d, cad
    with zipfile.ZipFile(path) as z:
        d = json.loads(z.read("project.json").decode("utf-8"))
        names = [n for n in z.namelist() if n.startswith("cad/") and not n.endswith("/")]
        if not names:
            return d, d.get("cad_path", "") if os.path.isfile(d.get("cad_path", "")) else ""
        blob = z.read(names[0])
    # eingebettetes CAD in einen Cache-Ordner auspacken (Inhalt-Hash -> keine Doppelten)
    h = hashlib.sha1(blob).hexdigest()[:16]
    out_dir = os.path.join(_cache_dir(), h)
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, os.path.basename(names[0]))
    if not os.path.isfile(out) or os.path.getsize(out) != len(blob):
        with open(out, "wb") as f:
            f.write(blob)
    return d, out


def register_file_type(exe: str, icon: str) -> None:
    """Verknuepft .simcraft fuer den aktuellen Benutzer mit SimCraft (HKCU, ohne Adminrechte)."""
    import winreg
    base = r"Software\Classes"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\{EXT}") as k:
        winreg.SetValue(k, "", winreg.REG_SZ, "SimCraft.Projekt")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base}\SimCraft.Projekt") as k:
        winreg.SetValue(k, "", winreg.REG_SZ, "SimCraft-Projekt")
        winreg.SetValue(k, "DefaultIcon", winreg.REG_SZ, f'"{icon}"')
        winreg.SetValue(k, r"shell\open\command", winreg.REG_SZ, f'"{exe}" "%1"')
    import ctypes
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)   # Explorer-Icons auffrischen
