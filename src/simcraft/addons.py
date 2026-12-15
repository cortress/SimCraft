"""Zusatzpakete: große, nicht von allen gebrauchte Programme, die SimCraft erst bei Bedarf lädt.

Ein Paket liegt als ZIP an einem eigenen GitHub-Release (Vorabversion, damit der Updater es nicht für ein
SimCraft-Update hält) und wird nach <Programmordner>\\addons\\<id> entpackt. Updates von SimCraft lassen den Ordner
`addons` unangetastet (updater.PROGRAM_ITEMS). Im Quellcode-Start ist der Programmordner `src`.

Test: SIMCRAFT_ADDON_INDEX = JSON-Datei {id: {"url", "size", "sha256"}} statt der GitHub-Abfrage (url auch file://).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import urllib.request
import zipfile

from . import updater

REPO = updater.REPO
CATALOG = {
    "openfoam": {
        "name": "OpenFOAM-Strömungslöser",
        "info": "Zweiter Strömungslöser (OpenFOAM v2606, ESI-OpenCFD, GPL v3). Rechnet Düsen und Sprinkler mit "
                "Austritt ins Freie stabil, an denen SU2 scheitert. Nutzt einen Prozessorkern.",
        "version": "2606.1",
        "tag": "addon-openfoam-2606.1",
        "asset": "SimCraft-Addon-OpenFOAM-2606.1-win64.zip",
        "check": os.path.join("bin", "simpleFoam.exe"),
    },
}


class AddonError(Exception):
    pass


def root() -> str:
    return os.path.join(updater.app_dir(), "addons")


def addon_dir(aid: str) -> str:
    return os.path.join(root(), aid)


def installed(aid: str) -> dict | None:
    """Angaben aus addon.json, wenn das Paket vollständig installiert ist."""
    d = addon_dir(aid)
    try:
        with open(os.path.join(d, "addon.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return None
    if not os.path.exists(os.path.join(d, CATALOG[aid]["check"])):
        return None
    meta["dir"] = d
    meta["size"] = sum(os.path.getsize(os.path.join(r, n)) for r, _, fs in os.walk(d) for n in fs)
    return meta


def outdated(aid: str) -> bool:
    m = installed(aid)
    return bool(m) and updater.parse_version(m.get("version", "0")) < updater.parse_version(CATALOG[aid]["version"])


def remote_info(aid: str, timeout: float = 15.0) -> dict:
    """Download-Angaben (url, size, sha256) des Pakets für diese SimCraft-Version."""
    spec = CATALOG[aid]
    idx = os.environ.get("SIMCRAFT_ADDON_INDEX")
    if idx:
        with open(idx, encoding="utf-8") as f:
            return json.load(f)[aid]
    url = f"https://api.github.com/repos/{REPO}/releases/tags/{spec['tag']}"
    try:
        with updater._get(url, timeout) as r:
            d = json.load(r)
    except Exception as ex:  # noqa: BLE001
        raise AddonError(f"Paketliste nicht erreichbar ({ex}).") from ex
    a = next((a for a in d.get("assets", []) if a["name"] == spec["asset"]), None)
    if a is None:
        raise AddonError(f"{spec['asset']} fehlt im Release {spec['tag']}.")
    dg = a.get("digest") or ""
    return {"url": a["browser_download_url"], "size": int(a["size"]),
            "sha256": dg.split(":", 1)[1].lower() if dg.startswith("sha256:") else ""}


def install(aid: str, progress=None, stop=None, info: dict | None = None) -> dict:
    """Lädt, prüft und entpackt das Paket. progress(bytes, total); stop() -> True bricht ab."""
    spec = CATALOG[aid]
    info = info or remote_info(aid)
    os.makedirs(root(), exist_ok=True)
    tmp = os.path.join(root(), "_download")
    os.makedirs(tmp, exist_ok=True)
    free = shutil.disk_usage(root()).free
    if free < 4 * info["size"]:
        raise AddonError(f"Zu wenig freier Speicher ({free / 1e9:.1f} GB, nötig etwa {4 * info['size'] / 1e9:.1f} GB).")
    part = os.path.join(tmp, spec["asset"] + ".part")
    h, got = hashlib.sha256(), 0
    try:
        req = urllib.request.Request(info["url"], headers={"User-Agent": updater.UA})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            while True:
                if stop and stop():
                    raise AddonError("abgebrochen")
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, info["size"])
        if got != info["size"]:
            raise AddonError(f"Download unvollständig ({got} von {info['size']} Bytes).")
        if info.get("sha256") and h.hexdigest() != info["sha256"]:
            raise AddonError("Prüfsumme stimmt nicht – Download beschädigt.")
        new = addon_dir(aid) + ".new"
        shutil.rmtree(new, ignore_errors=True)
        with zipfile.ZipFile(part) as z:
            for n in z.namelist():                       # nur Pfade unterhalb des Paketordners
                p = os.path.normpath(n)
                if os.path.isabs(p) or p.startswith("..") or not p.startswith(aid + os.sep):
                    raise AddonError(f"Unerwarteter Pfad im Paket: {n}")
            z.extractall(root() + os.sep + "_x")
        shutil.move(os.path.join(root(), "_x", aid), new)
        shutil.rmtree(os.path.join(root(), "_x"), ignore_errors=True)
        if not os.path.exists(os.path.join(new, spec["check"])):
            shutil.rmtree(new, ignore_errors=True)
            raise AddonError("Paket unvollständig.")
        old = addon_dir(aid) + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if os.path.exists(addon_dir(aid)):
            os.replace(addon_dir(aid), old)
        os.replace(new, addon_dir(aid))
        shutil.rmtree(old, ignore_errors=True)
    finally:
        for p in (part, os.path.join(root(), "_x")):
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.exists(p):
                os.remove(p)
    m = installed(aid)
    if not m:
        raise AddonError("Installation fehlgeschlagen.")
    return m


def remove(aid: str) -> None:
    d = addon_dir(aid)
    if os.path.exists(d):
        trash = d + ".del"
        shutil.rmtree(trash, ignore_errors=True)
        os.replace(d, trash)                             # erst umbenennen: schlägt fehl, solange OpenFOAM läuft
        shutil.rmtree(trash, ignore_errors=True)
