"""Loeser fuer linear-statische, modale und stationaer-thermische Analysen."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla

from . import elements as el
from . import connectors as cn
from .assembly import Assembler, Pardiso
from .geometry import Mesh, _orient_face_tris
from .model import Study, BC, STATIC, MODAL, THERMAL
from .materials import infill_material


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
    connectors: list[dict] = field(default_factory=list)          # Schrauben/Naehte mit Nachweis
    t_max: float | None = None                                     # Statik: höchste Bauteiltemperatur der Temperaturlast
    nonlinear: bool = False                                        # Statik mit großer Verformung gerechnet
    steps: list = field(default_factory=list)                      # große Verformung: [(Lastanteil, U (nn,3))]
    fail: dict | None = None                                       # große Verformung: Zustand beim Versagen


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
        dkey = {}

        def d_index(key, make):
            if key not in dkey:
                dkey[key] = len(Dm)
                Dm.append(make())
            return dkey[key]

        ps = getattr(study, "printing", None)
        skin_vol = core_vol = 0.0
        mixed_el, mixed_mi, mixed_k = [], [], []   # Elemente mit Werkstoff je Integrationspunkt (Grenze Hülle/Füllung)
        frac_all = np.ones(vt.size)          # Hüllanteil (nicht gedruckt: 1 = massiv)
        infill_all = np.full(vt.size, 100.0)
        gc_info = None
        printed_vols = [int(v) for v in np.unique(vt) if study.material_for(int(v)).printed]
        if ps is not None and ps.gcode and printed_vols:
            # Druckrichtung aus dem G-Code (gilt dann für Werkstoffrichtung und Layer-Bewertung)
            lay0 = self.print_layout(printed_vols[0], np.flatnonzero(vt == printed_vols[0]), study, ps, printed_vols)
            ax = lay0["info"]["axis"]
            if ax != study.build_axis:
                self.log(f"Druckrichtung aus dem G-Code: {'XYZ'[ax]} (eingestellt war {'XYZ'[study.build_axis]})")
                study.build_axis = ax
        axis = study.build_axis
        for v in np.unique(vt):
            m = study.material_for(int(v))
            sel = np.flatnonzero(vt == v)
            props["nu"][sel] = m.nu
            props["alpha"][sel] = m.alpha
            props["printed"][sel] = m.printed and m.strength_z > 0
            if m.printed and ps is not None and not ps.solid:
                # 3D-Druck: Wände/Deck-/Bodenlagen massiv, Kern mit Füllung. Elemente an der Grenze: Steifigkeit
                # je Integrationspunkt; Masse, Festigkeit, Wärmeleitung und Spannungsrückrechnung anteilig.
                from dataclasses import replace as _rep
                from .printing import LEVELS
                lay = self.print_layout(int(v), sel, study, ps, printed_vols)
                frac_x, mixed, skin_q, infill = lay["frac"], lay["mixed"], lay["skin_q"], lay["infill"]
                pattern = lay.get("pattern") or ps.pattern
                gc_info = lay.get("info", gc_info)
                inf_pct = np.clip(np.round(infill), 0, 100)
                mats = {}

                def inf_mat(r, m=m, pattern=pattern):
                    if r not in mats:
                        mats[r] = infill_material(m, _rep(ps, infill=float(r), pattern=pattern))
                    return mats[r]

                def mix_index(sk, r, m=m):
                    return d_index((int(v), "q", sk, r), lambda: sk / 10 * m.D(axis) + (1 - sk / 10) *
                                   inf_mat(r).D(axis))

                if len(mixed):
                    sq = np.round(np.asarray(skin_q, dtype=float) * 10).astype(np.int64)      # Zehntel
                    rq = np.repeat(inf_pct[mixed][:, None], sq.shape[1], axis=1).astype(np.int64)
                    combo = sq * 1000 + rq
                    uc, inv = np.unique(combo, return_inverse=True)
                    lut = np.array([mix_index(int(c // 1000), int(c % 1000)) for c in uc], dtype=np.int64)
                    mixed_el.append(sel[mixed])
                    mixed_mi.append(lut[inv.reshape(combo.shape)])
                    klut = np.array([(c // 1000) / 10 * m.k + (1 - (c // 1000) / 10) * inf_mat(int(c % 1000)).k
                                     for c in uc])
                    mixed_k.append(klut[inv.reshape(combo.shape)])
                frac = np.round(frac_x * LEVELS) / LEVELS
                vols = self.tet_volumes[sel]
                skin_vol += float(frac_x @ vols)
                core_vol += float((1 - frac_x) @ vols)
                frac_all[sel] = frac_x
                infill_all[sel] = infill
            else:
                frac = np.ones(sel.size)
                inf_pct = np.full(sel.size, 100.0)

                def inf_mat(r, m=m):
                    return m
            pairs = np.unique(np.column_stack([frac, inf_pct]), axis=0)
            for lev, r in pairs:
                s2 = sel[(frac == lev) & (inf_pct == r)]
                a, c = float(lev), 1.0 - float(lev)
                inf = inf_mat(r)
                props["E"][s2] = a * m.E + c * inf.E
                props["rho"][s2] = a * m.rho_internal + c * inf.rho_internal
                props["k"][s2] = a * m.k + c * inf.k              # W/(m K) == mW/(mm K)
                props["fy"][s2] = a * m.yield_strength + c * inf.yield_strength
                props["sz"][s2] = (a * m.strength_z + c * inf.strength_z) if m.printed else 0.0
                props["tz"][s2] = (a * m.shear_z + c * inf.shear_z) if m.printed else 0.0
                props["mi"][s2] = d_index((int(v), "e", a, r), lambda: a * m.D(axis) + c * inf.D(axis))
        props["Dm"] = np.array(Dm)
        if mixed_el:
            props["mixed"] = np.concatenate(mixed_el)
            props["mixed_mi"] = np.ascontiguousarray(np.concatenate(mixed_mi), dtype=np.int64)
            props["mixed_k"] = np.ascontiguousarray(np.concatenate(mixed_k))
        self.print_info = None
        self.print_fields = None
        if skin_vol + core_vol > 0:
            mass = float(props["rho"] @ self.tet_volumes) * 1000      # t -> kg
            self.print_info = (skin_vol, core_vol, ps, mass, gc_info)
            self.print_fields = (frac_all, infill_all)
        return props

    @property
    def tet_volumes(self):
        if getattr(self, "_tet_vol", None) is None:
            self._tet_vol = el.tet10_volumes(self.mesh.nodes, self.mesh.tets, el.TET4_P, el.TET4_W)
        return self._tet_vol

    def print_layout(self, vol: int, sel, study, ps, printed_vols):
        """Hülle/Füllung eines Körpers: aus den Druckeinstellungen oder aus dem G-Code (zwischengespeichert)."""
        cache = self.__dict__.setdefault("_skin_cache", {})
        axis = study.build_axis
        if ps.gcode:
            from .gcode import load
            from .printing import gcode_layout
            key = ("gcode", ps.key(), tuple(printed_vols))      # Druckrichtung kommt aus dem G-Code
            if key not in cache:
                allp = np.flatnonzero(np.isin(self.mesh.tet_volume, printed_vols))
                tp = load(ps.gcode)
                lay = gcode_layout(self.mesh.nodes, self.mesh.tets[allp], axis, tp, el.TETM_P, el.TETM_W,
                                   log=self.log)
                g_frac = np.zeros(self.mesh.n_elements)
                g_inf = np.zeros(self.mesh.n_elements)
                g_frac[allp] = lay["frac"]
                g_inf[allp] = lay["infill"]
                cache[key] = (g_frac, g_inf, allp[lay["mixed"]], lay["skin_q"], lay["info"])
            g_frac, g_inf, g_mixed, g_sq, info = cache[key]
            inb = np.isin(g_mixed, sel)
            return {"frac": g_frac[sel], "infill": g_inf[sel], "mixed": np.searchsorted(sel, g_mixed[inb]),
                    "skin_q": g_sq[inb], "info": info, "pattern": info.get("pattern")}
        from .printing import skin_layout
        key = (vol, axis, ps.key())
        if key not in cache:
            cache[key] = skin_layout(self.mesh.nodes, self.mesh.tets[sel], axis, ps, el.TETM_P, el.TETM_W,
                                     log=self.log)
        frac, mixed, skin_q = cache[key]
        return {"frac": frac, "mixed": mixed, "skin_q": skin_q, "infill": np.full(sel.size, float(ps.infill))}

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
        mixed = mixed_mi = None
        if "mixed" in p:
            order = np.argsort(p["mixed"])
            mixed, mixed_mi = p["mixed"][order], p["mixed_mi"][order]
        def kern(s, e):
            out = np.empty((e - s, 30, 30))
            el.tet10_stiffness_batch(nodes, tets[s:e], p["Dm"], p["mi"][s:e],
                                     el.TET4_P, el.TET4_W, out)
            if mixed is not None:      # 3D-Druck: Elemente an der Grenze Hülle/Füllung je Integrationspunkt
                a, b = np.searchsorted(mixed, [s, e])
                if b > a:
                    sub = np.empty((b - a, 30, 30))
                    el.tet10_stiffness_qp_batch(nodes, tets[mixed[a:b]], p["Dm"], mixed_mi[a:b],
                                                el.TETM_P, el.TETM_W, sub)
                    out[mixed[a:b] - s] = sub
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
        mixed = mk = None
        if "mixed" in p:
            order = np.argsort(p["mixed"])
            mixed, mk = p["mixed"][order], p["mixed_k"][order]
        def kern(s, e):
            out = np.empty((e - s, 10, 10))
            el.tet10_scalar_batch(nodes, tets[s:e], p["k"][s:e], 0, el.TET4_P, el.TET4_W, out)
            if mixed is not None:      # 3D-Druck: Hülle/Füllung in Reihe richtig erfassen
                a, b = np.searchsorted(mixed, [s, e])
                if b > a:
                    sub = np.empty((b - a, 10, 10))
                    el.tet10_scalar_qp_batch(nodes, tets[mixed[a:b]], mk[a:b], el.TETM_P, el.TETM_W, sub)
                    out[mixed[a:b] - s] = sub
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
def _nodal_stress(mesh, p, u, dT, has_dT, nl):
    if nl:      # Cauchy-Spannung in der verformten Lage
        return el.tet10_nodal_stress_nl(mesh.nodes, mesh.tets, u, p["Dm"], p["mi"], p["alpha"],
                                        dT if has_dT else np.zeros(mesh.n_nodes), el.TET_NODE_P)
    return el.tet10_nodal_stress(mesh.nodes, mesh.tets, u, p["Dm"], p["mi"], p["alpha"], dT, has_dT, el.TET_NODE_P)


class _NonlinearStatic:
    """Große Verformung: Total-Lagrange, St. Venant–Kirchhoff, Newton-Raphson mit Laststufen.

    Last (Kräfte, vorgegebene Verschiebungen, Temperatur) wächst mit dem Lastanteil λ von 0 auf 1. Die Schrittweite
    passt sich an: wenige Iterationen -> größer, keine Konvergenz -> halbieren. Lasten bleiben richtungstreu
    (Druck wirkt in der Ausgangsrichtung der Fläche)."""
    TOL = 1e-6
    MAX_IT = 15

    def __init__(self, fe, p, f_ext, dT, Kb, free, fdofs, fvals, log):
        self.fe, self.p, self.f_ext, self.dT, self.Kb = fe, p, f_ext, dT, Kb
        self.free, self.fdofs, self.fvals, self.log = free, fdofs, fvals, log
        mesh = fe.mesh
        self.n = 3 * mesh.n_nodes
        self.miq4 = np.ascontiguousarray(np.repeat(p["mi"][:, None], len(el.TET4_W), axis=1))
        self.dofs = (3 * mesh.tets[:, :, None] + np.arange(3)).reshape(mesh.n_elements, 30)
        self.mixed = self.mixed_mi = None
        if "mixed" in p:
            o = np.argsort(p["mixed"])
            self.mixed, self.mixed_mi = p["mixed"][o], np.ascontiguousarray(p["mixed_mi"][o])
        self.steps = []
        self.iters = 0
        self.fint = None

    def system(self, u, lam):
        """Tangentensteifigkeit und innere Kräfte bei Verschiebung u und Lastanteil lam (Temperatur × lam)."""
        mesh, p = self.fe.mesh, self.p
        nodes, tets = mesh.nodes, mesh.tets
        dT = self.dT * lam
        fint = np.zeros(self.n)

        def kern(s, e):
            K = np.empty((e - s, 30, 30))
            fe_ = np.empty((e - s, 30))
            el.tet10_nl_batch(nodes, tets[s:e], u, p["Dm"], self.miq4[s:e], p["alpha"][s:e], dT,
                              el.TET4_P, el.TET4_W, K, fe_)
            if self.mixed is not None:        # 3D-Druck: Grenze Hülle/Füllung je Integrationspunkt
                a, b = np.searchsorted(self.mixed, [s, e])
                if b > a:
                    m = self.mixed[a:b]
                    K2 = np.empty((b - a, 30, 30))
                    f2 = np.empty((b - a, 30))
                    el.tet10_nl_batch(nodes, tets[m], u, p["Dm"], self.mixed_mi[a:b], p["alpha"][m], dT,
                                      el.TETM_P, el.TETM_W, K2, f2)
                    K[m - s], fe_[m - s] = K2, f2
            fint[:] += np.bincount(self.dofs[s:e].ravel(), weights=fe_.ravel(), minlength=self.n)
            return K

        K = self.fe.asm.assemble(kern, 3)
        if self.Kb is not None:                # Schrauben: lineare Federn
            K = (K + self.Kb).tocsr()
            fint += self.Kb @ u
        return K, fint

    def newton(self, u, lam):
        """Gleichgewicht bei Lastanteil lam ab Startwert u. Rückgabe (u, Iterationen) oder (None, Iterationen)."""
        free, fdofs = self.free, self.fdofs
        u = u.copy()
        u[fdofs] = lam * self.fvals
        r0 = None
        for it in range(self.MAX_IT):
            K, fint = self.system(u, lam)
            r = lam * self.f_ext - fint
            ref = max(np.linalg.norm(lam * self.f_ext[free]), np.linalg.norm(fint[fdofs]), 1e-12)
            rn = float(np.linalg.norm(r[free]))
            if rn <= self.TOL * ref:
                self.fint = fint
                return u, it
            if r0 is None:
                r0 = rn
            elif not np.isfinite(rn) or rn > 1e4 * r0:
                return None, it
            try:
                sol = Pardiso(K[free][:, free].tocsr(), positive_definite=False)
                du = sol.solve(r[free])
                sol.free()
            except Exception:
                return None, it
            if not np.isfinite(du).all():
                return None, it
            u[free] += du
        return None, self.MAX_IT

    def run(self, u_lin):
        """Laststufen 0 -> 1. u_lin (lineare Lösung) dient nur als Größenmaß."""
        u = np.zeros(self.n)
        lam, dl = 0.0, 0.25
        self.steps = [(0.0, u.copy())]
        while lam < 1.0 - 1e-12:
            lt = min(1.0, lam + dl)
            start = u.copy()
            if len(self.steps) >= 2:          # Vorhersage aus den beiden letzten Stufen
                (l0, u0), (l1, u1) = self.steps[-2], self.steps[-1]
                start = u1 + (lt - l1) / (l1 - l0) * (u1 - u0)
            un, it = self.newton(start, lt)
            self.iters += it
            if un is None:
                dl *= 0.5
                if dl < 1.0 / 512:
                    raise SolverError(f"Große Verformung: keine Lösung über {100 * lam:.0f} % der Last hinaus. Das "
                                      "Teil knickt oder schnappt dort vermutlich durch (Stabilitätsgrenze) – Last "
                                      "verringern, Bauteil versteifen oder linear rechnen.")
                continue
            lam, u = lt, un
            self.steps.append((lam, u.copy()))
            self.log(f"Laststufe {100 * lam:.0f} %: {it} Iterationen")
            if it <= 4:
                dl = min(2.0 * dl, 1.0)
        return u

    def failure_state(self, mesh, p, dT, has_dT, fy_node, axis):
        """Lastanteil, bei dem der kleinste Sicherheitsfaktor 1 erreicht, und der Zustand dort (Felder)."""
        def state(u, lam):
            tmp = Result(STATIC, mesh)
            s = _nodal_average(mesh, _nodal_stress(mesh, p, u, dT * lam, has_dT, True))
            vm = von_mises(s)
            tmp.fields["Sicherheitsfaktor"] = np.minimum(fy_node / np.maximum(vm, 1e-12), 100.0)
            if p["printed"].any():
                _layer_evaluation(tmp, mesh, p, s, vm, fy_node, axis)
            sfk = "Sicherheitsfaktor gesamt" if "Sicherheitsfaktor gesamt" in tmp.fields else "Sicherheitsfaktor"
            return tmp, s, vm, float(tmp.fields[sfk].min())

        prev = (0.0, np.inf, self.steps[0][1])
        for lam, u in self.steps[1:]:
            _, _, _, sf = state(u, lam)
            if sf < 1.0:
                # Auslastung g = 1/SF zwischen zwei Lastanteilen linear annehmen, dann nachrechnen (Sekante, eingegrenzt)
                l0, s0, u0 = prev
                g0 = 0.0 if not np.isfinite(s0) else 1.0 / s0
                l1, g1, u1 = lam, 1.0 / sf, u
                uf = None
                for _ in range(6):
                    lf = l0 + (1.0 - g0) / (g1 - g0) * (l1 - l0)
                    uf, _ = self.newton(u0 + (lf - l0) / max(l1 - l0, 1e-12) * (u1 - u0), lf)
                    if uf is None:
                        return None
                    tmp, s, vm, sff = state(uf, lf)
                    gf = 1.0 / sff
                    if abs(gf - 1.0) < 0.01:
                        break
                    if gf < 1.0:
                        l0, g0, u0 = lf, gf, uf
                    else:
                        l1, g1, u1 = lf, gf, uf
                nn = mesh.n_nodes
                U = uf.reshape(nn, 3)
                tmp.fields["Verschiebung"] = U
                tmp.fields["Verschiebung |u|"] = np.linalg.norm(U, axis=1)
                for c, ax in enumerate("XYZ"):
                    tmp.fields[f"Verschiebung {ax}"] = U[:, c]
                tmp.fields["Von-Mises-Spannung"] = vm
                pr = principal(s)
                tmp.fields["1. Hauptspannung"], tmp.fields["3. Hauptspannung"] = pr[:, 0], pr[:, 2]
                for c, nm in enumerate(["σxx", "σyy", "σzz", "τxy", "τyz", "τzx"]):
                    tmp.fields[nm] = s[:, c]
                return {"lam": lf, "fields": tmp.fields}
            prev = (lam, sf, u)
        return None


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
    f_th = None
    b_th = None
    T_hi = None
    for b in study.bcs:
        if not b.enabled:
            continue
        if b.kind == "force":
            tris, iN, iNn, area = force_patch(fe, b)
            A = area.sum()
            for c, F in enumerate(force_vector(b, iNn)):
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
            b_th = b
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
        if "mixed" in p:     # gleiche Werkstoffverteilung wie in der Steifigkeit, sonst Scheinspannungen
            mx = p["mixed"]
            fth[mx] = el.tet10_thermal_strain_load_qp(mesh.nodes, mesh.tets[mx], p["Dm"], p["mixed_mi"],
                                                      p["alpha"][mx], dT, el.TETM_P, el.TETM_W)
        T_hi = float((dT + (b_th.value2 if b_th is not None else 0.0)).max())
        res.t_max = T_hi
        f_th = np.zeros(n)
        np.add.at(f_th, (3 * mesh.tets[:, :, None] + np.arange(3)).reshape(mesh.n_elements, 30).ravel(),
                  fth.ravel())
        f += f_th

    bolts = bolt_data(fe, study)
    Kb = None
    if bolts:
        Kb = bolt_matrix(bolts, n)
        K = (K + Kb).tocsr()
        for B in bolts:
            if B["Fv"]:
                np.add.at(f, B["dofs"], B["f"])
        log(f"{len(bolts)} Schraube(n) gekoppelt")

    fixed, owner = fe.structural_constraints(study)
    if not fixed:
        raise SolverError("Keine Lagerung definiert - das Bauteil kann sich frei bewegen.")
    nl = bool(getattr(study, "nonlinear", False))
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
    f_ext = f - f_th if f_th is not None else f            # große Verformung: Wärmedehnung steckt in den inneren Kräften
    dT0 = dT if dT is not None else np.zeros(nn)
    if nl:
        t0 = time.perf_counter()
        nls = _NonlinearStatic(fe, p, f_ext, dT0, Kb, free, fdofs, fvals, log)
        u = nls.run(u)
        res.nonlinear = True
        res.steps = [(lam, uu.reshape(nn, 3).copy()) for lam, uu in nls.steps]
        log(f"Große Verformung: {len(nls.steps) - 1} Laststufen, {nls.iters} Newton-Iterationen "
            f"({time.perf_counter() - t0:.1f} s)")
    if not np.isfinite(u).all() or np.abs(u).max() > 1e6 * max(np.ptp(mesh.nodes, axis=0)):
        raise SolverError("Unplausible Verschiebungen - das Bauteil ist vermutlich nicht vollständig gelagert.")

    # Reaktionen je Lager
    r = (nls.fint - f_ext) if nl else (K @ u - f)
    for dof, i in owner.items():
        name = study.bcs[i].label()
        res.reactions.setdefault(name, np.zeros(3))[dof % 3] += r[dof]

    t0 = time.perf_counter()
    S = _nodal_stress(mesh, p, u, dT0, dT is not None, nl)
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
    if res.t_max is not None:
        res.summary["Bauteiltemperatur max."] = f"{res.t_max:.4g} °C"
    if nl:
        res.summary["Rechnung"] = (f"Große Verformung (geometrisch nichtlinear), {len(nls.steps) - 1} Laststufen, "
                                   f"{nls.iters} Iterationen")
        sfk = "Sicherheitsfaktor gesamt" if "Sicherheitsfaktor gesamt" in res.fields else "Sicherheitsfaktor"
        if res.fields[sfk].min() < 1.0:
            res.fail = nls.failure_state(mesh, p, dT0, dT is not None, fy_node, study.build_axis)
            if res.fail:
                res.summary["Versagen bei"] = f"{100 * res.fail['lam']:.3g} % der Last (große Verformung)"
    for B in bolts:
        _bolt_evaluation(res, B, u)
    for b in study.bcs:
        if b.enabled and b.kind == "weld":
            _weld_evaluation(res, mesh, b, S)
    return res


# ================================================================ Kraft-Angriff
def force_patch(fe: FEModel, b: BC):
    """Flaechenstueck, auf das eine Kraft verteilt wird: ganze Flaechen oder
    (Punktlast) alle Oberflaechendreiecke im Einflussradius um den Punkt."""
    if b.apply != "point":
        tris, iN, iNn, _, area = fe.face_data(b.faces)
        return tris, iN, iNn, area
    mesh = fe.mesh
    faces = b.faces or [f for f in mesh.face_tris if len(mesh.face_vols.get(f, [0])) <= 1]
    tris, iN, iNn, _, area = fe.face_data(faces)
    P = np.asarray(b.point, dtype=float)
    cen = mesh.nodes[tris[:, :3]].mean(axis=1)
    d = np.linalg.norm(cen - P, axis=1)
    r = b.radius if b.radius > 0 else 2.5 * float(np.sqrt(np.median(area)))
    sel = d <= r
    if not sel.any():
        sel = d == d.min()
    return tris[sel], iN[sel], iNn[sel], area[sel]


def force_vector(b: BC, iNn=None) -> np.ndarray:
    """Gesamtkraftvektor [N] nach gewaehlter Richtungsdefinition."""
    if b.dir_mode == "vector":
        v = np.asarray(b.dvec, dtype=float)
        nv = np.linalg.norm(v)
        if nv == 0:
            raise SolverError(f"{b.label()}: Richtungsvektor ist (0, 0, 0).")
        return b.magnitude * v / nv
    if b.dir_mode == "normal":
        if iNn is None:
            raise SolverError(f"{b.label()}: keine Fläche für die Normalenrichtung.")
        nv = iNn.sum(axis=(0, 1))
        if np.linalg.norm(nv) < 1e-12:
            raise SolverError(f"{b.label()}: Flächennormale nicht eindeutig (z. B. ganze Bohrung gewählt).")
        return -b.magnitude * nv / np.linalg.norm(nv)     # in die Flaeche hinein
    return np.array([b.fx, b.fy, b.fz], dtype=float)


# ==================================================================== Schrauben
# Modell: Timoshenko-Balken (Schaft, Spannungsquerschnitt As) zwischen zwei
# Masterpunkten. Jeder Masterpunkt ist verteilend an seine Flaechen gekoppelt
# (RBE3): Verschiebung = gewichtetes Mittel, Rotation = Ausgleichsrotation der
# Flaechenknoten. Damit traegt die Schraube Laengs-, Quer-, Biege- und Torsions-
# lasten, ohne die Flaechen kuenstlich zu versteifen.
MAX_BOLT_NODES = 1200


def _cross_mat(r):
    """(m,3) -> (m,3,3) mit [r]x u = r x u."""
    Z = np.zeros((r.shape[0], 3, 3))
    Z[:, 0, 1], Z[:, 0, 2] = -r[:, 2], r[:, 1]
    Z[:, 1, 0], Z[:, 1, 2] = r[:, 2], -r[:, 0]
    Z[:, 2, 0], Z[:, 2, 1] = -r[:, 1], r[:, 0]
    return Z


def _face_coupling(fe: FEModel, faces):
    """Knoten, Gewichte (Summe 1), Schwerpunkt und Kopplungsmatrix (6, 3m):
    [u_master; theta_master] = T u_knoten."""
    tris, iN, _, _, _ = fe.face_data(faces)
    nodes, inv = np.unique(tris.ravel(), return_inverse=True)
    w = np.bincount(inv, weights=iN.ravel(), minlength=nodes.size)
    keep = np.abs(w) > 1e-9 * np.abs(w).max()
    nodes, w = nodes[keep], w[keep]
    w = w / w.sum()
    X = fe.mesh.nodes[nodes]
    c = w @ X
    r = X - c
    J = (w[:, None, None] * (np.einsum("ij,ij->i", r, r)[:, None, None] * np.eye(3)
                             - np.einsum("ia,ib->iab", r, r))).sum(0)
    J += np.eye(3) * 1e-9 * max(np.trace(J), 1e-12)
    Ji = np.linalg.inv(J)
    m = nodes.size
    T = np.zeros((6, 3 * m))
    for k in range(3):
        T[k, k::3] = w
    C = np.einsum("ab,ibc->iac", Ji, w[:, None, None] * _cross_mat(r))   # (m,3,3)
    T[3:, :] = C.transpose(1, 0, 2).reshape(3, 3 * m)
    return nodes, c, T


def _beam_local(E, G, A, I, L):
    """12x12 Timoshenko-Balken, lokale x-Achse = Schraubenachse."""
    J = 2 * I
    phi = 12 * E * I / (0.9 * G * A * L ** 2)
    a = 12 * E * I / (L ** 3 * (1 + phi))
    b = 6 * E * I / (L ** 2 * (1 + phi))
    c = (4 + phi) * E * I / (L * (1 + phi))
    d = (2 - phi) * E * I / (L * (1 + phi))
    k = np.zeros((12, 12))
    ea, gj = E * A / L, G * J / L
    k[0, 0] = k[6, 6] = ea
    k[0, 6] = -ea
    k[3, 3] = k[9, 9] = gj
    k[3, 9] = -gj
    # Biegung in x-y (v, theta_z)
    k[1, 1] = k[7, 7] = a
    k[1, 7] = -a
    k[1, 5] = k[1, 11] = b
    k[5, 7] = k[7, 11] = -b
    k[5, 5] = k[11, 11] = c
    k[5, 11] = d
    # Biegung in x-z (w, theta_y)
    k[2, 2] = k[8, 8] = a
    k[2, 8] = -a
    k[2, 4] = k[2, 10] = -b
    k[4, 8] = k[8, 10] = b
    k[4, 4] = k[10, 10] = c
    k[4, 10] = d
    return np.triu(k) + np.triu(k, 1).T


def bolt_data(fe: FEModel, study: Study) -> list[dict]:
    out = []
    for b in study.bcs:
        if not b.enabled or b.kind != "bolt":
            continue
        if not b.faces or not b.faces2:
            raise SolverError(f"{b.label()}: Kopfseite und Mutterseite brauchen je mindestens eine Fläche.")
        if set(b.faces) & set(b.faces2):
            raise SolverError(f"{b.label()}: Kopf- und Mutterseite dürfen nicht dieselbe Fläche enthalten.")
        nA, cA, TA = _face_coupling(fe, b.faces)
        nB, cB, TB = _face_coupling(fe, b.faces2)
        if nA.size + nB.size > MAX_BOLT_NODES:
            raise SolverError(f"{b.label()}: Flächen zu groß ({nA.size + nB.size} Knoten). Bitte nur die Bohrungs- "
                              "oder Auflageflächen der Schraube wählen, nicht ganze Bauteilseiten.")
        bp = cn.bolt_props(b.bolt_size, b.bolt_grade)
        axis = cB - cA
        L = float(np.linalg.norm(axis))
        if L < 0.25 * bp["d"]:
            _, nrm = cn.faces_centroid(fe.mesh, b.faces)
            axis = -nrm
            L = bp["d"]
        nv = axis / np.linalg.norm(axis)
        e1 = np.cross(nv, [1.0, 0, 0] if abs(nv[0]) < 0.9 else [0, 1.0, 0])
        e1 /= np.linalg.norm(e1)
        R = np.vstack([nv, e1, np.cross(nv, e1)])                 # global -> lokal
        Lam = np.kron(np.eye(4), R)
        E, As = bp["E"], bp["As"]
        G = E / 2.6
        ds = np.sqrt(4 * As / np.pi)
        I = np.pi * ds ** 4 / 64
        kl = _beam_local(E, G, As, I, max(L, 0.5 * bp["d"]))
        Kg = Lam.T @ kl @ Lam
        # Gesamt-Kopplung: q (12) = T u  mit q = [uA, thA, uB, thB]
        mA = nA.size
        T = np.zeros((12, 3 * (mA + nB.size)))
        T[:6, :3 * mA] = TA
        T[6:, 3 * mA:] = TB
        nodes = np.concatenate([nA, nB])
        dofs = (3 * nodes[:, None] + np.arange(3)).ravel()
        Fv = (b.preload if b.preload > 0 else cn.default_preload(b.bolt_size, b.bolt_grade)) \
            if b.preload_on and study.kind == STATIC else 0.0
        fq = np.zeros(12)
        fq[0:3], fq[6:9] = Fv * nv, -Fv * nv                     # zieht die Seiten zusammen
        out.append(dict(b=b, dofs=dofs, T=T, Kg=Kg, kl=kl, Lam=Lam, n=nv, L=L, props=bp,
                        cA=cA, cB=cB, Fv=Fv, f=T.T @ fq, k_ax=E * As / max(L, 0.5 * bp["d"]),
                        W=np.pi * ds ** 3 / 32))
    return out


def bolt_matrix(bolts, n):
    rows, cols, vals = [], [], []
    for B in bolts:
        Kc = B["T"].T @ B["Kg"] @ B["T"]
        d = B["dofs"].astype(np.int32)
        rows.append(np.repeat(d, d.size))
        cols.append(np.tile(d, d.size))
        vals.append(Kc.ravel())
    return sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n))


def _bolt_evaluation(res: Result, B, u):
    b, bp, nv = B["b"], B["props"], B["n"]
    q = B["T"] @ u[B["dofs"]]
    fl = B["kl"] @ (B["Lam"] @ q)                                # Stabendkraefte lokal
    N = B["k_ax"] * float((q[6:9] - q[0:3]) @ nv) + B["Fv"]       # Zug positiv
    Q = float(np.hypot(fl[1], fl[2]))
    Mb = float(max(np.hypot(fl[4], fl[5]), np.hypot(fl[10], fl[11])))
    Mt = abs(float(fl[3]))
    sig = max(N, 0.0) / bp["As"] + Mb / B["W"]
    tau = Q / bp["As"] + Mt / (2 * B["W"])
    sv = float(np.sqrt(sig ** 2 + 3 * tau ** 2))
    sf = min(bp["Rp"] / sv, 100.0) if sv > 1e-12 else 100.0
    name = f"{b.label()} ({b.bolt_size} {b.bolt_grade})"
    details = [("σv / Rp0,2", f"{sv:.4g} / {bp['Rp']:.0f} MPa"),
               ("Längskraft", f"{N:.4g} N" + ("  (Druck)" if N < 0 else "")),
               ("Querkraft", f"{Q:.4g} N"),
               ("Biegemoment", f"{Mb:.4g} Nmm"),
               ("Torsion", f"{Mt:.4g} Nmm")]
    if B["Fv"]:
        details.append(("Vorspannkraft", f"{B['Fv']:.4g} N"))
    res.summary[name] = f"SF {sf:.3g}"
    res.connectors.append(dict(type="bolt", name=name, a=B["cA"], b=B["cB"], d=bp["d"], sf=sf,
                               N=N, Q=Q, Mb=Mb, sv=sv, details=details))


# =============================================================== Schweissnaehte
def _weld_evaluation(res: Result, mesh: Mesh, b: BC, S):
    if len(b.volumes) < 2 or b.volumes[0] == b.volumes[1]:
        raise SolverError(f"{b.label()}: zwei verschiedene Körper wählen.")
    va, vb = b.volumes[:2]
    faces = mesh.interface_faces(va, vb)
    if not faces:
        raise SolverError(f"{b.label()}: Körper {va} und {vb} berühren sich nicht. Für eine Schweißnaht "
                          "müssen die Teile im CAD flächig aneinanderliegen.")
    maskA = mesh.tet_volume == va
    tetsA = mesh.tets[maskA]
    nn = mesh.n_nodes
    idx = tetsA.ravel()
    flat = S[maskA].reshape(-1, 6)
    cnt = np.maximum(np.bincount(idx, minlength=nn), 1).astype(float)
    sA = np.stack([np.bincount(idx, weights=flat[:, j], minlength=nn) for j in range(6)], axis=1) / cnt[:, None]

    tri = np.vstack([mesh.face_tris[f] for f in faces if f in mesh.face_tris]).copy()
    _orient_face_tris(mesh.nodes, tetsA, {0: tri})              # Normale aus Koerper A heraus
    _, iNn, _, area = el.tri6_integrals(mesh.nodes, tri, el.TRI_P, el.TRI_W)
    s = sA[tri]                                                  # (nt,6,6 Voigt)
    T = np.empty(s.shape[:2] + (3, 3))
    T[..., 0, 0], T[..., 1, 1], T[..., 2, 2] = s[..., 0], s[..., 1], s[..., 2]
    T[..., 0, 1] = T[..., 1, 0] = s[..., 3]
    T[..., 1, 2] = T[..., 2, 1] = s[..., 4]
    T[..., 0, 2] = T[..., 2, 0] = s[..., 5]
    t = np.einsum("tiab,tib->tia", T, iNn)                       # Knotenkraefte
    F = t.sum(axis=(0, 1))

    mid, seg_len, poly = cn.perimeter_segments(mesh.nodes, tri)
    Lp = float(seg_len.sum())
    Lw = b.weld_len if b.weld_len > 0 else Lp
    scale = Lw / Lp
    a = b.weld_a
    cw = (mid * seg_len[:, None]).sum(0) / Lp
    M = np.cross(mesh.nodes[tri] - cw, t).sum(axis=(0, 1))
    nw = iNn.sum(axis=(0, 1))
    nw /= np.linalg.norm(nw)
    e1 = np.cross(nw, [1.0, 0, 0] if abs(nw[0]) < 0.9 else [0, 1.0, 0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(nw, e1)
    r = mid - cw
    r1, r2 = r @ e1, r @ e2
    Aw = a * Lw
    I1 = scale * a * (seg_len * r2 ** 2).sum() + 1e-30          # um e1
    I2 = scale * a * (seg_len * r1 ** 2).sum() + 1e-30          # um e2
    Ip = I1 + I2
    N = float(F @ nw)
    Q = float(np.linalg.norm(F - N * nw))
    Mb1, Mb2, Mt = float(M @ e1), float(M @ e2), float(M @ nw)
    sigma = abs(N) / Aw + abs(Mb1) * np.abs(r2).max() / I1 + abs(Mb2) * np.abs(r1).max() / I2
    tau = Q / Aw + abs(Mt) * np.sqrt(r1 ** 2 + r2 ** 2).max() / Ip
    fd, ftxt = cn.weld_strength(b.weld_metal, b.weld_type)
    if b.weld_type == "butt":
        sv = float(np.sqrt(sigma ** 2 + 3 * tau ** 2))
    else:
        sv = float(np.sqrt(sigma ** 2 + tau ** 2))
    sf = min(fd / sv, 100.0) if sv > 1e-12 else 100.0
    name = f"{b.label()} ({cn.WELD_TYPES[b.weld_type]}, a={a:g} mm)"
    details = [("Ausnutzung", f"{sv / fd:.0%}"),
               ("Nahtspannung σ_w", f"{sv:.4g} MPa"),
               ("Grenzwert", ftxt),
               ("Nahtlänge", f"{Lw:.4g} mm"),
               ("Normalkraft", f"{N:.4g} N"),
               ("Querkraft", f"{Q:.4g} N"),
               ("Biegemoment", f"{np.hypot(Mb1, Mb2):.4g} Nmm"),
               ("Torsion", f"{abs(Mt):.4g} Nmm")]
    res.summary[name] = f"SF {sf:.3g}"
    res.connectors.append(dict(type="weld", name=name, lines=poly, sf=sf, sv=sv, N=N, Q=Q, details=details))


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
    bolts = bolt_data(fe, study)
    if bolts:
        K = (K + bolt_matrix(bolts, n)).tocsr()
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
    miq = np.zeros((1, len(el.TETM_W)), dtype=np.int64)          # 3D-Druck: Werkstoff je Integrationspunkt
    el.tet10_stiffness_qp_batch(nodes, tets, p["Dm"], miq, el.TETM_P, el.TETM_W, np.empty((1, 30, 30)))
    el.tet10_scalar_qp_batch(nodes, tets, np.ones((1, len(el.TETM_W))), el.TETM_P, el.TETM_W, np.empty((1, 10, 10)))
    el.tet10_thermal_strain_load_qp(nodes, tets, p["Dm"], miq, p["alpha"], dT, el.TETM_P, el.TETM_W)
    miq4 = np.zeros((1, len(el.TET4_W)), dtype=np.int64)        # große Verformung
    el.tet10_nl_batch(nodes, tets, np.zeros(30), p["Dm"], miq4, p["alpha"], dT, el.TET4_P, el.TET4_W,
                      np.empty((1, 30, 30)), np.empty((1, 30)))
    el.tet10_nodal_stress_nl(nodes, tets, np.zeros(30), p["Dm"], p["mi"], p["alpha"], dT, el.TET_NODE_P)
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
    info = getattr(fe, "print_info", None)
    if info:
        skin, core, ps, mass, gc = info
        tot = skin + core
        share = f"Hülle {100 * skin / tot:.0f} %, Füllung {100 * core / tot:.0f} % des Volumens"
        if gc:
            r.summary["3D-Druck"] = f"G-Code {gc['name']} ({gc['describe']}) · {share}, Fülldichte Ø {gc['r_glob']:.0f} %"
            r.summary["G-Code-Lage"] = (f"Druckrichtung {'XYZ'[gc['axis']]}, {gc['align']}, Außenwand {gc['score']:.2f} mm von der Oberfläche (Median)"
                                        + ("  – passt NICHT zum Modell, Ergebnis unbrauchbar" if gc["score"] > 0.6
                                           else ""))
            m0 = next((m for m in [*study.materials.values(), study.default_material] if m.printed),
                      study.default_material)
            r.summary["Masse laut G-Code"] = f"{gc['vol_gcode'] * m0.rho * 1e-6:.4g} g (ohne Stützen, Schürze)"
        else:
            r.summary["3D-Druck"] = f"{ps.describe()} · {share}"
        r.summary["Masse gedruckt"] = f"{mass * 1000:.4g} g"
        if fe.print_fields is not None and r.fields:
            fr, inf = fe.print_fields
            nod = _nodal_average(fe.mesh, np.repeat(np.column_stack([fr, inf])[:, None, :], 10, axis=1))
            r.fields["3D-Druck: Hüllanteil"] = 100 * nod[:, 0]
            r.fields["3D-Druck: Fülldichte"] = nod[:, 1]
    r.summary["Rechenzeit"] = f"{time.perf_counter() - t0:.2f} s"
    r.summary["Netz"] = f"{fe.mesh.n_nodes:,} Knoten, {fe.mesh.n_elements:,} Tet10-Elemente"
    return r
