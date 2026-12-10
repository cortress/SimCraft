"""Dateiimport: STEP/IGES/BREP direkt, SolidCraft (.sc) ueber solidcraft-cli,
SolidWorks nur als STEP-Export."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import tempfile

from . import settings
from .geometry import CAD_EXTENSIONS, load_cad, Geometry

SOLIDCRAFT_EXT = (".sc",)
SOLIDWORKS_EXT = (".sldprt", ".sldasm", ".slddrw")

FILE_FILTER = ("CAD-Dateien (*.step *.stp *.iges *.igs *.brep *.stl *.sc *.sldprt *.sldasm);;"
               "STEP (*.step *.stp);;STL-Netz (*.stl);;IGES (*.iges *.igs);;SolidCraft (*.sc);;Alle Dateien (*.*)")


class ImportError_(RuntimeError):
    pass


def find_solidcraft_cli() -> str | None:
    p = settings.get("solidcraft_cli", "")
    if p and os.path.isfile(p):
        return p
    found = shutil.which("solidcraft-cli")
    if found:
        return found
    patterns = []
    for root in {os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("LOCALAPPDATA", ""), r"C:\Programme", r"D:\Programme",
                 r"C:\Tools", r"D:\Tools", os.path.expanduser("~")}:
        if root:
            patterns += [os.path.join(root, "solidcraft*", "solidcraft-cli.exe"),
                         os.path.join(root, "Programs", "solidcraft*", "solidcraft-cli.exe"),
                         os.path.join(root, "SolidCraft", "solidcraft-cli.exe")]
    hits = sorted({h for pat in patterns for h in glob.glob(pat)}, reverse=True)  # neueste Version zuerst
    if hits:
        settings.set("solidcraft_cli", hits[0])
        return hits[0]
    return None


def solidcraft_to_step(sc_path: str, cli: str | None = None) -> str:
    cli = cli or find_solidcraft_cli()
    if not cli:
        raise ImportError_("SolidCraft wurde nicht gefunden. Bitte unter Einstellungen den Pfad zu "
                           "solidcraft-cli.exe angeben oder die Datei in SolidCraft als STEP exportieren.")
    out_dir = tempfile.mkdtemp(prefix="simcraft_sc_")
    out = os.path.join(out_dir, os.path.splitext(os.path.basename(sc_path))[0] + ".step")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    p = subprocess.run([cli, "run", "--in", sc_path, "--out", out, "--quiet"],
                       capture_output=True, text=True, timeout=600, creationflags=flags)
    if p.returncode != 0 or not os.path.isfile(out):
        msg = (p.stderr or p.stdout or "").strip()[-800:]
        raise ImportError_(f"SolidCraft-Export fehlgeschlagen (Code {p.returncode}):\n{msg}")
    return out


def open_cad(path: str, log=print) -> tuple[Geometry, str]:
    """Oeffnet eine CAD-Datei. Rueckgabe: (Geometrie, tatsaechlich gelesene STEP/CAD-Datei)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in SOLIDWORKS_EXT:
        raise ImportError_(
            "SolidWorks-Dateien haben ein geschlossenes Format.\n\n"
            "Bitte in SolidWorks exportieren: Datei > Speichern unter > Dateityp \"STEP AP214 (*.step)\" "
            "und dann die STEP-Datei öffnen.")
    src = path
    if ext in SOLIDCRAFT_EXT:
        log("SolidCraft-Datei wird nach STEP umgewandelt ...")
        src = solidcraft_to_step(path)
        log(f"Umgewandelt: {src}")
    elif ext not in CAD_EXTENSIONS:
        raise ImportError_(f"Dateityp {ext} wird nicht unterstützt.")
    geo = load_cad(src)
    geo.path = path
    if geo.kind == "stl":
        log(f"STL: {len(geo.faces)} Flächen nach Knickwinkel erkannt; Maße werden als mm gelesen"
            + (f"; {geo.note}" if geo.note else "") + ". Strömungsstudien brauchen STEP.")
    return geo, src
