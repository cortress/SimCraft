"""Loeser fuer linear-statische, modale und stationaer-thermische Analysen."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla

from . import elements as el
from .assembly import Assembler, Pardiso
from .geometry import Mesh
from .model import Study, BC, STATIC, MODAL, THERMAL


class SolverError(RuntimeError):
    pass


@dataclass
class Result:
    kind: str
    mesh: Mesh
    fields: dict[str, np.ndarray] = field(default_factory=dict)   # nodal skalar/vektor
    modes: list[np.ndarray] = field(default_factory=list)          # (nn,3) je Mode
    frequencies: np.ndarray | None = None
    eff_mass: np.ndarray | None = None                             # (nmodes,3) Anteil
    summary: dict[str, str] = field(default_factory=dict)
    reactions: dict[str, np.ndarray] = field(default_factory=dict)
    log: list[str] = field(default_factory=list)


class FEModel:
    """Netz + vorberechnete Daten, wiederverwendbar fuer mehrere Studien."""

    def __init__(self, mesh: Mesh, log=print):
        self.mesh = mesh
        self.log = log
        t = time.perf_counter()
        self.asm = Assembler(mesh.tets, mesh.n_nodes)
        self.log(f"Sparsity-Muster: {self.asm.indices.size:,} Knotenpaare ({time.perf_counter() - t:.2f} s)")
        self._face_cache: dict[int, tuple] = {}

    # --------------------------------------------------------------- Hilfen
    def elem_props(self, study: Study):
        vt = self.mesh.tet_volume
        props = {k: np.empty(vt.size) for k in ("E", "nu", "rho", "k", "alpha", "fy", "sz", "tz")}
        props["printed"] = np.zeros(vt.size, dtype=bool)
        props["mi"] = np.zeros(vt.size, dtype=np.int64)
        Dm = []
        for i, v in enumerate(np.unique(vt)):
            m = study.material_for(int(v))
            sel = vt == v
            props["E"][sel] = m.E
            props["nu"][sel] = m.nu
            props["rho"][sel] = m.rho_internal
            props["k"][sel] = m.k              # W/(m K) == mW/(mm K)
            props["alpha"][sel] = m.alpha
            props["fy"][sel] = m.yield_strength
            props["printed"][sel] = m.printed and m.strength_z > 0
            props["sz"][sel] = m.strength_z if m.printed else 0.0
            props["tz"][sel] = m.shear_z if m.printed else 0.0
            props["mi"][sel] = i
            Dm.append(m.D(study.build_axis))
        props["Dm"] = np.array(Dm)
        return props

    def face_data(self, faces):
        """Verkettete Tri6 + Integrale fuer eine Flaechenliste."""
        tris, iN, iNn, iNN, area = [], [], [], [], []
        for f in faces:
            if f not in self.mesh.face_tris:
                continue
            if f not in self._face_cache:
                t = self.mesh.face_tris[f]
                self._face_cache[f] = (t,) + el.tri6_integrals(self.mesh.nodes, t, el.TRI_P, el.TRI_W)
            c = self._face_cache[f]
            tris.append(c[0]); iN.append(c[1]); iNn.append(c[2]); iNN.append(c[3]); area.append(c[4])
        if not tris:
            raise SolverError("Randbedingung ohne gültige Flächen.")
        return (np.vstack(tris), np.vstack(iN), np.vstack(iNn), np.vstack(iNN), np.concatenate(area))

    def face_nodes(self, faces):
        return np.unique(np.concatenate([self.mesh.face_tris[f].ravel() for f in faces
                                         if f in self.mesh.face_tris]))

    def element_mask(self, volumes):
        if not volumes:
            return np.ones(self.mesh.n_elements, dtype=bool)
        return np.isin(self.mesh.tet_volume, volumes)

    # ---------------------------------------------------------- Matrizen
    def stiffness(self, p):
        nodes, tets = self.mesh.nodes, self.mesh.tets
        def kern(s, e):
            out = np.empty((e - s, 30, 30))
            el.tet10_stiffness_batch(nodes, tets[s:e], p["Dm"], p["mi"][s:e],
                                     el.TET4_P, el.TET4_W, out)
            return out
        return self.asm.assemble(kern, 3)

    def mass(self, p, bs=3):
        nodes, tets = self.mesh.nodes, self.mesh.tets
        def kern(s, e):
            out = np.empty((e - s, 10, 10))
            el.tet10_scalar_batch(nodes, tets[s:e], p["rho"][s:e], 1, el.TETM_P, el.TETM_W, out)
            return out
        return self.asm.assemble(kern, bs, scalar_expand=True)

    def conductivity(self, p):
        nodes, tets = self.mesh.nodes, self.mesh.tets
        def kern(s, e):
            out = np.empty((e - s, 10, 10))
            el.tet10_scalar_batch(nodes, tets[s:e], p["k"][s:e], 0, el.TET4_P, el.TET4_W, out)
            return out
        return self.asm.assemble(kern, 1)

    # ------------------------------------------------------ Randbedingungen
    def structural_constraints(self, study: Study):
        fixed = {}
        owner = {}
        for i, b in enumerate(study.bcs):
            if not b.enabled or b.kind not in ("fixed", "displacement"):
                continue
            nodes = self.face_nodes(b.faces)
            vals = (0.0, 0.0, 0.0) if b.kind == "fixed" else (b.ux, b.uy, b.uz)
            for c, v in enumerate(vals):
                if v is None:
                    continue
                if study.kind == MODAL:
                    v = 0.0
                for d in 3 * nodes + c:
                    fixed[int(d)] = float(v)
                    owner[int(d)] = i
        return fixed, owner


def _split(n, fixed: dict):
    dofs = np.fromiter(fixed.keys(), dtype=np.int64, count=len(fixed))
    vals = np.fromiter(fixed.values(), dtype=np.float64, count=len(fixed))
    free = np.ones(n, dtype=bool)
    free[dofs] = False
    return free, dofs, vals


def _nodal_average(mesh: Mesh, per_elem_node: np.ndarray):
    """(ne,10,c) -> Knotenmittel (nn,c)."""
    nn = mesh.n_nodes
    c = per_elem_node.shape[2]
    acc = np.zeros((nn, c))
    cnt = np.zeros(nn)
    idx = mesh.tets.ravel()
    flat = per_elem_node.reshape(-1, c)
    for j in range(c):
        acc[:, j] = np.bincount(idx, weights=flat[:, j], minlength=nn)
    cnt = np.bincount(idx, minlength=nn).astype(float)
    return acc / np.maximum(cnt, 1)[:, None]


def von_mises(s):
    return np.sqrt(0.5 * ((s[:, 0] - s[:, 1]) ** 2 + (s[:, 1] - s[:, 2]) ** 2 + (s[:, 2] - s[:, 0]) ** 2)
                   + 3 * (s[:, 3] ** 2 + s[:, 4] ** 2 + s[:, 5] ** 2))


def principal(s):
    T = np.empty((s.shape[0], 3, 3))
    T[:, 0, 0], T[:, 1, 1], T[:, 2, 2] = s[:, 0], s[:, 1], s[:, 2]
    T[:, 0, 1] = T[:, 1, 0] = s[:, 3]
    T[:, 1, 2] = T[:, 2, 1] = s[:, 4]
    T[:, 0, 2] = T[:, 2, 0] = s[:, 5]
    return np.linalg.eigvalsh(T)[:, ::-1]   # s1 >= s2 >= s3


# ======================================================================= Statik
def solve_static(fe: FEModel, study: Study, thermal: Result | None = None) -> Result:
    log = fe.log
    mesh = fe.mesh
    nn = mesh.n_nodes
    n = 3 * nn
    p = fe.elem_props(study)
    res = Result(STATIC, mesh)

    t0 = time.perf_counter()
    K = fe.stiffness(p)
    log(f"Steifigkeitsmatrix: {n:,} Freiheitsgrade, {K.nnz:,} Einträge ({time.perf_counter() - t0:.2f} s)")

    f = np.zeros(n)
    dT = None
    for b in study.bcs:
        if not b.enabled:
            continue
        if b.kind == "force":
            tris, iN, _, _, area = fe.face_data(b.faces)
            A = area.sum()
            for c, F in enumerate((b.fx, b.fy, b.fz)):
                if F:
                    np.add.at(f, 3 * tris.ravel() + c, (iN * (F / A)).ravel())
        elif b.kind == "pressure":
            tris, _, iNn, _, _ = fe.face_data(b.faces)
            for c in range(3):
                np.add.at(f, 3 * tris.ravel() + c, (-b.value * iNn[:, :, c]).ravel())
        elif b.kind == "gravity":
            mask = fe.element_mask(b.volumes)
            rho = np.where(mask, p["rho"], 0.0)
            fv = el.tet10_volume_load(mesh.nodes, mesh.tets, rho, el.TETM_P, el.TETM_W)
            for c, g in enumerate((b.fx, b.fy, b.fz)):
                if g:
                    np.add.at(f, 3 * mesh.tets.ravel() + c, (fv * (g * 1000.0)).ravel())
        elif b.kind == "thermal_strain":
            if b.source == "thermal":
                if thermal is None or "Temperatur" not in thermal.fields:
                    raise SolverError("Temperaturlast aus Thermik: zuerst die thermische Studie rechnen.")
                if thermal.mesh.n_nodes != nn:
                    raise SolverError("Thermik-Ergebnis passt nicht zum aktuellen Netz - bitte neu rechnen.")
                dT = thermal.fields["Temperatur"] - b.value2
            else:
                dT = np.full(nn, b.value - b.value2)
    if dT is not None:
        fth = el.tet10_thermal_strain_load(mesh.nodes, mesh.tets, p["Dm"], p["mi"], p["alpha"], dT,
                                           el.TET4_P, el.TET4_W)
        np.add.at(f, (3 * mesh.tets[:, :, None] + np.arange(3)).reshape(mesh.n_elements, 30).ravel(),
                  fth.ravel())

    fixed, owner = fe.structural_constraints(study)
    if not fixed:
        raise SolverError("Keine Lagerung definiert - das Bauteil kann sich frei bewegen.")
    free, fdofs, fvals = _split(n, fixed)
    u = np.zeros(n)
    u[fdofs] = fvals
    Kff = K[free][:, free]
    rhs = f[free] - K[free][:, fdofs] @ fvals

    t0 = time.perf_counter()
    try:
        solver = Pardiso(Kff, positive_definite=True)
        u[free] = solver.solve(rhs)
        solver.free()
    except Exception as ex:
        raise SolverError(f"Gleichungssystem nicht lösbar ({ex}). Ist das Bauteil ausreichend gelagert "
                          "(keine Starrkörperbewegung möglich)?") from ex
    log(f"PARDISO gelöst ({time.perf_counter() - t0:.2f} s)")
    if not np.isfinite(u).all() or np.abs(u).max() > 1e6 * max(np.ptp(mesh.nodes, axis=0)):
        raise SolverError("Unplausible Verschiebungen - das Bauteil ist vermutlich nicht vollständig gelagert.")

    # Reaktionen je Lager
    r = K @ u - f
    for dof, i in owner.items():
        name = study.bcs[i].label()
        res.reactions.setdefault(name, np.zeros(3))[dof % 3] += r[dof]

    t0 = time.perf_counter()
    S = el.tet10_nodal_stress(mesh.nodes, mesh.tets, u, p["Dm"], p["mi"], p["alpha"],
                              dT if dT is not None else np.zeros(nn), dT is not None, el.TET_NODE_P)
    s = _nodal_average(mesh, S)
    vm_elem = von_mises(S.reshape(-1, 6)).reshape(mesh.n_elements, 10)
    log(f"Spannungen berechnet ({time.perf_counter() - t0:.2f} s)")

    U = u.reshape(nn, 3)
    vm = von_mises(s)
    ps = principal(s)
    fy_node = _nodal_average(mesh, np.repeat(p["fy"][:, None, None], 10, axis=1))[:, 0]
    res.fields["Verschiebung"] = U
    res.fields["Verschiebung |u|"] = np.linalg.norm(U, axis=1)
    for c, ax in enumerate("XYZ"):
        res.fields[f"Verschiebung {ax}"] = U[:, c]
    res.fields["Von-Mises-Spannung"] = vm
    res.fields["1. Hauptspannung"] = ps[:, 0]
    res.fields["3. Hauptspannung"] = ps[:, 2]
    for c, nm in enumerate(["σxx", "σyy", "σzz", "τxy", "τyz", "τzx"]):
        res.fields[nm] = s[:, c]
    res.fields["Sicherheitsfaktor"] = np.minimum(fy_node / np.maximum(vm, 1e-12), 100.0)
    if dT is not None:
        res.fields["Temperaturdifferenz"] = dT

    i = int(np.argmax(vm))
    res.summary = {
        "Max. Verschiebung": f"{res.fields['Verschiebung |u|'].max():.4g} mm",
        "Max. Von-Mises (gemittelt)": f"{vm.max():.4g} MPa",
        "Max. Von-Mises (Element)": f"{vm_elem.max():.4g} MPa",
        "Ort max. Spannung": "({:.2f}, {:.2f}, {:.2f}) mm".format(*mesh.nodes[i]),
        "Min. Sicherheitsfaktor": f"{res.fields['Sicherheitsfaktor'].min():.3g}",
        "Summe Lasten": "({:.4g}, {:.4g}, {:.4g}) N".format(*f.reshape(nn, 3).sum(0)),
    }
    if p["printed"].any():
        _layer_evaluation(res, mesh, p, s, vm, fy_node, study.build_axis)
    for k, v in res.reactions.items():
        res.summary[f"Reaktion {k}"] = "({:.4g}, {:.4g}, {:.4g}) N".format(*v)
    return res


# Voigt-Indizes der Schubanteile, die eine Achse enthalten (xy=3, yz=4, zx=5)
_SHEAR_OF_AXIS = {0: (3, 5), 1: (3, 4), 2: (4, 5)}
AXIS_NAMES = ("X", "Y", "Z")


def layer_stresses(s: np.ndarray, axis: int):
    """Normal- und Schubspannung auf der Layer-Ebene (Normale = Druckrichtung)."""
    sn = s[:, axis]
    a, b = _SHEAR_OF_AXIS[axis]
    tau = np.sqrt(s[:, a] ** 2 + s[:, b] ** 2)
    return sn, tau


def layer_safety(sn, tau, sz, tz):
    """Quadratisches Interaktionskriterium fuer die Layerhaftung:
    (max(sn,0)/S_z)^2 + (tau/T_z)^2 = 1 bei Versagen. Druck quer zu den
    Layern schadet der Haftung nicht."""
    fi = (np.maximum(sn, 0.0) / np.maximum(sz, 1e-9)) ** 2 + (tau / np.maximum(tz, 1e-9)) ** 2
    return np.minimum(1.0 / np.sqrt(np.maximum(fi, 1e-24)), 100.0)


def _layer_evaluation(res: Result, mesh: Mesh, p, s, vm, fy_node, axis):
    nodal = lambda a: _nodal_average(mesh, np.repeat(a[:, None, None], 10, axis=1))[:, 0]
    pr = nodal(p["printed"].astype(float)) > 0.5
    sz, tz = nodal(p["sz"]), nodal(p["tz"])
    sn, tau = layer_stresses(s, axis)
    sf_layer = np.where(pr, layer_safety(sn, tau, sz, tz), 100.0)
    sf_mat = np.minimum(fy_node / np.maximum(vm, 1e-12), 100.0)
    res.fields["Layer: Normalspannung (quer)"] = np.where(pr, sn, 0.0)
    res.fields["Layer: Schubspannung"] = np.where(pr, tau, 0.0)
    res.fields["Layer: Sicherheitsfaktor"] = sf_layer
    res.fields["Sicherheitsfaktor gesamt"] = np.minimum(sf_layer, sf_mat)
    i = int(np.argmin(sf_layer))
    crit = "Layerhaftung" if sf_layer.min() < sf_mat.min() else "Werkstoff (in Layer-Ebene)"
    res.summary["Druckrichtung"] = f"{AXIS_NAMES[axis]} (Layer ⟂ {AXIS_NAMES[axis]})"
    res.summary["Min. SF Layerhaftung"] = f"{sf_layer.min():.3g}"
    res.summary["Ort kritischer Layer"] = "({:.2f}, {:.2f}, {:.2f}) mm".format(*mesh.nodes[i])
    res.summary["Max. Zug quer zu Layern"] = f"{np.where(pr, sn, 0).max():.4g} MPa"
    res.summary["Max. Layer-Schub"] = f"{np.where(pr, tau, 0).max():.4g} MPa"
    res.summary["Versagt zuerst"] = crit
    # Abschaetzung fuer andere Druckrichtungen (gleiches Spannungsfeld)
    est = []
    for ax in range(3):
        sn2, t2 = layer_stresses(s, ax)
        est.append(np.where(pr, layer_safety(sn2, t2, sz, tz), 100.0).min())
    best = int(np.argmax(est))
    res.summary["SF Layer je Richtung X/Y/Z"] = " / ".join(f"{e:.3g}" for e in est) + "  (Schätzung)"
    if best != axis and est[best] > 1.2 * est[axis]:
        res.summary["Empfehlung"] = f"Druckrichtung {AXIS_NAMES[best]} prüfen (Layer-SF ≈ {est[best]:.3g})"


# ======================================================================== Modal
def solve_modal(fe: FEModel, study: Study) -> Result:
    log = fe.log
    mesh = fe.mesh
    nn = mesh.n_nodes
    n = 3 * nn
    p = fe.elem_props(study)
    t0 = time.perf_counter()
    K = fe.stiffness(p)
    M = fe.mass(p, 3)
    log(f"Steifigkeits- und Massenmatrix ({time.perf_counter() - t0:.2f} s)")

    fixed, _ = fe.structural_constraints(study)
    free, fdofs, _ = _split(n, fixed)
    Kff = K[free][:, free].tocsr()
    Mff = M[free][:, free].tocsr()

    nm = max(1, min(int(study.n_modes), Kff.shape[0] - 2))
    shift_hz = study.modal_shift_hz
    # Verschiebung: negativ -> (K - sigma M) positiv definit, auch ohne Lagerung
    sigma = (2 * np.pi * shift_hz) ** 2 if shift_hz > 0 else -(2 * np.pi * 1.0) ** 2 * 1e-2
    t0 = time.perf_counter()
    A = (Kff - sigma * Mff).tocsr()
    solver = Pardiso(A, positive_definite=sigma < 0)
    op = sla.LinearOperator(A.shape, matvec=lambda x: solver.solve(np.ravel(x)), dtype=np.float64)
    vals, vecs = sla.eigsh(Kff, k=nm, M=Mff, sigma=sigma, which="LM", OPinv=op, tol=1e-10)
    solver.free()
    order = np.argsort(vals)
    vals, vecs = vals[order], vecs[:, order]
    log(f"{nm} Eigenwerte (Lanczos, Shift-Invert) ({time.perf_counter() - t0:.2f} s)")

    freqs = np.sqrt(np.maximum(vals, 0.0)) / (2 * np.pi)
    res = Result(MODAL, mesh)
    res.frequencies = freqs
    # Massennormierung + effektive Massen
    total_mass = p["rho"] @ el.tet10_volumes(mesh.nodes, mesh.tets, el.TET4_P, el.TET4_W)
    eff = np.zeros((nm, 3))
    for j in range(nm):
        phi = np.zeros(n)
        phi[free] = vecs[:, j]
        phi /= np.sqrt(phi @ (M @ phi))
        for c in range(3):
            r = np.zeros(n)
            r[c::3] = 1.0
            eff[j, c] = (phi @ (M @ r)) ** 2 / total_mass
        mode = phi.reshape(nn, 3)
        mode /= np.abs(mode).max()
        res.modes.append(mode)
    res.eff_mass = eff
    res.summary = {f"Mode {j + 1}": f"{freqs[j]:.5g} Hz" for j in range(nm)}
    res.summary["Gesamtmasse"] = f"{total_mass * 1000:.5g} kg"
    if res.modes:
        res.fields["Verschiebung"] = res.modes[0]
        res.fields["Verschiebung |u|"] = np.linalg.norm(res.modes[0], axis=1)
    return res


# ===================================================================== Thermisch
def solve_thermal(fe: FEModel, study: Study) -> Result:
    log = fe.log
    mesh = fe.mesh
    nn = mesh.n_nodes
    p = fe.elem_props(study)
    t0 = time.perf_counter()
    K = fe.conductivity(p)
    q = np.zeros(nn)
    extra_r, extra_c, extra_v = [], [], []
    conv = []          # (tris, iN, area, h, T_inf) fuer die Energiebilanz
    fixed = {}
    for b in study.bcs:
        if not b.enabled:
            continue
        if b.kind == "temperature":
            for d in fe.face_nodes(b.faces):
                fixed[int(d)] = b.value
        elif b.kind == "heat_flux":        # W/m^2 -> mW/mm^2: *1e-3
            tris, iN, *_ = fe.face_data(b.faces)
            np.add.at(q, tris.ravel(), (iN * b.value * 1e-3).ravel())
        elif b.kind == "heat_power":       # W gesamt -> mW
            tris, iN, _, _, area = fe.face_data(b.faces)
            np.add.at(q, tris.ravel(), (iN * (b.value * 1000.0 / area.sum())).ravel())
        elif b.kind == "convection":       # h W/(m^2K) -> mW/(mm^2 K): *1e-3
            tris, iN, _, iNN, area = fe.face_data(b.faces)
            h = b.value * 1e-3
            conv.append((tris, iN, area.sum(), h, b.value2))
            np.add.at(q, tris.ravel(), (iN * h * b.value2).ravel())
            extra_r.append(np.repeat(tris, 6, axis=1).ravel())
            extra_c.append(np.tile(tris, (1, 6)).ravel())
            extra_v.append((iNN * h).ravel())
        elif b.kind == "volume_heat":      # W gesamt im Volumen
            mask = fe.element_mask(b.volumes)
            vol = el.tet10_volumes(mesh.nodes, mesh.tets, el.TET4_P, el.TET4_W)
            V = vol[mask].sum()
            dens = np.where(mask, b.value * 1000.0 / V, 0.0)
            fv = el.tet10_volume_load(mesh.nodes, mesh.tets, dens, el.TET4_P, el.TET4_W)
            np.add.at(q, mesh.tets.ravel(), fv.ravel())
    if extra_r:
        K = (K + sp.csr_matrix((np.concatenate(extra_v), (np.concatenate(extra_r), np.concatenate(extra_c))),
                               shape=K.shape)).tocsr()
    log(f"Wärmeleitmatrix: {nn:,} Freiheitsgrade ({time.perf_counter() - t0:.2f} s)")
    if not fixed and not extra_r:
        raise SolverError("Keine Temperatur oder Konvektion definiert - die Temperatur ist unbestimmt.")

    T = np.zeros(nn)
    if fixed:
        free, fdofs, fvals = _split(nn, fixed)
        T[fdofs] = fvals
        Kff = K[free][:, free]
        rhs = q[free] - K[free][:, fdofs] @ fvals
    else:
        free = np.ones(nn, dtype=bool)
        Kff, rhs = K, q
    t0 = time.perf_counter()
    solver = Pardiso(Kff.tocsr(), positive_definite=True)
    T[free] = solver.solve(rhs)
    solver.free()
    log(f"PARDISO gelöst ({time.perf_counter() - t0:.2f} s)")

    G = el.tet10_nodal_gradient(mesh.nodes, mesh.tets, T, el.TET_NODE_P)
    kq = -G * p["k"][:, None, None] * 1000.0      # mW/mm^2 -> W/m^2
    flux = _nodal_average(mesh, kq)
    res = Result(THERMAL, mesh)
    res.fields["Temperatur"] = T
    res.fields["Wärmestrom"] = flux
    res.fields["Wärmestromdichte |q|"] = np.linalg.norm(flux, axis=1)
    reaction = K @ T - q
    q_conv = sum(h * ((iN * T[tris]).sum() - Tinf * A) for tris, iN, A, h, Tinf in conv)
    q_src = q.sum() - sum(h * Tinf * A for _, _, A, h, Tinf in conv)   # ohne Konvektionsanteil
    res.summary = {
        "Max. Temperatur": f"{T.max():.4g} °C",
        "Min. Temperatur": f"{T.min():.4g} °C",
        "Max. Wärmestromdichte": f"{res.fields['Wärmestromdichte |q|'].max():.4g} W/m²",
        "Wärmequellen": f"{q_src / 1000:.4g} W",
    }
    if conv:
        res.summary["Abgabe über Konvektion"] = f"{q_conv / 1000:.4g} W"
    if fixed:
        res.summary["Abgabe über Temperatur-RB"] = f"{-reaction[~free].sum() / 1000:.4g} W"
    return res


def warmup(log=None):
    """Kompiliert alle Numba-Kernel an einem einzelnen Element vor (einmalig,
    danach aus dem Cache), damit die erste echte Rechnung sofort startet."""
    t0 = time.perf_counter()
    corner = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float64)
    nodes = np.vstack([corner, 0.5 * (corner[el.TET_EDGES[:, 0]] + corner[el.TET_EDGES[:, 1]])])
    tets = np.arange(10, dtype=np.int64)[None, :]
    tri = np.array([[0, 1, 2, 4, 5, 6]], dtype=np.int64)
    mesh = Mesh(nodes, tets, np.ones(1, dtype=np.int32), {1: tri}, [1], [1])
    fe = FEModel(mesh, log=lambda s: None)
    p = fe.elem_props(Study())
    fe.stiffness(p)
    fe.mass(p, 3)
    fe.conductivity(p)
    fe.face_data([1])
    one = np.ones(1)
    el.tet10_volume_load(nodes, tets, one, el.TET4_P, el.TET4_W)
    el.tet10_volumes(nodes, tets, el.TET4_P, el.TET4_W)
    dT = np.zeros(10)
    el.tet10_thermal_strain_load(nodes, tets, p["Dm"], p["mi"], p["alpha"], dT, el.TET4_P, el.TET4_W)
    el.tet10_nodal_stress(nodes, tets, np.zeros(30), p["Dm"], p["mi"], p["alpha"], dT, False, el.TET_NODE_P)
    el.tet10_nodal_gradient(nodes, tets, dT, el.TET_NODE_P)
    el.tet10_min_jacobian(nodes, tets, el.TET_NODE_P)
    if log:
        log(f"Löser bereit ({time.perf_counter() - t0:.1f} s)")


def solve(fe: FEModel, study: Study, thermal: Result | None = None) -> Result:
    t0 = time.perf_counter()
    if study.kind == STATIC:
        r = solve_static(fe, study, thermal)
    elif study.kind == MODAL:
        r = solve_modal(fe, study)
    elif study.kind == THERMAL:
        r = solve_thermal(fe, study)
    else:
        raise SolverError(f"Unbekannte Analyseart {study.kind}")
    r.summary["Rechenzeit"] = f"{time.perf_counter() - t0:.2f} s"
    r.summary["Netz"] = f"{fe.mesh.n_nodes:,} Knoten, {fe.mesh.n_elements:,} Tet10-Elemente"
    return r
