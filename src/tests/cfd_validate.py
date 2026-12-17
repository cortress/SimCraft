"""Validation of the flow coupling (SU2) against exact solutions and benchmarks. Target: < 2 % per check.

Usage:  ..\\_tools\\python\\python.exe tests\\cfd_validate.py [case ...]
Cases: rohr, zylinder, kugel (phase 0, meshes directly), rohr_netz, kugel_netz (phase 3: CAD -> domain -> mesh with
prism layers -> SU2; parameter mesh level coarse/medium/fine, e.g. kugel_netz=fine)
Working folder: <repo>\\cache\\cfd_validate\\<case>
"""
from __future__ import annotations

import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from simcraft.cfd import su2  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = os.path.join(ROOT, "cache", "cfd_validate")
TOL = 0.02
results: list[tuple[str, float, float, float, bool]] = []


def check(name, got, ref, tol=TOL):
    err = abs(got - ref) / abs(ref)
    ok = err <= tol
    results.append((name, got, ref, err, ok))
    print(f"  [{'OK ' if ok else 'FEHLER'}] {name}: {got:.6g} (Referenz {ref:.6g}, Abw. {100 * err:.2f} %)", flush=True)
    return ok


def case_dir(name):
    d = os.path.join(WORK, name)
    os.makedirs(d, exist_ok=True)
    return d


def solve(d, cfg, quiet=True):
    su2.write_cfg(os.path.join(d, "case.cfg"), cfg)
    for f in ("history.csv", "restart.csv"):
        if os.path.exists(os.path.join(d, f)):
            os.remove(os.path.join(d, f))
    t = time.time()
    rc = su2.run(d, log=None if quiet else print)
    if rc != 0:
        raise RuntimeError(f"SU2 Fehlercode {rc}, siehe {d}\\su2.log")
    h = su2.last_history(d)
    it = int(h.get("Inner_Iter", -1))
    print(f"     SU2: {time.time() - t:.1f} s, {it + 1} Iterationen, rms[P] = {h.get('rms[P]', float('nan')):.2f}",
          flush=True)
    if rc != 0:
        raise RuntimeError(f"SU2 Fehlercode {rc}, siehe {d}\\su2.log")
    return h


# ------------------------------------------------------------------ case 1: pipe
def rohr(h_mm=0.35, h_wall=None, regel=1):
    """Laminar pipe flow (Hagen-Poiseuille), 3D, tetrahedra from gmsh.
    D = 10 mm, L = 100 mm, water, Re = 50. Evaluated in the developed region x = 40 … 90 mm.
    h_mm: element size in the core, h_wall: at the pipe wall (refinement over 1.5 mm)."""
    h_mm, h_wall, regel = float(h_mm), float(h_wall or h_mm), bool(int(regel))
    import gmsh
    D, L = 10.0, 100.0                      # mm
    rho, mu, Re = 1000.0, 1e-3, 50.0
    um = Re * mu / (rho * D * 1e-3)         # mean velocity [m/s]
    d = case_dir(f"rohr_h{h_mm:g}_w{h_wall:g}" + ("_q" if regel else ""))
    print(f"\nRohrströmung Hagen-Poiseuille, Re = {Re:g}, h = {h_mm} mm, an der Wand {h_wall} mm")

    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("rohr")
    v = gmsh.model.occ.addCylinder(0, 0, 0, L, 0, 0, D / 2)
    gmsh.model.occ.synchronize()
    faces = gmsh.model.getBoundary([(3, v)], oriented=False)
    inlet, outlet, wall = [], [], []
    for dim, tag in faces:
        x = gmsh.model.occ.getCenterOfMass(dim, tag)[0]
        (inlet if x < 1e-6 else outlet if x > L - 1e-6 else wall).append(tag)
    for name, tags in (("inlet", inlet), ("outlet", outlet), ("wall", wall)):
        gmsh.model.setPhysicalName(2, gmsh.model.addPhysicalGroup(2, tags), name)
    gmsh.model.setPhysicalName(3, gmsh.model.addPhysicalGroup(3, [v]), "fluid")
    fd = gmsh.model.mesh.field.add("Distance")
    gmsh.model.mesh.field.setNumbers(fd, "SurfacesList", wall)
    ft = gmsh.model.mesh.field.add("Threshold")
    gmsh.model.mesh.field.setNumber(ft, "InField", fd)
    for k, val in (("SizeMin", h_wall), ("SizeMax", h_mm), ("DistMin", 0.0), ("DistMax", 1.5)):
        gmsh.model.mesh.field.setNumber(ft, k, val)
    gmsh.model.mesh.field.setAsBackgroundMesh(ft)
    for k in ("MeshSizeFromPoints", "MeshSizeFromCurvature", "MeshSizeExtendFromBoundary"):
        gmsh.option.setNumber("Mesh." + k, 0)
    gmsh.option.setNumber("Mesh.MeshSizeMin", min(h_mm, h_wall))
    gmsh.option.setNumber("Mesh.MeshSizeMax", h_mm)
    gmsh.option.setNumber("Mesh.Algorithm3D", 10)
    gmsh.option.setNumber("Mesh.ScalingFactor", 1e-3)            # mm -> m
    gmsh.model.mesh.generate(3)
    nn = len(gmsh.model.mesh.getNodes()[0])
    gmsh.write(os.path.join(d, "mesh.su2"))
    gmsh.finalize()
    print(f"     Netz: {nn} Knoten")

    q_soll = um * math.pi * (D / 2 * 1e-3) ** 2          # target flow rate [m³/s]
    cfg = su2.inc_base(rho=rho, mu=mu, vel=(um, 0, 0), iters=3000)
    cfg.update({
        # With nodal values the inlet boundary nodes stick to the wall: a velocity inlet loses a ring
        # of width ~h/2 there (here ~7 % of the flow rate). Hence evaluation against the measured flow rate.
        "INC_INLET_TYPE": "VELOCITY_INLET",
        "MARKER_INLET": ("inlet", 0.0, um, 1.0, 0.0, 0.0),
        "INC_OUTLET_TYPE": "PRESSURE_OUTLET",
        "MARKER_OUTLET": ("outlet", 0.0),
        "MARKER_HEATFLUX": ("wall", 0.0),
        "MARKER_PLOTTING": ("wall",),
        "MARKER_MONITORING": ("wall",),
    })
    if regel:                                          # flow-rate control (phase 1)
        t0 = time.time()
        res = su2.regulate_inflow(d, cfg, {"inlet": q_soll}, log=None)
        q_in, v_in = res["inlet"]
        print(f"     SU2 mit Volumenstrom-Regelung: {time.time() - t0:.1f} s, Einlass {v_in / um:.4f} × u_m")
    else:
        solve(d, cfg)

    r = su2.read_csv(os.path.join(d, "restart.csv"))
    x, y, z = r["x"], r["y"], r["z"]
    p, u = r["Pressure"], r["Velocity_x"]
    R = D / 2 * 1e-3
    rr = np.hypot(y, z)

    def slab(x0):
        return np.abs(x - x0) < 0.6 * min(h_mm, h_wall) * 1e-3

    def p_at(x0):
        s = slab(x0)
        return p[s].mean()

    def flow_rate(x0):
        """Q = ∫ u dA over the cross-section x = x0 (linear interpolation in the tetrahedral mesh, polar grid)."""
        from scipy.interpolate import LinearNDInterpolator
        s = np.abs(x - x0) < 3 * h_mm * 1e-3
        f = LinearNDInterpolator(np.c_[x[s], y[s], z[s]], u[s], fill_value=0.0)
        nr, nt = 200, 256
        rc = (np.arange(nr) + 0.5) / nr * R
        tc = np.arange(nt) / nt * 2 * np.pi
        Rg, Tg = np.meshgrid(rc, tc, indexing="ij")
        ug = f(np.full(Rg.size, x0), (Rg * np.cos(Tg)).ravel(), (Rg * np.sin(Tg)).ravel()).reshape(Rg.shape)
        return float(np.sum(ug * Rg) * (R / nr) * (2 * np.pi / nt))

    x1, x2 = 0.040, 0.090
    Q = 0.5 * (flow_rate(0.050) + flow_rate(0.080))
    print(f"     Durchfluss im Rohr: {100 * Q / q_soll:.2f} % des Sollwerts")
    if regel:
        check("Volumenstrom im Rohr = Sollwert (Regelung) [m³/s]", Q, q_soll)
        check("Druckverlust Δp zum Soll-Volumenstrom [Pa]", p_at(0.040) - p_at(0.090),
              128 * mu * 0.050 * q_soll / (math.pi * (D * 1e-3) ** 4))
    dp = p_at(x1) - p_at(x2)
    dp_ref = 128 * mu * (x2 - x1) * Q / (math.pi * (D * 1e-3) ** 4)
    check("Druckverlust Δp [Pa] = 128 μ L Q / (π D⁴)", dp, dp_ref)
    s = slab(0.070)
    A = np.c_[1 - (rr[s] / R) ** 2]                  # u = umax (1 - r²/R²)
    umax = np.linalg.lstsq(A, u[s], rcond=None)[0][0]
    check("Höchstgeschwindigkeit u_max = 2 Q / (π R²) [m/s]", umax, 2 * Q / (math.pi * R ** 2))
    prof = u[s] - umax * (1 - (rr[s] / R) ** 2)
    print(f"     Profilabweichung RMS: {100 * np.sqrt(np.mean(prof ** 2)) / umax:.2f} % von u_max")


# --------------------------------------------------------------- case 2: cylinder
def zylinder(hc=0.001, hf=0.01, probe=False):
    """Cylinder in a channel, Schäfer & Turek (1996) benchmark 2D-1, steady, Re = 20.
    Channel 2.2 × 0.41 m, cylinder D = 0.1 m at (0.2 | 0.2), parabolic inlet U_max = 0.3 m/s,
    ν = 1e-3 m²/s, ρ = 1. Reference (John & Matthies 2001, very fine meshes): c_D = 5.57954, Δp = 0.117520."""
    import gmsh
    hc, hf = float(hc), float(hf)
    H, Lc, D, cx, cy, Um = 0.41, 2.2, 0.1, 0.2, 0.2, 0.3
    d = case_dir(f"zylinder_hc{hc:g}_hf{hf:g}")
    print(f"\nZylinder Schäfer/Turek 2D-1, Re = 20, h am Zylinder {hc} m, außen {hf} m")

    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("zyl")
    occ = gmsh.model.occ
    rect = occ.addRectangle(0, 0, 0, Lc, H)
    disk = occ.addDisk(cx, cy, 0, D / 2, D / 2)
    dom, _ = occ.cut([(2, rect)], [(2, disk)])
    occ.synchronize()
    groups = {"inlet": [], "outlet": [], "walls": [], "cylinder": []}
    for _, c in gmsh.model.getBoundary(dom, oriented=False):
        xm, ym, _ = occ.getCenterOfMass(1, c)
        if abs(xm) < 1e-9:
            groups["inlet"].append(c)
        elif abs(xm - Lc) < 1e-9:
            groups["outlet"].append(c)
        elif abs(ym) < 1e-9 or abs(ym - H) < 1e-9:
            groups["walls"].append(c)
        else:
            groups["cylinder"].append(c)
    for name, tags in groups.items():
        gmsh.model.setPhysicalName(1, gmsh.model.addPhysicalGroup(1, tags), name)
    gmsh.model.setPhysicalName(2, gmsh.model.addPhysicalGroup(2, [t for _, t in dom]), "fluid")
    fd = gmsh.model.mesh.field.add("Distance")
    gmsh.model.mesh.field.setNumbers(fd, "CurvesList", groups["cylinder"])
    gmsh.model.mesh.field.setNumber(fd, "Sampling", 400)
    ft = gmsh.model.mesh.field.add("Threshold")
    gmsh.model.mesh.field.setNumber(ft, "InField", fd)
    for k, val in (("SizeMin", hc), ("SizeMax", hf), ("DistMin", 0.0), ("DistMax", 0.25)):
        gmsh.model.mesh.field.setNumber(ft, k, val)
    gmsh.model.mesh.field.setAsBackgroundMesh(ft)
    for k in ("MeshSizeFromPoints", "MeshSizeFromCurvature", "MeshSizeExtendFromBoundary"):
        gmsh.option.setNumber("Mesh." + k, 0)
    gmsh.option.setNumber("Mesh.Algorithm", 6)
    gmsh.model.mesh.generate(2)
    nn = len(gmsh.model.mesh.getNodes()[0])
    gmsh.write(os.path.join(d, "mesh.su2"))
    gmsh.finalize()
    print(f"     Netz: {nn} Knoten")

    cfg = su2.inc_base(rho=1.0, mu=1e-3, vel=(0.2, 0.0, 0.0), iters=4000, conv_min=-13)
    cfg.update({
        "INC_INLET_TYPE": "VELOCITY_INLET",
        "MARKER_INLET": ("inlet", 0.0, Um, 1.0, 0.0, 0.0),
        "SPECIFIED_INLET_PROFILE": True,
        "INLET_FILENAME": "inlet.dat",
        "INC_OUTLET_TYPE": "PRESSURE_OUTLET",
        "MARKER_OUTLET": ("outlet", 0.0),
        "MARKER_HEATFLUX": ("walls", 0.0, "cylinder", 0.0),
        "MARKER_PLOTTING": ("cylinder",),
        "MARKER_MONITORING": ("cylinder",),
        "REF_AREA": D,                   # 2D: reference length D (per m depth); reference velocity = mean 0.2 m/s
        "REF_LENGTH": D,
        "REF_ORIGIN_MOMENT_X": cx, "REF_ORIGIN_MOMENT_Y": cy, "REF_ORIGIN_MOMENT_Z": 0.0,
        "HISTORY_OUTPUT": ("ITER", "RMS_RES", "AERO_COEFF"),
        "SCREEN_OUTPUT": ("INNER_ITER", "RMS_PRESSURE", "RMS_VELOCITY-X", "DRAG", "LIFT"),
    })
    if probe:
        return d, cfg
    _inlet_profile(d, cfg, lambda y: 4 * Um * y * (H - y) / H ** 2)
    h = solve(d, cfg)
    cd, cl = h["CD"], h["CL"]
    check("Widerstandsbeiwert c_W (Schäfer/Turek)", cd, 5.57954)
    print(f"     Auftriebsbeiwert c_A = {cl:.5f} (Referenz 0,010619 – zu klein für eine 2-%-Prüfung)")
    r = su2.read_csv(os.path.join(d, "restart.csv"))
    from scipy.interpolate import LinearNDInterpolator
    f = LinearNDInterpolator(np.c_[r["x"], r["y"]], r["Pressure"])
    dp = float(f(0.15, 0.2) - f(0.25, 0.2))
    check("Druckdifferenz Δp = p(0,15|0,2) − p(0,25|0,2) [Pa]", dp, 0.117520)


# ------------------------------------------------------------------ case 3: sphere
def kugel(hs=0.0125, hw=0.04, hf=0.75):
    """Flow around a sphere, laminar, steady, Re = 100 (3D, tetrahedra). D = 1 m, U = 1 m/s, ρ = 1, μ = 0.01.
    Quarter model (flow axisymmetric up to Re ≈ 210) with symmetry planes y = 0 and z = 0.
    Domain x = −10 … 20 D, y, z = 0 … 10 D (sides frictionless). Reference: c_D = 1.087 (Johnson & Patel 1999)."""
    import gmsh
    hs, hw, hf = float(hs), float(hw), float(hf)
    d = case_dir(f"kugel_hs{hs:g}_hw{hw:g}")
    print(f"\nKugel Re = 100, h an der Kugel {hs} m, im Nachlauf {hw} m")
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("kugel")
    occ = gmsh.model.occ
    box = occ.addBox(-10, 0, 0, 30, 10, 10)
    sph = occ.addSphere(0, 0, 0, 0.5)
    dom, _ = occ.cut([(3, box)], [(3, sph)])
    occ.synchronize()
    g = {"inlet": [], "outlet": [], "sym": [], "far": [], "sphere": []}
    for _, s in gmsh.model.getBoundary(dom, oriented=False):
        xm, ym, zm = occ.getCenterOfMass(2, s)
        if abs(xm + 10) < 1e-9:
            g["inlet"].append(s)
        elif abs(xm - 20) < 1e-9:
            g["outlet"].append(s)
        elif abs(ym) < 1e-9 or abs(zm) < 1e-9:
            g["sym"].append(s)
        elif abs(ym - 10) < 1e-9 or abs(zm - 10) < 1e-9:
            g["far"].append(s)
        else:
            g["sphere"].append(s)
    for name, tags in g.items():
        gmsh.model.setPhysicalName(2, gmsh.model.addPhysicalGroup(2, tags), name)
    gmsh.model.setPhysicalName(3, gmsh.model.addPhysicalGroup(3, [t for _, t in dom]), "fluid")
    f = gmsh.model.mesh.field
    fd = f.add("Distance")
    f.setNumbers(fd, "SurfacesList", g["sphere"])
    ft = f.add("Threshold")
    f.setNumber(ft, "InField", fd)
    for k, val in (("SizeMin", hs), ("SizeMax", hf), ("DistMin", 0.0), ("DistMax", 6.0)):
        f.setNumber(ft, k, val)
    fb = f.add("Box")                                # wake
    for k, val in (("VIn", hw), ("VOut", hf), ("XMin", 0.0), ("XMax", 4.0), ("YMin", 0.0), ("YMax", 1.0),
                   ("ZMin", 0.0), ("ZMax", 1.0), ("Thickness", 2.0)):
        f.setNumber(fb, k, val)
    fm = f.add("Min")
    f.setNumbers(fm, "FieldsList", [ft, fb])
    f.setAsBackgroundMesh(fm)
    for k in ("MeshSizeFromPoints", "MeshSizeFromCurvature", "MeshSizeExtendFromBoundary"):
        gmsh.option.setNumber("Mesh." + k, 0)
    gmsh.option.setNumber("Mesh.Algorithm3D", 10)
    gmsh.model.mesh.generate(3)
    nn = len(gmsh.model.mesh.getNodes()[0])
    gmsh.write(os.path.join(d, "mesh.su2"))
    gmsh.finalize()
    print(f"     Netz: {nn} Knoten")

    cfg = su2.inc_base(rho=1.0, mu=0.01, vel=(1.0, 0.0, 0.0), iters=3000, conv_min=-10)
    cfg.update({
        "INC_INLET_TYPE": "VELOCITY_INLET",
        "MARKER_INLET": ("inlet", 0.0, 1.0, 1.0, 0.0, 0.0),
        "INC_OUTLET_TYPE": "PRESSURE_OUTLET",
        "MARKER_OUTLET": ("outlet", 0.0),
        "MARKER_SYM": ("sym", "far"),
        "MARKER_HEATFLUX": ("sphere", 0.0),
        "MARKER_PLOTTING": ("sphere",),
        "MARKER_MONITORING": ("sphere",),
        "REF_AREA": math.pi / 16,                    # quarter of the frontal area π D²/4
        "HISTORY_OUTPUT": ("ITER", "RMS_RES", "AERO_COEFF"),
        "SCREEN_OUTPUT": ("INNER_ITER", "RMS_PRESSURE", "RMS_VELOCITY-X", "DRAG"),
    })
    h = solve(d, cfg)
    check("Widerstandsbeiwert c_W Kugel Re 100 (Johnson & Patel)", h["CD"], 1.087)


# ------------------------------------------------ phase 3: product chain CAD -> domain -> mesh (prisms) -> SU2
def _study_netz(kind, step, fluid, level, bcs=(), layers=True, **flow):
    """Load the CAD, create the study, build domain and mesh as in the UI. Returns (case folder, mesh, domain)."""
    from simcraft import geometry as geom
    from simcraft.model import Study
    from simcraft.cfd import domain, mesh
    geo = geom.load_cad(step)
    st = Study(kind)
    st.flow.fluid = fluid
    for k, v in flow.items():
        setattr(st.flow, k, v)
    st.bcs = list(bcs(geo)) if callable(bcs) else list(bcs)
    d = case_dir(f"{os.path.splitext(os.path.basename(step))[0]}_{level}" + ("" if layers else "_tet"))
    dom = domain.build(step, st, d)
    t = time.time()
    m = mesh.build(dom, st, d, level, layers=layers, log=None)
    print(f"     {m.summary()} ({time.time() - t:.1f} s)")
    for w in m.warnings:
        print("     WARNUNG:", w)
    return d, m, dom


def _write_step(name, make):
    import gmsh
    p = os.path.join(case_dir("cad"), name)
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add(name)
    make(gmsh.model.occ)
    gmsh.model.occ.synchronize()
    gmsh.write(p)
    gmsh.finalize()
    return p


def rohr_netz(level="medium", layers="1"):
    """Hagen-Poiseuille through the product chain: pipe 12/10 mm × 100 mm as CAD, cavity with caps, mesh with
    prism layers (phase 3), flow-rate control. Re = 50, evaluated at x = 40 … 90 mm."""
    import gmsh
    from simcraft.fluids import Fluid
    D, L, rho, mu, Re = 10.0, 100.0, 1000.0, 1e-3, 50.0
    um = Re * mu / (rho * D * 1e-3)
    print(f"\nRohr über Produktkette (Netz {level}, Prismenschichten), Re = {Re:g}")
    step = _write_step("rohr_12_10.step", lambda occ: occ.cut([(3, occ.addCylinder(0, 0, 0, L, 0, 0, 6))],
                                                               [(3, occ.addCylinder(0, 0, 0, L, 0, 0, 5))]))

    def bcs(geo):
        from simcraft.model import BC
        ends = sorted((f for f in geo.faces if abs(gmsh.model.occ.getCenterOfMass(2, f)[0] - L / 2) > L / 2 - 1e-6),
                      key=lambda f: gmsh.model.occ.getCenterOfMass(2, f)[0])
        return [BC("inlet", faces=[ends[0]], value=um), BC("outlet", faces=[ends[-1]])]
    d, m, dom = _study_netz("fluid", step, Fluid("Test", rho, mu, 4000, 0.6), level, bcs, layers=bool(int(layers)))
    q_soll = um * math.pi * (D / 2 * 1e-3) ** 2
    cfg = su2.inc_base(rho=rho, mu=mu, vel=(um, 0, 0), iters=3000)
    # stop on relative residual drop: rms[P] already starts at −8.6 here (Δp ≈ 0.08 Pa); the absolute
    # criterion −11 stopped the fine mesh after 24 iterations (not converged).
    cfg.update({"CONV_FIELD": "REL_RMS_PRESSURE", "CONV_RESIDUAL_MINVAL": -6,
                "HISTORY_OUTPUT": ("ITER", "RMS_RES", "REL_RMS_RES")})
    cfg.update({"INC_INLET_TYPE": "VELOCITY_INLET", "MARKER_INLET": ("inlet_0", 0.0, um, 1.0, 0.0, 0.0),
                "INC_OUTLET_TYPE": "PRESSURE_OUTLET", "MARKER_OUTLET": ("outlet_1", 0.0),
                "MARKER_HEATFLUX": ("wall", 0.0)})
    t0 = time.time()
    res = su2.regulate_inflow(d, cfg, {"inlet_0": q_soll}, log=None)
    print(f"     SU2 mit Regelung: {time.time() - t0:.1f} s, Einlass {res['inlet_0'][1] / um:.4f} × u_m")
    r = su2.read_csv(os.path.join(d, "restart.csv"))
    x, y, z, p, u = r["x"], r["y"], r["z"], r["Pressure"], r["Velocity_x"]
    R = D / 2e3
    h = m.h_wall * 1e-3

    def p_at(x0):
        s = (np.abs(x - x0) < 0.6 * h) & (np.hypot(y, z) < 0.8 * R)   # core: nodes in the section
        return p[s].mean()

    # flow rate exactly over the outlet boundary elements (linear nodal values, incl. prism side faces). The
    # interpolation over the point cloud in the pipe (case "rohr") is itself ~2 % inaccurate on this coarser core mesh.
    mk = su2.read_markers(os.path.join(d, "mesh.su2"))
    Q = su2.flow_rate(r, mk["outlet_1"])
    dp = p_at(0.040) - p_at(0.090)
    s = np.abs(x - 0.070) < 0.6 * h
    rr = np.hypot(y[s], z[s])
    umax = np.linalg.lstsq(np.c_[1 - (rr / R) ** 2], u[s], rcond=None)[0][0]
    check("Netz-Kette: Volumenstrom am Auslass = Sollwert (Regelung) [m³/s]", Q, q_soll)
    check("Netz-Kette: Δp = 128 μ L Q / (π D⁴) [Pa]", dp, 128 * mu * 0.050 * Q / (math.pi * (D * 1e-3) ** 4))
    check("Netz-Kette: u_max = 2 Q / (π R²) [m/s]", umax, 2 * Q / (math.pi * R ** 2))
    check("Netz-Kette: Δp = 4 μ L u_max / R² (ohne Durchfluss) [Pa]", dp, 4 * mu * 0.050 * umax / R ** 2)
    print(f"     Netz: {m.n_nodes} Knoten (Phase 0 ohne Schichten für < 2 %: 131 801)")


def kugel_netz(level="medium"):
    """Sphere Re = 100 through the product chain: sphere D = 100 mm as CAD, wind tunnel (upstream 10 D, wake 20 D,
    side 10 D, channel walls frictionless), mesh with prism layers. Full model. Reference c_D = 1.087."""
    from simcraft.fluids import Fluid
    D = 100.0
    print(f"\nKugel Re 100 über Produktkette (Netz {level}, Prismenschichten, Vollmodell)")
    step = _write_step("kugel_100.step", lambda occ: occ.addSphere(0, 0, 0, D / 2))
    d, m, dom = _study_netz("aero", step, Fluid("Test", 1.0, 1e-3, 1000, 0.03), level, (),
                            velocity=1.0, upstream=10.0, downstream=20.0, side=10.0)
    check("Stirnfläche aus Gebiet [mm²] = π D²/4", dom.ref_area, math.pi * D ** 2 / 4, 0.005)
    cfg = su2.inc_base(rho=1.0, mu=1e-3, vel=(1.0, 0.0, 0.0), iters=3000, conv_min=-10)
    cfg.update({"INC_INLET_TYPE": "VELOCITY_INLET", "MARKER_INLET": ("inlet", 0.0, 1.0, 1.0, 0.0, 0.0),
                "INC_OUTLET_TYPE": "PRESSURE_OUTLET", "MARKER_OUTLET": ("outlet", 0.0),
                "MARKER_SYM": ("far",), "MARKER_HEATFLUX": ("wall", 0.0),
                "MARKER_PLOTTING": ("wall",), "MARKER_MONITORING": ("wall",),
                "REF_AREA": math.pi * (D * 1e-3) ** 2 / 4,
                "HISTORY_OUTPUT": ("ITER", "RMS_RES", "AERO_COEFF"),
                "SCREEN_OUTPUT": ("INNER_ITER", "RMS_PRESSURE", "RMS_VELOCITY-X", "DRAG")})
    h = solve(d, cfg)
    check("Netz-Kette: c_W Kugel Re 100 (Johnson & Patel)", h["CD"], 1.087)


def _inlet_profile(d, cfg, vel_of_y):
    """Creates inlet.dat: if the file is missing, SU2 writes a template (example_inlet.dat),
    whose velocity columns are set here per node from vel_of_y(y)."""
    tmpl = os.path.join(d, "example_inlet.dat")
    target = os.path.join(d, "inlet.dat")
    if os.path.exists(target):
        os.remove(target)
    if not os.path.exists(tmpl):
        su2.write_cfg(os.path.join(d, "case.cfg"), cfg)
        su2.run(d, log=None)
    lines = open(tmpl).read().splitlines()
    out = []
    for ln in lines:
        parts = ln.split()
        if len(parts) >= 5 and _isnum(parts[0]):
            y = float(parts[1])
            parts[3] = repr(float(vel_of_y(y)))               # columns: x y T |v| nx ny
            ln = "\t".join(parts)
        out.append(ln)
    open(target, "w").write("\n".join(out) + "\n")


def _isnum(s):
    try:
        float(s)
        return True
    except ValueError:
        return False


CASES = {"rohr": rohr, "zylinder": zylinder, "kugel": kugel, "rohr_netz": rohr_netz, "kugel_netz": kugel_netz}

if __name__ == "__main__":
    names = sys.argv[1:] or list(CASES)
    for n in names:                                   # "rohr" or with parameters "rohr=0.5,0.2"
        name, _, args = n.partition("=")
        CASES[name](*[a for a in args.split(",") if a])
    print()
    bad = [r for r in results if not r[4]]
    print("ALLE CFD-TESTS BESTANDEN" if not bad else f"FEHLER IN {len(bad)} CFD-TESTS")
    sys.exit(1 if bad else 0)
