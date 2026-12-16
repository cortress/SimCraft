"""gmsh in einem eigenen Prozess (Issue 1).

gmsh kann an einzelnen CAD-Flächen mit einer Zugriffsverletzung abstürzen. Im Prozess der Oberfläche reißt das
SimCraft mit, und auch eine abgefangene Ausnahme lässt gmsh beschädigt zurück. Deshalb laufen die Flächen-
triangulierung der Vorschau und das Rechennetz in einem Hilfsprozess:

- Quellcode: ``python -m simcraft.gmsh_worker <auftrag.json>``
- EXE: ``SimCraft.exe --gmsh-worker <auftrag.json>`` (``simcraft_app.main`` springt vor Qt hierher)

Das Modell kommt als BREP aus dem Hauptprozess (``gmsh.write``); beim Wiedereinlesen bleiben die Flächennummern
gleich (geprüft über Fläche und Schwerpunkt jeder Fläche, ``signature``). Die EXE hat kein Konsolenfenster und keine
Standardausgabe, darum läuft der Austausch über Dateien im Auftragsordner:

- ``log.txt``     Fortschrittszeilen (Hilfsprozess schreibt, Hauptprozess liest mit)
- ``current.txt`` Fläche, die gerade trianguliert wird (zeigt nach einem Absturz die Schuldige)
- ``faces.pkl``   Ergebnis je Fläche als Pickle-Strom (bleibt bis zum Absturz lesbar)
- ``result.npz`` / ``result.json``
"""
from __future__ import annotations

import json
import math
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

CRASH_TEST_ENV = "SIMCRAFT_GMSH_CRASH"       # Test: "all" oder Flächennummern "3,7" -> Hilfsprozess stürzt ab
HANG_TEST_ENV = "SIMCRAFT_GMSH_HANG"         # Test: Flächennummern "5" -> Hilfsprozess hängt an dieser Fläche
_FLAGS = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
_CRASH_WORDS = ("access violation", "segmentation", "signal", "abort")


class WorkerCrash(RuntimeError):
    """Der Hilfsprozess ist abgestürzt, hing oder hat kein Ergebnis geliefert."""

    def __init__(self, msg, code=None, face=None, hung=False):
        super().__init__(msg)
        self.code, self.face, self.hung = code, face, hung


FACE_STALL = 60.0       # s: so lange darf eine einzelne Fläche der Vorschau dauern, dann gilt sie als hängend


# ============================================================================ Hauptprozess
def _command(task_path: str) -> tuple[list[str], dict]:
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        return [sys.executable, "--gmsh-worker", task_path], env
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    return [sys.executable, "-m", "simcraft.gmsh_worker", task_path], env


def _code_text(rc) -> str:
    if rc is None:
        return "?"
    u = rc & 0xFFFFFFFF
    known = {0xC0000005: "Zugriffsverletzung", 0xC00000FD: "Stapelüberlauf", 0xC0000409: "Pufferüberlauf",
             0xC0000017: "kein Speicher"}
    return f"0x{u:08X} ({known[u]})" if u in known else str(rc)


def run(task: dict, work: str, log=None, stop=None, timeout=None, stall=None) -> dict:
    """Startet einen Auftrag im Hilfsprozess und wartet. Absturz -> WorkerCrash (mit Fläche, falls bekannt).

    timeout: Sekunden für den ganzen Auftrag; stall: Sekunden, die eine Fläche (current.txt) höchstens dauern darf.
    Beides beendet den Hilfsprozess (gmsh hängt an manchen Flächen, ohne abzustürzen)."""
    os.makedirs(work, exist_ok=True)
    for f in ("log.txt", "current.txt", "faces.pkl", "result.json", "result.npz"):
        try:
            os.remove(os.path.join(work, f))
        except OSError:
            pass
    tp = os.path.join(work, "task.json")
    with open(tp, "w", encoding="utf-8") as fh:
        json.dump(task, fh)
    cmd, env = _command(tp)
    err = os.path.join(work, "stderr.txt")
    with open(err, "w", encoding="utf-8") as ferr:
        p = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=ferr, stderr=ferr,
                             creationflags=_FLAGS)
        logp, pos = os.path.join(work, "log.txt"), 0
        curp, t_start = os.path.join(work, "current.txt"), time.time()
        while True:
            rc = p.poll()
            if log and os.path.exists(logp):
                with open(logp, encoding="utf-8", errors="replace") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                    if chunk.endswith("\n") or rc is not None:   # nur ganze Zeilen weiterreichen
                        pos += len(chunk.encode("utf-8"))
                        for line in chunk.splitlines():
                            if line.strip():
                                log(line)
            if rc is not None:
                break
            if stop is not None and stop():
                p.kill()
                p.wait()
                raise WorkerCrash("Abgebrochen.")
            hung = timeout is not None and time.time() - t_start > timeout
            if stall is not None and not hung:
                try:
                    with open(curp, encoding="utf-8") as fh:
                        busy = fh.read().strip() not in ("", "0")
                    hung = busy and time.time() - os.path.getmtime(curp) > stall
                except (OSError, ValueError):
                    pass
            if hung:
                p.kill()
                p.wait()
                rc = None
                break
            time.sleep(0.1)
    res = os.path.join(work, "result.json")
    if rc == 0 and os.path.exists(res):
        with open(res, encoding="utf-8") as fh:
            out = json.load(fh)
        if out.get("error"):
            raise ValueError(out["error"])
        return out
    face = None                               # Flächen der Gruppe, an der gmsh abgestürzt ist / hängt
    try:
        with open(os.path.join(work, "current.txt"), encoding="utf-8") as fh:
            face = [int(x) for x in fh.read().split(",") if x.strip() not in ("", "0")] or None
    except (OSError, ValueError):
        pass
    try:
        with open(err, encoding="utf-8", errors="replace") as fh:
            tail = fh.read()[-600:].strip()
    except OSError:
        tail = ""
    if rc is None:
        raise WorkerCrash("gmsh hängt und wurde beendet.", None, face, hung=True)
    raise WorkerCrash(f"gmsh ist abgestürzt (Code {_code_text(rc)})." + (f"\n{tail}" if tail else ""), rc, face)


def read_faces(work: str) -> dict:
    """Bis zum Absturz geschriebene Flächen: {Fläche: (Punkte, Dreiecke)} oder {Fläche: None} (Fehler)."""
    out = {}
    try:
        with open(os.path.join(work, "faces.pkl"), "rb") as fh:
            while True:
                try:
                    tag, item = pickle.load(fh)
                except (EOFError, pickle.UnpicklingError, ValueError):
                    break
                out[tag] = item
    except OSError:
        pass
    return out


def signature() -> dict:
    """{"2"/"3": {Nummer: [Inhalt, Schwerpunkt x, y, z]}} aller Flächen und Körper des aktuellen Modells.

    gmsh nummeriert nach dem BREP-Umweg nicht immer gleich (Baugruppe mit 2746 Flächen: 479 Flächen anders); der
    Hilfsprozess ordnet seine Flächen und Körper darüber denen des Hauptprozesses zu (_match)."""
    import gmsh
    out = {}
    for dim in (2, 3):
        out[str(dim)] = {int(t): [gmsh.model.occ.getMass(dim, t), *gmsh.model.occ.getCenterOfMass(dim, t)]
                         for _, t in gmsh.model.getEntities(dim)}
    return out


def _match(parent: dict, child: dict, diag: float) -> dict[int, int]:
    """Nummer im Hauptprozess -> Nummer im Hilfsprozess über Schwerpunkt (Abstand ≤ 1e-6·Diagonale) und Inhalt
    (relativ ≤ 1e-6). Nicht eindeutig zuordenbare Einträge fehlen in der Rückgabe."""
    from scipy.spatial import cKDTree
    if not parent or not child:
        return {}
    ct = list(child)
    cv = np.array([child[t] for t in ct], dtype=float)
    tree = cKDTree(cv[:, 1:])
    tol = 1e-6 * max(diag, 1.0)
    out, used = {}, set()
    for pt, pv in parent.items():
        pv = np.asarray(pv, dtype=float)
        cand = [j for j in tree.query_ball_point(pv[1:], tol) if ct[j] not in used
                and abs(cv[j, 0] - pv[0]) <= 1e-6 * max(abs(pv[0]), 1e-12)]
        if len(cand) == 1:
            out[int(pt)] = int(ct[cand[0]])
            used.add(ct[cand[0]])
    return out


def _export(base) -> tuple[str, str]:
    """Modell des Hauptprozesses als BREP plus Signatur für den Hilfsprozess."""
    import gmsh
    brep, sig = os.path.join(base, "model.brep"), os.path.join(base, "sig.json")
    gmsh.write(brep)
    with open(sig, "w", encoding="utf-8") as fh:
        json.dump(signature(), fh)
    return brep, sig


def preview_size(geo) -> tuple[float, int, float, bool]:
    """Vorschau: größte und kleinste Elementgröße, Krümmungsauflösung, Größe vom Rand ins Innere übernehmen.

    Bis ~300 Flächen wie bisher (Diagonale/60, 12 je Vollkreis). Große Baugruppen (Issue 1) gröber: die Mindestgröße
    bremst die Krümmungsverfeinerung auf BSpline-Flächen (eine 914-mm²-Fläche bekam sonst 7203 Dreiecke), und ohne
    Übernahme der Randgröße bleibt eine Platte mit vielen Bohrungen innen grob (sonst 7000 Dreiecke je Platte).
    Einzelne große Teile (Gussteile, bis 20 Körper und 5000 Flächen) fein genug, dass Rundungen rund aussehen:
    Gussteil mit 3957 Flächen 300 000 statt 78 000 Dreiecke, wenige Sekunden mehr."""
    n = max(len(geo.faces), 1)
    if n <= 300:
        size = geo.diagonal / 60
        return size, 12, size / 60, True
    if n <= 5000 and len(geo.volumes) <= 20:
        return geo.diagonal / 60, 36, geo.diagonal / 1000, False
    k = min(math.sqrt(n / 300), 3.0)
    size = geo.diagonal / 60 * k
    return size, max(6, int(round(12 / k))), size / 20, False


def _workers(n_faces: int) -> int:
    if n_faces <= 300:
        return 1
    return max(1, min(4, (os.cpu_count() or 2) // 2))


BATCH = 64              # Flächen je gmsh-Aufruf; scheitert eine Gruppe, wird sie halbiert (bis zur Einzelfläche)


def preview(geo, log=None, stop=None) -> tuple[np.ndarray, dict]:
    """Vorschau-Triangulierung des geladenen CAD-Modells in Hilfsprozessen.

    Die Flächen werden in Gruppen zu BATCH trianguliert (große Modelle in bis zu 4 Hilfsprozessen parallel,
    Flächennetz je Prozess mit einem Thread, siehe geometry._init). Scheitert eine Gruppe, wird sie halbiert, bis die
    schuldige Fläche allein übrig bleibt; stürzt gmsh ab oder hängt (FACE_STALL), startet der Hilfsprozess neu und
    nimmt sich die Flächen dieser Gruppe einzeln vor. Nicht triangulierbare Flächen fehlen in der Ansicht und werden
    gemeldet (geo.note, geo.preview_missing). Rückgabe wie geometry.face_triangulation."""
    log = log or (lambda s: None)
    size, curv, size_min, extend = preview_size(geo)
    base = tempfile.mkdtemp(prefix="simcraft_gmsh_")
    try:
        brep, sig = _export(base)
        opts = {"brep": brep, "sig": sig, "size": size, "curvature": curv, "size_min": size_min,
                "extend": extend}
        got, bad = _preview_faces(base, opts, list(geo.faces), log, stop)
        hung = [f for f, why in bad.items() if why == "hängt"]
        src = _source(geo)
        if hung and src:                  # dieselbe Fläche aus der Originaldatei hängt meist nicht
            log(f"Vorschau: {len(hung)} Flächen aus der Originaldatei nachholen ...")
            work = os.path.join(base, "src")
            try:
                run(dict(opts, src=src, job="preview_faces", faces=hung, singles=hung), work, stop=stop,
                    stall=FACE_STALL)
            except (WorkerCrash, ValueError) as ex:
                if str(ex) == "Abgebrochen.":
                    raise
            for f, item in read_faces(work).items():
                if item is not None and not isinstance(item, str):
                    got[f] = item
                    del bad[f]
        return _merge(geo, got, bad, log)
    finally:
        shutil.rmtree(base, ignore_errors=True)


def _preview_faces(base, opts, faces, log, stop):
    """Gruppen von Flächen in mehreren Hilfsprozessen; Absturz/Hänger -> Gruppe einzeln wiederholen."""
    n = _workers(len(faces))
    step = -(-len(faces) // n)
    chunks = [faces[i:i + step] for i in range(0, len(faces), step)]   # zusammenhängend: Nachbarn teilen Kanten
    got, bad, lock = {}, {}, threading.Lock()
    t0, done, live = time.perf_counter(), [0], {}
    errors = []
    max_crashes = max(20, len(faces) // 10)

    def one(k, todo):
        restarts, singles = 0, []
        while todo:
            work = os.path.join(base, f"w{k}_{restarts}")
            task = dict(opts, job="preview_faces", faces=todo, singles=singles, batch=BATCH)
            crash = None

            def seen(line):                   # Fortschritt: der Hilfsprozess meldet "@ <fertige Flächen>"
                if line.startswith("@ "):
                    live[k] = int(line[2:])
            try:
                run(task, work, log=seen, stop=stop, stall=FACE_STALL)
            except WorkerCrash as ex:
                if str(ex) == "Abgebrochen.":
                    errors.append(ex)
                    return
                crash = ex
            except ValueError as ex:
                errors.append(ex)
                return
            part = read_faces(work)
            with lock:
                live[k] = 0
                for t, item in part.items():
                    if item is None or isinstance(item, str):
                        bad[t] = item or "Fehler"
                    else:
                        got[t] = item
                done[0] += len(part)
            todo = [f for f in todo if f not in part]
            if crash is None or not todo:
                return
            group = [f for f in (crash.face or []) if f in todo] or todo[:1]
            if len(group) > 1:                # Gruppe abgestürzt/hängt: ihre Flächen einzeln wiederholen
                singles = group
            else:                             # Einzelfläche: auslassen
                f = group[0]
                singles = []
                with lock:
                    bad[f] = "hängt" if crash.hung else "Absturz"
                    done[0] += 1
                    crashes = sum(1 for v in bad.values() if v in ("Absturz", "hängt"))
                if crashes > max_crashes:     # gmsh stürzt fast überall ab: aufgeben statt endlos neu starten
                    errors.append(WorkerCrash(f"gmsh ist an {crashes} Flächen abgestürzt oder hängen geblieben."))
                    return
                todo = [x for x in todo if x != f]
            restarts += 1

    threads = [threading.Thread(target=one, args=(k, c), daemon=True) for k, c in enumerate(chunks) if c]
    for th in threads:
        th.start()
    last = time.perf_counter()
    while any(th.is_alive() for th in threads):
        time.sleep(0.2)
        if time.perf_counter() - last > 2.0:
            last = time.perf_counter()
            n_done = done[0] + sum(live.values())
            log(f"Vorschau: {n_done} von {len(faces)} Flächen ({last - t0:.0f} s, {len(bad)} ausgelassen)")
    if errors:
        ex = errors[0]
        if isinstance(ex, ValueError) or str(ex) == "Abgebrochen.":
            raise ex
        raise ValueError(f"{ex} SimCraft läuft weiter, aber dieses Modell lässt sich so nicht darstellen. Bitte die "
                         "Datei im CAD prüfen (Flächen vereinfachen, neu als STEP exportieren).")
    return got, bad


def _merge(geo, got, bad, log):
    pts_list, ftris, off = [], {}, 0
    for t in sorted(got):
        p, tri = got[t]
        pts_list.append(p)
        ftris[t] = tri + off
        off += len(p)
    if not ftris:
        raise ValueError("gmsh konnte keine einzige Fläche des Modells triangulieren. Bitte die Datei im CAD prüfen "
                         "und neu als STEP exportieren.")
    pts = np.vstack(pts_list)
    missing = [f for f in geo.faces if f not in ftris]
    if missing:
        crashed = [f for f in missing if bad.get(f) in ("Absturz", "hängt")]
        shown = ", ".join(str(f) for f in missing[:20]) + (" …" if len(missing) > 20 else "")
        log(f"Vorschau: {len(missing)} von {len(geo.faces)} Flächen ließen sich nicht triangulieren "
            f"({len(crashed)} davon mit gmsh-Absturz oder Hänger) und fehlen in der Ansicht: {shown}")
        geo.note = (geo.note + "; " if geo.note else "") + \
            f"{len(missing)} Flächen ohne Vorschau (gmsh): {shown}"
        geo.preview_missing = list(missing)
    return pts, ftris


def _source(geo) -> str | None:
    """Originaldatei (STEP/IGES), falls noch vorhanden: gmsh bleibt an der BREP-Kopie mancher Gussteile hängen."""
    p = geo.path if geo.kind != "stl" else ""
    return os.path.abspath(p) if p and os.path.isfile(p) and p.lower().endswith((".step", ".stp", ".iges", ".igs")) \
        else None


def mesh(geo, size, curvature=12, log=None, stop=None):
    """Rechennetz (geometry.generate_mesh) im Hilfsprozess. Absturz -> WorkerCrash mit verständlicher Meldung."""
    from .geometry import Mesh
    base = tempfile.mkdtemp(prefix="simcraft_gmsh_")
    try:
        task = {"job": "mesh", "size": size, "curvature": curvature}
        if geo.kind == "stl":
            task["stl"] = geo.path
        else:
            task["brep"], task["sig"] = _export(base)
        work = os.path.join(base, "mesh")
        src = _source(geo)
        first = None
        try:
            info, limit, t0 = None, None, time.time()
            if src:
                # zuerst die Originaldatei: an der BREP-Kopie bleibt gmsh bei manchem Gussteil hängen
                try:
                    info = run(dict(task, src=src), work, log=log, stop=stop)
                except (WorkerCrash, ValueError) as ex:
                    if str(ex) == "Abgebrochen.":
                        raise
                    if log:
                        log("Netz aus der Originaldatei gescheitert, neuer Versuch mit der Kopie ...")
                    work = os.path.join(base, "mesh2")
                    limit = max(120.0, 2 * (time.time() - t0))
                    first = ex
            if info is None:                # Zeitlimit: dieselbe Kopie kann gmsh endlos beschäftigen
                try:
                    info = run(task, work, log=log, stop=stop, timeout=limit)
                except (WorkerCrash, ValueError) as ex:
                    if first is None or str(ex) == "Abgebrochen.":
                        raise
                    raise first from ex     # die Ursache an der Originaldatei nennen
        except WorkerCrash as ex:
            if str(ex) == "Abgebrochen.":
                raise
            hint = ""
            bad = getattr(geo, "preview_missing", None)
            if bad:
                hint = (f"\n\nSchon die Vorschau konnte {len(bad)} Flächen nicht triangulieren "
                        f"({', '.join(map(str, bad[:10]))}{' …' if len(bad) > 10 else ''}); "
                        "vermutlich scheitert das Netz an denselben Flächen.")
            raise ValueError(
                "Die Vernetzung ist in gmsh abgestürzt. SimCraft läuft weiter, das Modell ist unverändert."
                f"{hint}\n\nAbhilfe: andere Netzgröße versuchen, die betroffenen Körper einzeln rechnen oder die "
                f"Flächen im CAD vereinfachen (z. B. als STEP neu exportieren).\n\n{ex}") from ex
        except ValueError as ex:              # gmsh-Fehler ohne Absturz (z. B. "HXT 3D mesh failed")
            if "zuordnen" in str(ex):
                raise
            raise ValueError(
                "Das Netz ließ sich nicht erzeugen. Häufige Ursachen: winzige oder fehlerhafte Flächen (Gussteile), bei "
                "Baugruppen sich überschneidende Körper. Abhilfe: gröbere oder andere Netzgröße versuchen, kleine "
                "Verrundungen im CAD unterdrücken, Überschneidungen beseitigen oder die Körper einzeln rechnen."
                f"\n\ngmsh: {ex}") from ex
        with np.load(os.path.join(work, "result.npz")) as d:
            face_tris = {int(f): d[f"f{f}"] for f in info["faces"]}
            nodes, tets, tet_volume = d["nodes"], d["tets"], d["tet_volume"]
        face_vols = {int(k): v for k, v in info["face_vols"].items()}
        return Mesh(nodes, tets, tet_volume, face_tris, info["volumes"], info["faces_all"], face_vols)
    finally:
        shutil.rmtree(base, ignore_errors=True)


# ============================================================================ Hilfsprozess
class _Out:
    def __init__(self, work):
        self.work = work
        self.log_f = open(os.path.join(work, "log.txt"), "a", encoding="utf-8")

    def log(self, s):
        self.log_f.write(str(s).replace("\n", " ") + "\n")
        self.log_f.flush()

    def current(self, tag):
        with open(os.path.join(self.work, "current.txt"), "w", encoding="utf-8") as fh:
            fh.write(str(tag))

    def result(self, info, **arrays):
        if arrays:
            np.savez(os.path.join(self.work, "result.npz"), **arrays)
        tmp = os.path.join(self.work, "result.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(info, fh)
        os.replace(tmp, os.path.join(self.work, "result.json"))


def _crash_faces() -> set | str:
    v = os.environ.get(CRASH_TEST_ENV, "").strip()
    if v == "all":
        return "all"
    return {int(x) for x in v.split(",") if x.strip().isdigit()}


def _crash():
    import faulthandler
    faulthandler.disable()
    faulthandler._read_null()    # echte Zugriffsverletzung (0xC0000005) wie in gmsh (Test)


_P2C: dict[int, dict[int, int]] = {}      # Hilfsprozess: Hauptprozess-Nummer -> eigene Nummer, je Dimension
_C2P: dict[int, dict[int, int]] = {}


def _load(task):
    import gmsh
    from . import geometry
    geometry._init()
    if task.get("threads"):
        gmsh.option.setNumber("General.NumThreads", int(task["threads"]))
    if task.get("src"):
        geometry.load_cad(task["src"])
    else:
        gmsh.model.occ.importShapes(task["brep"], highestDimOnly=True)
        gmsh.model.occ.synchronize()
    with open(task["sig"], encoding="utf-8") as fh:
        parent = json.load(fh)
    own = signature()
    x0, y0, z0, x1, y1, z1 = gmsh.model.getBoundingBox(-1, -1)
    diag = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2)
    for dim in (2, 3):
        m = _match({int(k): v for k, v in parent[str(dim)].items()}, own[str(dim)], diag)
        _P2C[dim] = m
        _C2P[dim] = {c: p for p, c in m.items()}


def _all_nodes():
    """Alle Knoten des aktuellen Netzes: (Nummer -> Zeile, Koordinaten). Die Knoten einer Fläche allein
    (getNodes mit includeBoundary) reichen nicht: Nähte/Punkte auf Zylindern fehlen dort (KeyError)."""
    import gmsh
    from .geometry import _lookup
    tags, coords, _ = gmsh.model.mesh.getNodes()
    return _lookup(tags), np.asarray(coords, dtype=float).reshape(-1, 3)


def _triangles(c, nodes):
    """Dreiecke einer Fläche (Nummer im Hilfsprozess) als (Punkte, Indizes) oder None."""
    import gmsh
    types, _, enodes = gmsh.model.mesh.getElements(2, c)
    tri = [np.asarray(en, dtype=np.int64) for t, en in zip(types, enodes) if t == 2]
    if not tri or not tri[0].size:
        return None
    lut, coords = nodes
    rows = lut[tri[0]].reshape(-1, 3)
    used, inv = np.unique(rows, return_inverse=True)
    return coords[used], inv.reshape(-1, 3)


def _area(item) -> float:
    p = item[0][item[1]]
    return 0.5 * float(np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1).sum())


def _patched(c, total):
    """Nicht vernetzbare Fläche aus ihrem Rand schließen, damit in der Ansicht kein Loch bleibt; None = geht nicht."""
    from . import mesh_repair
    try:
        return _triangles(c, _all_nodes()) if mesh_repair._patch_face(c, total) else None
    except Exception:  # noqa: BLE001
        return None


def _job_preview_faces(task, out):
    """Flächen in Gruppen triangulieren; scheitert eine Gruppe, halbieren. Ergebnis je Fläche in faces.pkl."""
    import gmsh
    task = dict(task, threads=1)
    _load(task)
    crash = _crash_faces()
    hang = {x for x in os.environ.get(HANG_TEST_ENV, "").split(",") if x}
    gmsh.option.setNumber("Mesh.MeshSizeMax", task["size"])
    gmsh.option.setNumber("Mesh.MeshSizeMin", task.get("size_min", 0.0))
    gmsh.option.setNumber("Mesh.ElementOrder", 1)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", task["curvature"])
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 1 if task.get("extend", True) else 0)
    gmsh.option.setNumber("Mesh.MeshOnlyVisible", 1)
    gmsh.model.setVisibility(gmsh.model.getEntities(), 0, recursive=True)
    singles = [f for f in task.get("singles", []) if f in set(task["faces"])]
    rest = [f for f in task["faces"] if f not in set(singles)]
    b = max(1, int(task.get("batch", 1)))
    stack = [rest[i:i + b] for i in range(0, len(rest), b)][::-1] + [[f] for f in singles][::-1]
    n_done = 0
    retry = set()                              # mit MeshAdapt wiederholte Flächen
    cad = {c: gmsh.model.occ.getMass(2, c) for c in (_P2C[2].get(f) for f in task["faces"]) if c is not None}
    total = sum(gmsh.model.occ.getMass(2, t) for _, t in gmsh.model.getEntities(2))
    with open(os.path.join(out.work, "faces.pkl"), "ab") as fh:
        def put(f, item):
            pickle.dump((f, item), fh)
            fh.flush()

        while stack:
            group = stack.pop()                      # Nummern des Hauptprozesses
            out.log(f"@ {n_done}")
            out.current(",".join(map(str, group)))
            if crash == "all" or any(f in crash for f in group):
                _crash()
            if any(str(f) in hang for f in group):
                time.sleep(3600)
            own = {f: _P2C[2].get(f) for f in group}
            for f in [f for f, c in own.items() if c is None]:
                put(f, "nicht zuordenbar")
                n_done += 1
            vis = [(2, c) for c in own.values() if c is not None]
            if not vis:
                continue
            gmsh.model.setVisibility(vis, 1, recursive=True)
            err, fatal = None, False
            try:
                gmsh.model.mesh.generate(2)
            except Exception as ex:  # noqa: BLE001
                err = str(ex)[:200] or "Fehler"
                fatal = any(w in err.lower() for w in _CRASH_WORDS)
            if err is None:
                nodes = _all_nodes()
                for f, c in own.items():
                    if c is None:
                        continue
                    item = _triangles(c, nodes)
                    if item is None and len(group) > 1:
                        stack.append([f])                # leer in der Gruppe: einzeln nochmal
                        continue
                    if item is not None and f not in retry and _area(item) > 1.05 * cad[c] + 1e-6 * total:
                        # auf der falschen Seite des Randes gefüllt (siehe mesh_repair._fix_wrong_faces)
                        retry.add(f)
                        gmsh.model.mesh.setAlgorithm(2, c, 1)
                        stack.append([f])
                        continue
                    if item is None:
                        item = _patched(c, total)
                    put(f, item if item is not None else "leer")
                    n_done += 1
            patch = _patched(vis[0][1], total) if err is not None and not fatal and len(vis) == 1 else None
            gmsh.model.setVisibility(vis, 0, recursive=True)
            gmsh.model.mesh.clear()
            if fatal:                 # gmsh nach abgefangener Zugriffsverletzung nicht weiterverwenden
                os._exit(3)           # current.txt nennt die Gruppe -> Hauptprozess wiederholt sie einzeln
            if err is not None:
                ok = [f for f, c in own.items() if c is not None]
                if len(ok) > 1:                          # halbieren und beide Hälften erneut versuchen
                    h = len(ok) // 2
                    stack += [ok[h:], ok[:h]]
                else:
                    put(ok[0], patch if patch is not None else err)
                    n_done += 1
    out.current(0)
    out.result({"ok": True})


def _job_mesh(task, out):
    import gmsh
    from . import geometry
    if task.get("stl"):
        geometry.load_cad(task["stl"])
    else:
        _load(task)
    if _crash_faces():
        _crash()
    m = geometry.generate_mesh(task["size"], curvature=task["curvature"], progress=out.log)
    if task.get("stl"):                       # STL: gleiche Datei, gleiche Nummern
        fm = vm = lambda t: int(t)
    else:                                     # BREP: auf die Nummern des Hauptprozesses umschreiben
        lost_f = [t for t in m.faces if t not in _C2P[2]]
        lost_v = [t for t in m.volumes if t not in _C2P[3]]
        if lost_f or lost_v:
            raise ValueError(f"{len(lost_f)} Flächen und {len(lost_v)} Körper ließen sich im Hilfsprozess nicht "
                             "zuordnen.")
        fm, vm = (lambda t: _C2P[2][int(t)]), (lambda t: _C2P[3][int(t)])
    tv = m.tet_volume.copy()
    for v in m.volumes:
        tv[m.tet_volume == v] = vm(v)
    arrays = {"nodes": m.nodes, "tets": m.tets, "tet_volume": tv,
              **{f"f{fm(f)}": t for f, t in m.face_tris.items()}}
    info = {"faces": [fm(f) for f in m.face_tris], "volumes": [vm(v) for v in m.volumes],
            "faces_all": [fm(f) for f in m.faces],
            "face_vols": {str(fm(k)): [vm(x) for x in v] for k, v in m.face_vols.items()}}
    out.result(info, **arrays)


JOBS = {"preview_faces": _job_preview_faces, "mesh": _job_mesh}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    task_path = argv[-1]
    with open(task_path, encoding="utf-8") as fh:
        task = json.load(fh)
    out = _Out(os.path.dirname(os.path.abspath(task_path)))
    try:
        JOBS[task["job"]](task, out)
    except Exception as ex:  # noqa: BLE001  -> normale Fehler als Meldung zurück, kein Absturz
        out.result({"error": f"{type(ex).__name__}: {ex}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
