"""Baut das Zusatzpaket „OpenFOAM“ aus dem offiziellen Windows-Installer von openfoam.com.

Der Installer wird NICHT ausgeführt: Das NSIS-Archiv wird gelesen, daraus msys64.7z entpackt (py7zr) und nur das
Nötige übernommen – die gebrauchten Programme, ihre DLLs (Abhängigkeiten aus den PE-Importtabellen plus die zur
Laufzeit geladenen Bibliotheken) und OpenFOAMs etc-Ordner. libPstream wird gegen die MPI-freie Fassung getauscht
(MS-MPI bräuchte eine Installation mit Administratorrechten; SimCraft rechnet mit einem Prozess).

Ergebnis:
  addons\\openfoam\\                                  installiert für den Quellcode-Start (wie nach dem Download)
  dist\\addons\\SimCraft-Addon-OpenFOAM-<ver>-win64.zip  zum Hochladen als Release-Asset (build\\release_addon.ps1)

Aufruf (einmalig: ..\\_tools\\python\\python.exe -m pip install py7zr, nur für dieses Skript):
  _tools\\python\\python.exe build\\make_addon_openfoam.py <OpenFOAM-v2606-windows-mingw.exe>
Download des Installers: https://dl.openfoam.com/source/v2606/ (verweist auf SourceForge).
"""
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from simcraft import addons  # noqa: E402

OF_VER = "v2606"
TYPE = "win64MingwDPInt32Opt"
PRE = f"msys64/home/ofuser/OpenFOAM/OpenFOAM-{OF_VER}/"
EXES = ("simpleFoam", "gmshToFoam", "polyDualMesh", "checkMesh", "foamToVTK", "postProcess", "foamDictionary")
# zur Laufzeit per Name geladen (controlDict libs, Function Objects, Turbulenz)
RUNTIME = ("libforces.dll", "libfieldFunctionObjects.dll", "libutilityFunctionObjects.dll",
           "libincompressibleTurbulenceModels.dll", "libturbulenceModels.dll", "libincompressibleTransportModels.dll",
           "libfvOptions.dll", "libfiniteVolume.dll", "libmeshTools.dll", "libsampling.dll", "libconversion.dll",
           "libfileFormats.dll", "libsurfMesh.dll", "libdynamicMesh.dll", "liblagrangian.dll", "libgenericPatchFields.dll",
           "libscotchDecomp.dll", "libmetisDecomp.dll", "libdecompose.dll", "libdistributed.dll",
           "libextrude2DMesh.dll", "libblockMesh.dll", "libsnappyHexMesh.dll", "libdummyThirdParty.dll")


def nsis_file(inst: bytes, name: str) -> bytes:
    """Datei `name` aus einem NSIS-3-Installer (nicht solide, zlib) – ohne ihn auszuführen."""
    i = inst.find(b"\xef\xbe\xad\xdeNullsoftInst") - 4
    base = i + 28

    def block(off):
        n, = struct.unpack_from("<I", inst, off)
        raw = inst[off + 4: off + 4 + (n & 0x7fffffff)]
        return zlib.decompressobj(-15).decompress(raw) if n & 0x80000000 else raw
    h = block(base)
    data_base = base + 4 + (struct.unpack_from("<I", inst, base)[0] & 0x7fffffff)
    blocks = [struct.unpack_from("<II", h, 4 + 8 * k) for k in range(8)]
    ent_off, ent_n = blocks[2]
    str_off = blocks[3][0]

    def s(off):
        p, out = str_off + 2 * off, []
        while True:
            c, = struct.unpack_from("<H", h, p)
            p += 2
            if c == 0:
                return "".join(out)
            if c in (1, 2, 3, 4):
                p += 2
                out.append("$")
            else:
                out.append(chr(c))
    for k in range(ent_n):
        e = struct.unpack_from("<7I", h, ent_off + 28 * k)
        if e[0] == 20 and s(e[2]) == name:                 # EW_EXTRACTFILE
            return block(data_base + e[3])
    raise SystemExit(f"{name} nicht im Installer gefunden")


def pe_imports(path: str) -> list[str]:
    d = open(path, "rb").read()
    pe, = struct.unpack_from("<I", d, 0x3C)
    nsec, = struct.unpack_from("<H", d, pe + 6)
    opt = pe + 24
    magic, = struct.unpack_from("<H", d, opt)
    dd = opt + (112 if magic == 0x20B else 96)
    rva, size = struct.unpack_from("<II", d, dd + 8)
    secs = []
    sh = opt + struct.unpack_from("<H", d, pe + 20)[0]
    for k in range(nsec):
        vsize, vaddr, rsize, raddr = struct.unpack_from("<IIII", d, sh + 40 * k + 8)
        secs.append((vaddr, max(vsize, rsize), raddr))

    def off(r):
        for va, sz, ra in secs:
            if va <= r < va + sz:
                return r - va + ra
        return None
    out, o = [], off(rva)
    while o is not None:
        name_rva = struct.unpack_from("<5I", d, o)[3]
        if name_rva == 0:
            break
        no = off(name_rva)
        out.append(d[no:d.index(b"\0", no)].decode("ascii", "replace"))
        o += 20
    return out


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    import py7zr
    inst = open(sys.argv[1], "rb").read()
    tmp = tempfile.mkdtemp(prefix="of_addon_")
    try:
        z7 = os.path.join(tmp, "msys64.7z")
        open(z7, "wb").write(nsis_file(inst, "msys64.7z"))
        with py7zr.SevenZipFile(z7) as z:
            names = [f.filename.replace("\\", "/") for f in z.files]
            sel = [n for n in names if n.startswith(PRE) and n[len(PRE):].split("/")[0] in
                   ("platforms", "etc", "LICENSE.md", "README.md", "COPYING")]
            z.extract(tmp, targets=sel)
        src = os.path.join(tmp, *PRE.split("/"))
        sbin = os.path.join(src, "platforms", TYPE, "bin")
        have = {f.lower(): f for f in os.listdir(sbin)}
        need, todo = set(), [f"{e}.exe" for e in EXES] + [r for r in RUNTIME if r.lower() in have]
        while todo:
            f = todo.pop()
            if f.lower() in need or f.lower() not in have:
                continue
            need.add(f.lower())
            todo += [m for m in pe_imports(os.path.join(sbin, have[f.lower()])) if m.lower() in have]
        dst = addons.addon_dir("openfoam")
        shutil.rmtree(dst, ignore_errors=True)
        os.makedirs(os.path.join(dst, "bin"))
        for f in sorted(need):
            shutil.copy2(os.path.join(sbin, have[f]), os.path.join(dst, "bin", have[f]))
        shutil.copy2(os.path.join(sbin, "libPstream.dll-dummy"), os.path.join(dst, "bin", "libPstream.dll"))
        shutil.copytree(os.path.join(src, "etc"), os.path.join(dst, "etc"))
        for f in ("LICENSE.md", "README.md", "COPYING"):
            if os.path.exists(os.path.join(src, f)):
                shutil.copy2(os.path.join(src, f), os.path.join(dst, f))
        spec = addons.CATALOG["openfoam"]
        with open(os.path.join(dst, "SOURCE.txt"), "w", encoding="utf-8") as f:
            f.write(f"OpenFOAM {OF_VER} (ESI-OpenCFD, www.openfoam.com) – GNU GPL v3.\n"
                    f"Unveränderte Programme aus dem offiziellen Windows-Paket OpenFOAM-{OF_VER}-windows-mingw.exe\n"
                    "(MinGW-Cross-Build). Getauscht: libPstream.dll durch die mitgelieferte MPI-freie Fassung\n"
                    "(libPstream.dll-dummy). Nur eine Auswahl der Programme und Bibliotheken ist enthalten.\n\n"
                    f"Quellcode: https://dl.openfoam.com/source/{OF_VER}/OpenFOAM-{OF_VER}.tgz\n"
                    "           https://develop.openfoam.com/Development/openfoam\n"
                    "Laufzeitbibliotheken: GCC (libgcc_s_seh-1, libstdc++-6: GPL v3 mit GCC Runtime Library\n"
                    "Exception), mingw-w64 winpthreads (libwinpthread-1: MIT/BSD), zlib (libz: zlib-Lizenz),\n"
                    "Scotch (libscotch: CeCILL-C), METIS (in libmetisDecomp: Apache 2.0).\n"
                    "Lizenztext GPL v3: COPYING. Gebaut von SimCraft (build/make_addon_openfoam.py).\n\n"
                    f"English: OpenFOAM {OF_VER} (ESI-OpenCFD) under the GNU GPL v3 (see COPYING). Unmodified binaries\n"
                    f"from the official Windows package OpenFOAM-{OF_VER}-windows-mingw.exe; only a subset is included and\n"
                    "libPstream.dll is replaced by the serial variant shipped in the same package. Corresponding source:\n"
                    f"https://dl.openfoam.com/source/{OF_VER}/OpenFOAM-{OF_VER}.tgz. Runtime libraries: GCC (GPL v3 with\n"
                    "GCC Runtime Library Exception), winpthreads (MIT/BSD), zlib, Scotch (CeCILL-C), METIS (Apache 2.0).\n")
        shutil.copy2(os.path.join(ROOT, "LICENSE"), os.path.join(dst, "COPYING"))
        with open(os.path.join(dst, "addon.json"), "w", encoding="utf-8") as f:
            json.dump({"id": "openfoam", "version": spec["version"], "openfoam": OF_VER, "files": len(need)}, f)
        size = sum(os.path.getsize(os.path.join(r, n)) for r, _, fs in os.walk(dst) for n in fs)
        print(f"installiert: {dst} ({len(need)} Programme/DLLs, {size / 1e6:.0f} MB)")
        out = os.path.join(ROOT, "dist", "addons")
        os.makedirs(out, exist_ok=True)
        zp = os.path.join(out, spec["asset"])
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for r, _, fs in os.walk(dst):
                for n in fs:
                    p = os.path.join(r, n)
                    zf.write(p, os.path.join("openfoam", os.path.relpath(p, dst)))
        h = hashlib.sha256(open(zp, "rb").read()).hexdigest()
        print(f"Paket: {zp} ({os.path.getsize(zp) / 1e6:.0f} MB, SHA-256 {h})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
