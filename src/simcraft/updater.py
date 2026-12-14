"""Automatische Updates aus den GitHub-Releases (cortress/SimCraft, öffentlich).

Ablauf (nur in der EXE):
1. check(): neuestes Release über die GitHub-API (ohne Anmeldung), Vergleich mit __version__.
2. download(): ZIP nach <Programm>\\_update laden, Größe und SHA-256 (von GitHub) prüfen.
3. stage(): entpacken nach <Programm>\\_update\\new\\SimCraft, Inhalt prüfen; ready.json schreiben.
4. launch_install(): Hilfsskript (PowerShell) starten; es wartet, bis SimCraft beendet ist, tauscht die
   Programmdateien per Umbenennen (gleiches Laufwerk, schnell) und startet auf Wunsch neu. Bei einem Fehler
   stellt es den alten Stand wieder her. Einstellungen (settings.json) und eigene Dateien bleiben unberührt.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

from . import __version__

REPO = "cortress/SimCraft"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
UA = "SimCraft-Updater"
# Programmdateien, die ein Update ersetzt (alles andere im Ordner bleibt, z. B. settings.json)
PROGRAM_ITEMS = ("SimCraft.exe", "_internal", "samples", "su2", "README.md", "LICENSE", "LICENSES.md")


class UpdateError(Exception):
    pass


def parse_version(s: str) -> tuple:
    s = s.strip().lstrip("vV")
    out = []
    for part in s.split("."):
        num = "".join(ch for ch in part if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out + [0] * (3 - len(out)))


def current_version() -> str:
    return os.environ.get("SIMCRAFT_FAKE_VERSION") or __version__      # Test: ältere Version vortäuschen


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> str:
    if os.environ.get("SIMCRAFT_UPDATE_DIR"):                           # Test: anderer Programmordner
        return os.environ["SIMCRAFT_UPDATE_DIR"]
    if frozen():
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def update_dir() -> str:
    return os.path.join(app_dir(), "_update")


def _get(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def check(timeout: float = 10.0) -> dict | None:
    """Neueres Release als die laufende Version? -> Angaben, sonst None."""
    with _get(API, timeout) as r:
        d = json.load(r)
    tag = d.get("tag_name", "")
    if not tag or d.get("draft") or d.get("prerelease"):
        return None
    if parse_version(tag) <= parse_version(current_version()):
        return None
    asset = next((a for a in d.get("assets", []) if a["name"].startswith("SimCraft-")
                  and a["name"].endswith("-win64.zip")), None)
    if asset is None:
        return None
    digest = asset.get("digest") or ""
    return {"version": tag.lstrip("vV"), "tag": tag, "url": asset["browser_download_url"],
            "name": asset["name"], "size": int(asset["size"]),
            "sha256": digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else "",
            "notes": d.get("body", ""), "html_url": d.get("html_url", "")}


def can_install() -> tuple[bool, str]:
    """Darf/kann dieser Programmordner aktualisiert werden?"""
    if not frozen() and not os.environ.get("SIMCRAFT_UPDATE_DIR"):
        return False, "Quellcode-Start: Updates nur in der EXE."
    d = app_dir()
    try:
        os.makedirs(update_dir(), exist_ok=True)
        probe = os.path.join(update_dir(), ".probe")
        with open(probe, "w") as f:
            f.write("x")
        os.remove(probe)
    except OSError:
        return False, f"Kein Schreibrecht im Programmordner ({d}). Bitte das neue ZIP von GitHub selbst entpacken."
    free = shutil.disk_usage(d).free
    if free < 4 * 300e6:
        return False, f"Zu wenig freier Speicher ({free / 1e9:.1f} GB, nötig etwa 1,2 GB)."
    return True, ""


def download(info: dict, progress=None, stop=None) -> str:
    """ZIP laden und prüfen. progress(bytes, total); stop() -> True bricht ab."""
    os.makedirs(update_dir(), exist_ok=True)
    path = os.path.join(update_dir(), info["name"])
    part = path + ".part"
    h = hashlib.sha256()
    got = 0
    with _get(info["url"], 60) as r, open(part, "wb") as f:
        while True:
            if stop and stop():
                raise UpdateError("abgebrochen")
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if progress:
                progress(got, info["size"])
    if got != info["size"]:
        os.remove(part)
        raise UpdateError(f"Download unvollständig ({got} von {info['size']} Bytes).")
    if info.get("sha256") and h.hexdigest() != info["sha256"]:
        os.remove(part)
        raise UpdateError("Prüfsumme stimmt nicht – Download beschädigt.")
    os.replace(part, path)
    return path


def stage(zip_path: str, info: dict) -> str:
    """Entpacken nach _update\\new und prüfen. Rückgabe: Ordner mit den neuen Programmdateien."""
    new = os.path.join(update_dir(), "new")
    shutil.rmtree(new, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as z:
        root = os.path.realpath(new)
        for n in z.namelist():                               # Pfade dürfen nicht aus dem Ordner führen
            if not os.path.realpath(os.path.join(new, n)).startswith(root):
                raise UpdateError(f"Ungültiger Pfad im ZIP: {n}")
        z.extractall(new)
    src = os.path.join(new, "SimCraft")
    if not os.path.isfile(os.path.join(src, "SimCraft.exe")) or not os.path.isdir(os.path.join(src, "_internal")):
        raise UpdateError("Das ZIP enthält keine SimCraft-Programmdateien.")
    os.remove(zip_path)
    with open(os.path.join(update_dir(), "ready.json"), "w", encoding="utf-8") as f:
        json.dump({"version": info["version"], "src": src}, f)
    return src


def ready() -> dict | None:
    """Fertig entpacktes, neueres Update aus einer früheren Sitzung?"""
    try:
        with open(os.path.join(update_dir(), "ready.json"), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if parse_version(d.get("version", "0")) <= parse_version(current_version()):
        return None
    if not os.path.isfile(os.path.join(d.get("src", ""), "SimCraft.exe")):
        return None
    return d


def cleanup():
    """Beim Start: Reste eines erledigten oder abgebrochenen Updates entfernen (ein bereites Update bleibt)."""
    d = update_dir()
    if not os.path.isdir(d) or ready():
        return
    for n in os.listdir(d):
        if n == "update.log":
            continue
        p = os.path.join(d, n)
        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else _silent_remove(p)


def _silent_remove(p):
    try:
        os.remove(p)
    except OSError:
        pass


_PS = r'''
param([int]$ProcId, [string]$App, [string]$Src, [int]$Restart)
$ErrorActionPreference = "Stop"
$log = Join-Path $App "_update\update.log"
function Log($m) { Add-Content -Path $log -Value ("{0:yyyy-MM-dd HH:mm:ss}  {1}" -f (Get-Date), $m) -Encoding UTF8 }
Log "Update startet, warte auf SimCraft (PID $ProcId)"
try { Wait-Process -Id $ProcId -Timeout 120 -ErrorAction SilentlyContinue } catch {}
Start-Sleep -Milliseconds 500
$items = @({items})
$old = Join-Path $App "_update\old"
if (Test-Path $old) { Remove-Item $old -Recurse -Force }
New-Item -ItemType Directory -Force $old | Out-Null
$moved = @()
$placed = @()
try {
    foreach ($n in $items) {
        $s = Join-Path $Src $n
        if (-not (Test-Path $s)) { continue }
        $t = Join-Path $App $n
        if (Test-Path $t) {
            $ok = $false
            for ($i = 0; $i -lt 20 -and -not $ok; $i++) {
                try { Move-Item $t (Join-Path $old $n) -ErrorAction Stop; $ok = $true } catch { Start-Sleep -Milliseconds 500 }
            }
            if (-not $ok) { throw "$n ist noch gesperrt" }
            $moved += $n
        }
        Move-Item $s $t
        $placed += $n
    }
    Remove-Item (Join-Path $App "cache") -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $App "_update\ready.json") -Force -ErrorAction SilentlyContinue
    Log "Update installiert"
} catch {
    Log ("FEHLER: " + $_.Exception.Message + " – stelle alten Stand wieder her")
    foreach ($n in $placed) { $t = Join-Path $App $n; if (Test-Path $t) { Remove-Item $t -Recurse -Force -ErrorAction SilentlyContinue } }
    foreach ($n in $moved) { Move-Item (Join-Path $old $n) (Join-Path $App $n) -ErrorAction SilentlyContinue }
    Remove-Item (Join-Path $App "_update\ready.json") -Force -ErrorAction SilentlyContinue
}
if ($Restart -eq 1) { Start-Process (Join-Path $App "SimCraft.exe") -WorkingDirectory $App }
Start-Sleep -Seconds 2
Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $App "_update\new") -Recurse -Force -ErrorAction SilentlyContinue
Log "fertig"
'''


def write_script() -> str:
    script = os.path.join(update_dir(), "install.ps1")
    items = ", ".join(f'"{n}"' for n in PROGRAM_ITEMS)
    with open(script, "w", encoding="utf-8-sig") as f:
        f.write(_PS.replace("{items}", items))
    return script


def launch_install(src: str, restart: bool, pid: int | None = None) -> None:
    """Hilfsskript starten; es läuft unabhängig weiter, nachdem SimCraft beendet ist."""
    script = write_script()
    args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", script, "-ProcId", str(pid or os.getpid()), "-App", app_dir(), "-Src", src,
            "-Restart", "1" if restart else "0"]
    base = 0x00000200 | 0x08000000                      # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    try:   # aus einem Job (Starter, Terminal) lösen, sonst endet das Skript mit SimCraft
        subprocess.Popen(args, creationflags=base | 0x01000000, close_fds=True, cwd=update_dir())
    except OSError:
        subprocess.Popen(args, creationflags=base, close_fds=True, cwd=update_dir())
