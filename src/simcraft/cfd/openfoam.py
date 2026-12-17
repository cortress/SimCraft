"""Second flow solver: OpenFOAM (simpleFoam) as an add-on (addons.py, folder addons\\openfoam).

What for: nozzles and sprinklers discharging into open space. SU2 has no pressure boundary with backflow; at the
large ambient region the pressure outlet diverges there and the far field does not converge (docs/cfd/NOZZLES.md).
OpenFOAM has `totalPressure` + `pressureInletOutletVelocity` for this, and `flowRateInletVelocity` prescribes the
flow rate exactly (no control needed). Feasibility and accuracy: docs/cfd/OPENFOAM.md.

Procedure (in the folder `solve` next to the mesh, as with SU2):
1. SimCraft mesh (mesh.su2: tetrahedra, prisms, pyramids) -> gmsh MSH 2.2 -> gmshToFoam.
2. polyDualMesh: polyhedra around every mesh node (like SU2's control volumes). On pure tetrahedra OpenFOAM is
   otherwise ~18 % off in wall friction (pipe), with polyhedra ~1 %. If checkMesh reports errors afterwards
   (squeezed wall layers), SimCraft computes on the original mesh.
3. simpleFoam in two stages: robust start with upwind (1st order), then linearUpwind (2nd order) from the
   start solution. If stage 2 diverges, the result of stage 1 applies (with a note).
4. Store the result in SU2 form (restart.csv with nodal values in mesh-node order, history.csv), so that
   evaluation (run.evaluate), fields and display stay unchanged. Flow rates exactly from the fluxes (phi).

OpenFOAM computes with one process here (without MPI). Programs without windows; pressures in OpenFOAM are
kinematic (p/ρ).
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import time

import numpy as np

from .. import addons
from ..i18n import grp
from ..model import FLUID
from . import su2

AID = "openfoam"
SU2_TO_MSH = {10: (4, 4), 13: (6, 6), 14: (7, 5), 12: (5, 8), 5: (2, 3), 9: (3, 4)}   # su2 -> (msh type, nodes)
STAGE1 = 300                         # iterations of the robust start (upwind)
INTENSITY = 0.05                     # turbulence intensity at the inlet


class OpenFOAMError(RuntimeError):
    pass


def available() -> bool:
    return addons.installed(AID) is not None


def wanted(study) -> bool:
    """Does this study compute with OpenFOAM? (setting "Solver"; automatic for discharge into open space, if installed)"""
    fs = study.flow
    s = getattr(fs, "solver", "auto")
    if study.kind != FLUID:                              # external flow: only SU2 is set up
        return False
    return s == "openfoam" or (s == "auto" and fs.free_outlet and available())


def _bin() -> str:
    return os.path.join(addons.addon_dir(AID), "bin")


def _env() -> dict:
    d = addons.addon_dir(AID)
    e = dict(os.environ)
    e.update(WM_PROJECT="OpenFOAM", WM_PROJECT_VERSION="v2606", WM_PROJECT_DIR=d, FOAM_SIGFPE="1",
             FOAM_SETTINGS="", HOME=d)
    e["PATH"] = _bin() + os.pathsep + e.get("PATH", "")
    return e


_FLAGS = 0x08000000 | 0x00004000                     # CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS


def _run(case, prog, *args, log_name=None, on_line=None, stop=None) -> int:
    """Start an OpenFOAM program in the case. Output to log.<prog>; on_line per line; stop() -> end cleanly."""
    exe = os.path.join(_bin(), prog + ".exe")
    if not os.path.exists(exe):
        raise OpenFOAMError(f"{prog}.exe fehlt im Zusatzpaket OpenFOAM – bitte neu installieren (Einstellungen).")
    lf = os.path.join(case, log_name or f"log.{prog}")
    with open(lf, "w", encoding="utf-8", errors="replace") as f:
        pr = subprocess.Popen([exe, *args, "-case", case], env=_env(), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, creationflags=_FLAGS, text=True, cwd=case, encoding="utf-8",
                              errors="replace", bufsize=1)
        asked = 0.0
        for line in pr.stdout:
            f.write(line)
            if on_line:
                on_line(line)
            if stop and not asked and stop():
                asked = time.time()
                _set(case, "system/controlDict", "stopAt", "writeNow")     # clean: write the current state
            if asked and time.time() - asked > 60:
                pr.kill()
        return pr.wait()


def _set(case, rel, key, value):
    p = os.path.join(case, rel)
    s = open(p, encoding="utf-8").read()
    s = re.sub(rf"(\n\s*{key}\s+)[^;]*;", rf"\g<1>{value};", s, count=1)
    open(p, "w", encoding="utf-8", newline="\n").write(s)


# ------------------------------------------------------------------ mesh
def write_msh(su2_path: str, msh_path: str) -> tuple[int, list[str]]:
    """SU2 mesh -> gmsh MSH 2.2 (ASCII). Markers become physical groups. Returns (node count, markers)."""
    elems, nodes, markers = [], [], []
    with open(su2_path, encoding="ascii") as f:
        line = f.readline()
        while line:
            s = line.strip()
            if s.startswith("NELEM="):
                for _ in range(int(s.split("=")[1])):
                    v = f.readline().split()
                    t = int(v[0])
                    c = [int(a) + 1 for a in v[1:1 + SU2_TO_MSH[t][1]]]
                    if t == 13:                          # VTK wedge -> gmsh prism (reversed winding)
                        c = [c[0], c[2], c[1], c[3], c[5], c[4]]
                    elems.append((t, c))
            elif s.startswith("NPOIN="):
                for _ in range(int(s.split("=")[1].split()[0])):
                    nodes.append(f.readline().split()[:3])
            elif s.startswith("MARKER_TAG="):
                name = s.split("=")[1].strip()
                m = []
                for _ in range(int(f.readline().split("=")[1])):
                    v = f.readline().split()
                    t = int(v[0])
                    m.append((t, [int(a) + 1 for a in v[1:1 + SU2_TO_MSH[t][1]]]))
                markers.append((name, m))
            line = f.readline()
    with open(msh_path, "w", encoding="ascii", newline="\n") as o:
        o.write("$MeshFormat\n2.2 0 8\n$EndMeshFormat\n$PhysicalNames\n%d\n" % (len(markers) + 1))
        for i, (name, _) in enumerate(markers):
            o.write(f'2 {i + 1} "{name}"\n')
        o.write(f'3 {len(markers) + 1} "fluid"\n$EndPhysicalNames\n$Nodes\n{len(nodes)}\n')
        o.writelines(f"{i + 1} {v[0]} {v[1]} {v[2]}\n" for i, v in enumerate(nodes))
        o.write(f"$EndNodes\n$Elements\n{len(elems) + sum(len(m) for _, m in markers)}\n")
        k = 1
        for i, (_, m) in enumerate(markers):
            for t, c in m:
                o.write(f"{k} {SU2_TO_MSH[t][0]} 2 {i + 1} {i + 1} {' '.join(map(str, c))}\n")
                k += 1
        vid = len(markers) + 1
        for t, c in elems:
            o.write(f"{k} {SU2_TO_MSH[t][0]} 2 {vid} {vid} {' '.join(map(str, c))}\n")
            k += 1
        o.write("$EndElements\n")
    return len(nodes), [n for n, _ in markers]


def _patch_kind(g: str) -> str:
    if g.startswith("inlet") or g.startswith("outlet"):
        return "patch"
    if g == "far" or g.startswith("symmetry_"):
        return "symmetry"
    if g.startswith("slip_wall_"):
        return "patch"
    return "wall"


def _set_patch_types(case, names):
    p = os.path.join(case, "constant", "polyMesh", "boundary")
    s = open(p, encoding="utf-8").read()
    for g in names:
        typ = _patch_kind(g)
        s = re.sub(r"(\n\s*%s\s*\{[^}]*?type\s+)\w+;" % re.escape(g), rf"\g<1>{typ};", s, count=1)
        if typ != "patch":
            s = re.sub(r"(\n\s*%s\s*\{[^}]*?)physicalType\s+\w+;\s*" % re.escape(g), r"\1", s, count=1)
    open(p, "w", encoding="utf-8", newline="\n").write(s)


def _mesh_ok(case) -> tuple[bool, str]:
    t = open(os.path.join(case, "log.checkMesh"), encoding="utf-8", errors="replace").read()
    bad = [k for k in ("negative cell volume", "incorrectly oriented", "Open cells", "Zero or negative")
           if k in t]
    return not bad, t


# ------------------------------------------------------------------ case
HEAD = "FoamFile\n{\n    version 2.0;\n    format ascii;\n    class %s;\n    object %s;\n}\n"


def _write(case, rel, body, cls="dictionary"):
    p = os.path.join(case, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(HEAD % (cls, os.path.basename(rel)) + body)


def _schemes(order2: bool, turb: bool = True, dual: bool = False) -> str:
    """Stage 1 robust (upwind, limited gradients), stage 2 accurate. Laminar on polyhedra without limiter:
    pipe Re 50 coarse 1 %, with cellLimited/limited 0.5 on the other hand 5 % too much pressure loss."""
    u = "bounded Gauss linearUpwind grad(U)" if order2 else "bounded Gauss upwind"
    lim = order2 and turb or not order2
    g = ("default Gauss linear; grad(U) cellLimited Gauss linear 1;" if lim else "default Gauss linear;") if order2 \
        else "default cellLimited Gauss linear 1;"
    sn = "corrected" if order2 and dual else "limited corrected 0.5"
    return f"""
ddtSchemes {{ default steadyState; }}
gradSchemes {{ {g} }}
divSchemes {{ default none; div(phi,U) {u}; div(phi,k) bounded Gauss upwind; div(phi,omega) bounded Gauss upwind;
             div((nuEff*dev2(T(grad(U))))) Gauss linear; }}
laplacianSchemes {{ default Gauss linear {sn}; }}
interpolationSchemes {{ default linear; }}
snGradSchemes {{ default {sn}; }}
wallDist {{ method meshWave; }}
"""


def _fv_solution(turb: bool, stage2: bool) -> str:
    """Stage 1 without convergence criterion (runs to the end of the stage, otherwise the inaccurate upwind solution
    already "converges"), stage 2 with. Turbulent more strongly damped (sprinkler: 0.7/0.3 diverged, 0.5/0.2 did not)."""
    ru, rp = (0.5, 0.2) if turb else ((0.9, 1.0) if stage2 else (0.7, 0.3))
    simplec = "yes" if stage2 and not turb else "no"   # SIMPLEC: laminar faster, without pressure under-relaxation
    res = ("p 1e-5; U 1e-6; \"(k|omega)\" 1e-5;" if turb else "p 1e-6; U 1e-7;") if stage2 else ""
    return f"""
solvers
{{
    p {{ solver GAMG; smoother GaussSeidel; tolerance 1e-9; relTol 0.05; maxIter 200; }}
    "(U|k|omega)" {{ solver smoothSolver; smoother symGaussSeidel; tolerance 1e-10; relTol 0.1; maxIter 50; }}
}}
SIMPLE {{ nNonOrthogonalCorrectors {2 if turb else 1}; consistent {simplec}; residualControl {{ {res} }} }}
relaxationFactors {{ equations {{ U {ru}; k {ru}; omega {ru}; }} fields {{ p {rp}; }} }}
"""


def setup(case: str, study, dom, fmesh, cfg: dict, targets: dict, info: dict, names: list[str]) -> dict:
    """Boundary conditions, material properties, solver and output settings. Returns: inlets {marker: Q [m³/s]}."""
    from .run import _inward_normal
    fl = study.flow.fluid
    rho, nu = fl.rho, fl.mu / fl.rho
    turb = info["turbulent"]
    view = np.load(os.path.join(os.path.dirname(fmesh.su2), "mesh_view.npz"))
    inl = cfg.get("MARKER_INLET", ())
    v_in = {inl[i]: float(inl[i + 2]) for i in range(0, len(inl), 6)}
    out_p = cfg.get("MARKER_OUTLET", ())
    p_out = {out_p[i]: float(out_p[i + 1]) for i in range(0, len(out_p), 2)}
    U_bc, p_bc, k_bc, w_bc, nut_bc, flows = [], [], [], [], [], {}
    k_in = 1.5 * (INTENSITY * max(info["U"], 1e-9)) ** 2
    for g in names:
        kind = _patch_kind(g)
        if g.startswith("inlet"):
            _, A = _inward_normal(view, g)
            q = targets.get(g, v_in.get(g, 0.0) * A)
            flows[g] = q
            dh = math.sqrt(4 * A / math.pi) if A > 0 else 0.01
            U_bc.append(f"{g} {{ type flowRateInletVelocity; volumetricFlowRate {q:.10g}; value uniform (0 0 0); }}")
            p_bc.append(f"{g} {{ type zeroGradient; }}")
            k_bc.append(f"{g} {{ type turbulentIntensityKineticEnergyInlet; intensity {INTENSITY}; value uniform {k_in:.4g}; }}")
            w_bc.append(f"{g} {{ type turbulentMixingLengthFrequencyInlet; mixingLength {0.07 * dh:.4g}; value uniform 1; }}")
            nut_bc.append(f"{g} {{ type calculated; value uniform 0; }}")
        elif g.startswith("outlet"):
            p0 = p_out.get(g, 0.0) / rho
            if g == "outlet_free":                       # ambient: backflow with total pressure p0
                p_bc.append(f"{g} {{ type totalPressure; p0 uniform {p0:.6g}; value uniform {p0:.6g}; }}")
            else:
                p_bc.append(f"{g} {{ type fixedValue; value uniform {p0:.6g}; }}")
            U_bc.append(f"{g} {{ type pressureInletOutletVelocity; value uniform (0 0 0); }}")
            k_bc.append(f"{g} {{ type inletOutlet; inletValue uniform {k_in * 1e-2:.3g}; value uniform {k_in:.3g}; }}")
            w_bc.append(f"{g} {{ type inletOutlet; inletValue uniform 1; value uniform 1; }}")
            nut_bc.append(f"{g} {{ type calculated; value uniform 0; }}")
        elif kind == "symmetry":
            for lst in (U_bc, p_bc, k_bc, w_bc, nut_bc):
                lst.append(f"{g} {{ type symmetry; }}")
        elif g.startswith("slip_wall_"):
            for lst in (U_bc, p_bc, k_bc, w_bc):
                lst.append(f"{g} {{ type {'slip' if lst is U_bc else 'zeroGradient'}; }}")
            nut_bc.append(f"{g} {{ type calculated; value uniform 0; }}")
        else:
            U_bc.append(f"{g} {{ type noSlip; }}")
            p_bc.append(f"{g} {{ type zeroGradient; }}")
            k_bc.append(f"{g} {{ type kqRWallFunction; value uniform 1e-10; }}")
            w_bc.append(f"{g} {{ type omegaWallFunction; value uniform 1; }}")
            nut_bc.append(f"{g} {{ type nutUSpaldingWallFunction; value uniform 0; }}")

    def field(name, cls, dim, inner, bcs):
        _write(case, "0/" + name, f"dimensions {dim};\ninternalField {inner};\nboundaryField\n{{\n    "
               + "\n    ".join(bcs) + "\n}\n", cls)
    field("U", "volVectorField", "[0 1 -1 0 0 0 0]", "uniform (0 0 0)", U_bc)
    field("p", "volScalarField", "[0 2 -2 0 0 0 0]", "uniform 0", p_bc)
    if turb:
        w0 = math.sqrt(k_in) / (0.09 ** 0.25 * 0.07 * max(math.sqrt(4 * max(min(
            [_inward_normal(view, g)[1] for g in flows] or [1e-4]), 1e-12) / math.pi), 1e-4))
        field("k", "volScalarField", "[0 2 -2 0 0 0 0]", f"uniform {k_in:.4g}", k_bc)
        field("omega", "volScalarField", "[0 0 -1 0 0 0 0]", f"uniform {w0:.4g}", w_bc)
        field("nut", "volScalarField", "[0 2 -1 0 0 0 0]", "uniform 0", nut_bc)
    _write(case, "constant/transportProperties", f"transportModel Newtonian;\nnu {nu:.8g};\n")
    _write(case, "constant/turbulenceProperties",
           "simulationType RAS;\nRAS { RASModel kOmegaSST; turbulence on; printCoeffs off; }\n" if turb
           else "simulationType laminar;\n")
    _write(case, "system/fvSolution", _fv_solution(turb, False))
    fo = "\n".join(f"    q_{g} {{ type surfaceFieldValue; libs (fieldFunctionObjects); regionType patch; name {g}; "
                   f"operation sum; fields (phi); writeFields false; log false; writeControl timeStep; "
                   f"writeInterval 1; }}" for g in names if g.startswith(("inlet", "outlet")))
    fo += "\n" + "\n".join(f"    p_{g} {{ type surfaceFieldValue; libs (fieldFunctionObjects); regionType patch; "
                           f"name {g}; operation areaAverage; fields (p); writeFields false; log false; "
                           f"writeControl timeStep; writeInterval 1; }}" for g in names if g.startswith("inlet"))
    _write(case, "system/controlDict", f"""
application simpleFoam;
startFrom latestTime;
startTime 0;
stopAt endTime;
endTime 1;
deltaT 1;
writeControl timeStep;
writeInterval 100;
purgeWrite 2;
writeFormat ascii;
writePrecision 10;
runTimeModifiable true;
functions
{{
{fo}
}}
""")
    _write(case, "system/fvSchemes", _schemes(False))
    return flows


# ------------------------------------------------------------------ result
def _times(case) -> list[str]:
    ts = [d for d in os.listdir(case) if re.fullmatch(r"\d+(\.\d+)?", d) and d != "0"]
    return sorted(ts, key=float)


def _internal(case, t, name) -> np.ndarray:
    s = open(os.path.join(case, t, name), encoding="utf-8").read()
    i = s.find("internalField")
    line_end = s.find("\n", i)
    head = s[i:line_end]
    if "uniform" in head and "nonuniform" not in head:
        raise OpenFOAMError(f"{name}: einheitliches Feld")
    j = s.find("(", line_end)
    n = int(s[line_end:j].split()[-1])
    k = s.find("\n)", j)
    a = np.array(s[j + 1:k].replace("(", " ").replace(")", " ").split(), float)
    return a.reshape(n, -1) if a.size != n else a


def _point_values(case, t, n_nodes, dual: bool, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(p kinematic, U) at the mesh nodes (order = mesh.su2)."""
    if dual:
        # polyDualMesh: one cell per mesh node, mostly in node order – but reordered at edges/corners of the
        # boundary. Hence: cell i if its centre lies close to node i, otherwise the nearest cell.
        from scipy.spatial import cKDTree
        p, U = _internal(case, t, "p"), _internal(case, t, "U")
        if len(p) < n_nodes:
            raise OpenFOAMError("Polyedernetz passt nicht zu den Netzknoten.")
        if _run(case, "postProcess", "-func", "writeCellCentres", "-time", t):
            raise OpenFOAMError("Zellmittelpunkte nicht lesbar (log.postProcess).")
        C = _internal(case, t, "C")
        h = cKDTree(X).query(X, k=2)[0][:, 1]                 # distance to the nearest neighbour node
        idx = np.arange(n_nodes)
        far = np.linalg.norm(C[:n_nodes] - X, axis=1) > 0.5 * h
        if far.any():
            idx[far] = cKDTree(C).query(X[far])[1]
        return p[idx], U[idx]
    rc = _run(case, "foamToVTK", "-time", t, "-legacy", "-ascii", "-no-boundary", "-no-lagrangian",
              "-no-finite-area", "-fields", "(p U)", "-overwrite", "-name", "VTK")
    if rc:
        raise OpenFOAMError("foamToVTK fehlgeschlagen (log.foamToVTK).")
    vtk = [os.path.join(r, f) for r, _, fs in os.walk(os.path.join(case, "VTK")) for f in fs if f.endswith(".vtk")]
    txt = open(vtk[0], encoding="ascii", errors="replace").read()
    tok = txt.split()

    def arr(key, ncomp):
        i = tok.index(key)
        n = int(tok[i + 2]) if key != "POINTS" else int(tok[i + 1])
        st = i + (4 if key != "POINTS" else 3)
        return np.array(tok[st:st + n * ncomp], float).reshape(n, ncomp)
    P = arr("POINTS", 3)
    pd = tok.index("POINT_DATA")
    sub = tok[pd:]

    def parr(name, ncomp):
        i = sub.index(name)
        n = int(sub[i + 2])
        return np.array(sub[i + 4:i + 4 + n * ncomp], float).reshape(n, ncomp)
    p, U = parr("p", 1)[:, 0], parr("U", 3)
    # ASCII VTK writes 6 digits; swapped nodes would be off by one cell size
    if len(P) < n_nodes or np.abs(P[:n_nodes] - X).max() > 2e-5 * np.abs(X).max():
        raise OpenFOAMError("Punktreihenfolge von OpenFOAM passt nicht zum Netz.")
    return p[:n_nodes], U[:n_nodes]


def _series(case, fo) -> dict[int, float]:
    """History of a function object (iteration -> value) over all start times (stages 1 and 2)."""
    d = os.path.join(case, "postProcessing", fo)
    out = {}
    if not os.path.isdir(d):
        return out
    for t in sorted(os.listdir(d), key=lambda x: float(x) if re.fullmatch(r"[\d.]+", x) else -1):
        for fn in os.listdir(os.path.join(d, t)):
            try:
                for ln in open(os.path.join(d, t, fn), encoding="utf-8"):
                    v = ln.split()
                    if len(v) >= 2 and not ln.startswith("#"):
                        out[int(float(v[0]))] = float(v[1])
            except (OSError, ValueError):
                pass
    return out


def _phi_sum(case, g) -> float | None:
    s = _series(case, f"q_{g}")
    return s[max(s)] if s else None


MON_WIN, MON_TOL = 100, 0.002            # inlet pressure stable to 0.2 % over 100 iterations = done


def _settled(case, names, it0) -> bool:
    """Inlet pressure (area average) for at least MON_WIN iterations since it0 and stable within MON_TOL.
    OpenFOAM's normalised residuals often stall at 10⁻⁵ for jets into open space although nothing changes any more."""
    ok = False
    for g in names:
        if not g.startswith("inlet"):
            continue
        s = _series(case, f"p_{g}")
        its = [i for i in s if i > it0]
        if len(its) < MON_WIN + 50:
            return False
        w = np.array([s[i] for i in sorted(its)[-MON_WIN:]])
        if w.max() - w.min() > MON_TOL * max(abs(w.mean()), 1e-12):
            return False
        ok = True
    return ok


# ------------------------------------------------------------------ solving
def solve(study, dom, fmesh, log=print, progress=None, stop=None):
    """Like run.solve, with OpenFOAM. Returns FlowResult."""
    from . import run
    if not available():
        raise OpenFOAMError("Das Zusatzpaket OpenFOAM ist nicht installiert (Datei › Einstellungen › Zusatzpakete).")
    t0 = time.time()
    case = os.path.join(os.path.dirname(fmesh.su2), "solve")
    shutil.rmtree(case, ignore_errors=True)
    os.makedirs(case)
    cfg, targets, info = run.make_config(study, dom, fmesh)
    cfg["MESH_FILENAME"] = os.path.relpath(fmesh.su2, case).replace("\\", "/")
    iters = int(study.flow.iterations)
    if log:
        log(f"OpenFOAM: {'turbulent (k-ω SST)' if info['turbulent'] else 'laminar'}, Re = {info['Re']:.4g}, "
            f"{grp(fmesh.n_nodes)} Knoten, ein Prozessorkern")
    _write(case, "system/controlDict", "application simpleFoam; startTime 0; endTime 1; deltaT 1; "
           "writeControl timeStep; writeInterval 1;\n")
    _write(case, "system/fvSchemes", _schemes(False))
    _write(case, "system/fvSolution", "solvers {}\nSIMPLE {}\n")
    msh = os.path.join(case, "mesh.msh")
    n_nodes, names = write_msh(fmesh.su2, msh)
    if _run(case, "gmshToFoam", msh):
        raise OpenFOAMError("Netzumwandlung fehlgeschlagen (log.gmshToFoam).")
    os.remove(msh)
    _set_patch_types(case, names)
    dual = False
    if _run(case, "polyDualMesh", "75", "-overwrite") == 0:
        _run(case, "checkMesh")
        dual, _ = _mesh_ok(case)
    if not dual:
        if log:
            log("OpenFOAM: Polyedernetz nicht brauchbar (enge Wandschichten) – rechne auf dem ursprünglichen Netz.")
        shutil.rmtree(os.path.join(case, "constant", "polyMesh"), ignore_errors=True)
        msh = os.path.join(case, "mesh.msh")
        write_msh(fmesh.su2, msh)
        _run(case, "gmshToFoam", msh)
        os.remove(msh)
        _set_patch_types(case, names)
    elif log:
        log("OpenFOAM: Polyedernetz um die Knoten (polyDualMesh)")
    for d in ("sets",):
        shutil.rmtree(os.path.join(case, "constant", "polyMesh", d), ignore_errors=True)
    flows = setup(case, study, dom, fmesh, cfg, targets, info, names)

    hist = {"it": [], "rp": []}
    state = {"it": 0, "first_p": True, "last_log": 0, "conv": False, "stage2": None, "settled": False}

    def on_line(line):
        s = line.strip()
        if s.startswith("Time = "):
            try:
                state["it"] = int(float(s.split("=")[1]))
            except ValueError:
                pass
            state["first_p"] = True
            it0 = state["stage2"]
            if it0 is not None and not state["settled"] and (state["it"] - it0) % 25 == 0 \
                    and hist["rp"] and hist["rp"][-1] < -3 and _settled(case, names, it0):
                state["settled"] = True                  # key figure settled: end cleanly
                _set(case, "system/controlDict", "stopAt", "writeNow")
                if log:
                    log(f"OpenFOAM: Einlassdruck seit {MON_WIN} Iterationen stabil (< {100 * MON_TOL:.1g} %) – Ende.")
        elif "Solving for p," in s and state["first_p"]:
            state["first_p"] = False
            m = re.search(r"Initial residual = ([0-9.eE+-]+)", s)
            if m:
                r = max(float(m.group(1)), 1e-30)
                hist["it"].append(state["it"])
                hist["rp"].append(math.log10(r) if math.isfinite(r) else float("nan"))
                if progress:
                    progress(state["it"], hist["rp"][-1], None)
                if log and (state["it"] - state["last_log"] >= 50 or state["it"] < 2):
                    state["last_log"] = state["it"]
                    log(f"OpenFOAM It. {state['it']}  log10 Res(p) {hist['rp'][-1]:.3f}")
        elif "converged in" in s and "SIMPLE" in s:
            state["conv"] = True
        elif log and ("FOAM FATAL" in s or "Floating point exception" in s):
            log("OpenFOAM: " + s)

    n1 = min(STAGE1 if info["turbulent"] else STAGE1 // 3, max(iters // 2, 50))
    _set(case, "system/controlDict", "endTime", str(n1))
    if log:
        log(f"OpenFOAM Stufe 1: bis {n1} Iterationen robuster Start (Upwind)")
    rc = _run(case, "simpleFoam", log_name="openfoam.log", on_line=on_line, stop=stop)
    stopped = bool(stop and stop())
    warns = []
    if rc and not stopped:
        raise OpenFOAMError("OpenFOAM ist im robusten Start abgebrochen (divergiert) – Netz oder Randbedingungen prüfen "
                            f"(Protokoll: {os.path.join(case, 'openfoam.log')}).")
    t1 = _times(case)[-1] if _times(case) else None
    state["conv"] = False
    if not stopped and iters > n1:
        _write(case, "system/fvSchemes", _schemes(True, info["turbulent"], dual))
        _write(case, "system/fvSolution", _fv_solution(info["turbulent"], True))
        _set(case, "system/controlDict", "endTime", str(iters))
        _set(case, "system/controlDict", "writeInterval", "100")
        if log:
            log("OpenFOAM Stufe 2: genaue Rechnung (linearUpwind, 2. Ordnung)")
        keep = os.path.join(case, "_stage1")
        if t1:
            shutil.copytree(os.path.join(case, t1), keep)
        state["stage2"] = int(float(t1)) if t1 else n1
        rc2 = _run(case, "simpleFoam", log_name="openfoam2.log", on_line=on_line, stop=stop)
        state["conv"] = state["conv"] or state["settled"]
        stopped = bool(stop and stop())
        if rc2 and not stopped:
            for t in _times(case):
                if float(t) > float(t1 or 0):
                    shutil.rmtree(os.path.join(case, t), ignore_errors=True)
            if t1:
                shutil.rmtree(os.path.join(case, t1), ignore_errors=True)
                shutil.copytree(keep, os.path.join(case, t1))
            state["conv"] = False
            warns.append("Die genaue Stufe (2. Ordnung) ist divergiert – Ergebnis aus dem robusten Start "
                         "(1. Ordnung, weniger genau).")
            if log:
                log("OpenFOAM: Stufe 2 divergiert – Ergebnis der Stufe 1")
            hist["it"] = [i for i in hist["it"] if i <= float(t1 or 0)]
            hist["rp"] = hist["rp"][:len(hist["it"])]
        shutil.rmtree(keep, ignore_errors=True)
    ts = _times(case)
    if not ts:
        raise OpenFOAMError("OpenFOAM hat kein Ergebnis geschrieben (openfoam.log).")
    # store in SU2 form
    z = np.load(os.path.join(os.path.dirname(fmesh.su2), "mesh_view.npz"))
    X = z["X"].astype(float) * 1e-3
    p_k, U = _point_values(case, ts[-1], n_nodes, dual, X)
    rho = study.flow.fluid.rho
    with open(os.path.join(case, "restart.csv"), "w", encoding="ascii", newline="\n") as f:
        f.write('"PointID","x","y","z","Pressure","Velocity_x","Velocity_y","Velocity_z"\n')
        for i in range(n_nodes):
            f.write(f"{i},{X[i, 0]:.10g},{X[i, 1]:.10g},{X[i, 2]:.10g},{p_k[i] * rho:.10g},"
                    f"{U[i, 0]:.10g},{U[i, 1]:.10g},{U[i, 2]:.10g}\n")
    with open(os.path.join(case, "history.csv"), "w", encoding="ascii", newline="\n") as f:
        f.write('"Inner_Iter","rms[P]"\n')
        for k, (it, r) in enumerate(zip(hist["it"], hist["rp"])):
            f.write(f"{k},{r if math.isfinite(r) else 1e30:.6g}\n")
    res = run.FlowResult(study.kind, case, turbulent=info["turbulent"], U=info["U"], Re=info["Re"],
                         q_ref=info["q_ref"])
    res.stopped = stopped
    res.seconds = time.time() - t0
    run.evaluate(res, study, dom, fmesh, cfg, converged=state["conv"], solver_log="openfoam.log")
    # flow rates exactly from the face fluxes
    qi = qo = 0.0
    for g, o in res.openings.items():
        q = _phi_sum(case, g)
        if q is not None:
            o["Q"] = abs(q)
            o["v"] = o["Q"] / o["area"] if o["area"] else 0.0
            if o["kind"] == "inlet":
                qi += o["Q"]
            else:
                qo += o["Q"]
    if qi > 0 and res.openings:
        res.mass_error = abs(qo - qi) / qi
    res.warnings = warns + res.warnings
    res.solver = "OpenFOAM"
    res.save()
    return res
