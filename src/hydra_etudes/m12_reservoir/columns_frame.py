"""M4 v2 — Elevated tank on columns + bracing rings: PyNite 3D frame (spec_M12 §1.1, step N1).

Model: n circular columns on a circle (vertical or with a batter), k bracing rings of beams,
the ring beam under the tank (= bottom ring beam of M2) at the frame top and radial beams to a
centre node. The tank is a rigid diaphragm: ring beam under the tank and radial beams get
E x `top_rigidity_factor` (columns.yaml). Column bases fixed or pinned (columns.yaml).
Loads come from M3 and are those of the shaft (m4_structure._build_model): container, water and
live loads on the ring beam, staging weights (M2 elements) on their members, wind slices of M3
(columns share the slices of their height; above the frame top: force + moment at the centre
node), Housner impulsive / convective / empty-tank forces at their heights (centre node, SRSS
as for the shaft). Every combination of combinations.yaml, cases EMPTY / FULL, in two
directions: 0 (towards a column) and 180/n degrees (between two columns).

Results: member end forces (N, V = |Vy, Vz|, M = |My, Mz|, biaxial resultant), envelopes per
beam group, column (N, M) pairs for the RC design, base reactions per column (foundations,
uplift of the windward column), panel drifts and P-Delta sensitivity theta (EC8), lowest panel
regularity (no soft storey), column buckling lengths between rings, top displacement, modal
periods (PyNite) checked against T = 2 pi sqrt(m / K) of M3 (K = this frame, fed to Housner).

PyNite facts (PyNiteFEA 3.2.1, checked on the hand portal of ref_08): Y is vertical; a member's
local end force vector f(combo) = [Fx, Fy, Fz, Mx, My, Mz] at i then at j, Fx_i > 0 in
compression; global loads "FX", "FY", "FZ"; node moment of a force F applied e above the node:
MZ = -e FX, MX = +e FZ. Units: kN, m, kPa.
"""

from __future__ import annotations

import math
import time
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel

from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import ColumnsGeometry
from hydra_etudes.m3_loads import LoadsResult
from hydra_etudes.m4_structure import (
    FECheckRow,
    Reaction,
    SectionRow,
    StructureResult,
    _build_model,
    _vm,
)
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
Kind = Literal["column", "brace", "ring", "radial"]
CASES = ("EMPTY", "FULL")


# --------------------------------------------------------------------------- #
# Frame description (pure)
# --------------------------------------------------------------------------- #


class FrameNode(BaseModel):
    name: str
    x: float
    y: float  # vertical (level z of the study)
    z: float


class FrameMember(BaseModel):
    name: str
    i: str
    j: str
    kind: Kind
    level: int  # panel (columns, from 0 at the base) or ring number (braces, from 1)
    column: int  # column index (columns), first column of the span (beams)
    section: str
    rigid: bool  # E x top_rigidity_factor (tank diaphragm)


class Frame(BaseModel):
    n: int
    levels_z_m: list[float]  # base, rings, top
    nodes: list[FrameNode]
    members: list[FrameMember]
    sections: dict[str, dict[str, float]]  # name -> A, Iy, Iz, J
    base_fixed: bool

    def member(self, name: str) -> FrameMember:
        return next(m for m in self.members if m.name == name)

    def of_kind(self, kind: Kind) -> list[FrameMember]:
        return [m for m in self.members if m.kind == kind]


def circle_section(d: float) -> dict[str, float]:
    i = PI * d**4 / 64
    return {"A": PI * d**2 / 4, "Iy": i, "Iz": i, "J": 2 * i}


def rect_section(b: float, h: float) -> dict[str, float]:
    """b horizontal, h vertical: Iz = b h^3 / 12 (bending in the vertical plane of a horizontal
    PyNite member); J of a rectangle (Saint-Venant, Roark): a b^3 (1/3 - 0.21 r (1 - r^4 / 12))."""
    a, c = max(b, h), min(b, h)
    r = c / a
    j = a * c**3 * (1 / 3 - 0.21 * r * (1 - r**4 / 12))
    return {"A": b * h, "Iy": h * b**3 / 12, "Iz": b * h**3 / 12, "J": j}


def _ring_frame(
    n: int,
    levels: Sequence[float],
    radius_at: Any,
    column: dict[str, float],
    ring: dict[str, float],
    brace: dict[str, float] | None,
    radial: dict[str, float],
    base_fixed: bool,
) -> Frame:
    """n columns at angles 2 pi i / n (column 0 on +X); nodes at every level; braces at the
    intermediate levels; ring beam + radial beams (rigid) at the top to a centre node C."""
    nodes: list[FrameNode] = []
    names: list[list[str]] = []
    top = len(levels) - 1
    for p, y in enumerate(levels):
        row = []
        for i in range(n):
            a = 2 * PI * i / n
            r = radius_at(y)
            tag = "B" if p == 0 else ("T" if p == top else f"L{p}_")
            name = f"{tag}{i}"
            nodes.append(FrameNode(name=name, x=r * math.cos(a), y=y, z=r * math.sin(a)))
            row.append(name)
        names.append(row)
    nodes.append(FrameNode(name="C", x=0.0, y=levels[-1], z=0.0))
    members: list[FrameMember] = []
    for i in range(n):
        for p in range(top):
            members.append(FrameMember(name=f"COL{i}_P{p}", i=names[p][i], j=names[p + 1][i],
                                       kind="column", level=p, column=i, section="column",
                                       rigid=False))  # fmt: skip
    for p in range(1, top):
        for i in range(n):
            members.append(FrameMember(name=f"BR{p}_{i}", i=names[p][i], j=names[p][(i + 1) % n],
                                       kind="brace", level=p, column=i, section="brace",
                                       rigid=False))  # fmt: skip
    for i in range(n):
        members.append(FrameMember(name=f"RING{i}", i=names[top][i], j=names[top][(i + 1) % n],
                                   kind="ring", level=top, column=i, section="ring", rigid=True))  # fmt: skip
        members.append(FrameMember(name=f"RAD{i}", i=names[top][i], j="C", kind="radial",
                                   level=top, column=i, section="radial", rigid=True))  # fmt: skip
    sections = {"column": column, "ring": ring, "radial": radial}
    if brace is not None:
        sections["brace"] = brace
    return Frame(n=n, levels_z_m=list(levels), nodes=nodes, members=members, sections=sections,
                 base_fixed=base_fixed)  # fmt: skip


def frame_of(geom: ColumnsGeometry, ccfg: Mapping[str, Any]) -> Frame:
    """Frame of a columns geometry (M2)."""
    levels = [geom.z_base_m, *geom.bracing_z_m, geom.z_frame_top_m]
    radial = rect_section(geom.radial_b_m, geom.radial_h_m)
    return _ring_frame(
        geom.n_columns, levels, geom.radius_at, circle_section(geom.column_d_m),
        rect_section(geom.ring_b_m, geom.ring_h_m), rect_section(geom.brace_b_m, geom.brace_h_m),
        radial, ccfg["base_fixity"] == "fixed",
    )  # fmt: skip


def length(frame: Frame, m: FrameMember) -> float:
    a = next(n for n in frame.nodes if n.name == m.i)
    b = next(n for n in frame.nodes if n.name == m.j)
    return math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))


def build_fe(frame: Frame, e_kpa: float, poisson: float, rigid_factor: float) -> Any:
    """PyNite model of the frame: materials C (real) and R (rigid, E x factor), no self weight
    (weights are applied as loads, from M2 / M3)."""
    from Pynite import FEModel3D

    fe = FEModel3D()
    for nd in frame.nodes:
        fe.add_node(nd.name, nd.x, nd.y, nd.z)
    g = e_kpa / (2 * (1 + poisson))
    fe.add_material("C", E=e_kpa, G=g, nu=poisson, rho=0.0)
    fe.add_material("R", E=e_kpa * rigid_factor, G=g * rigid_factor, nu=poisson, rho=0.0)
    for name, s in frame.sections.items():
        fe.add_section(name, A=s["A"], Iy=s["Iy"], Iz=s["Iz"], J=s["J"])
    for m in frame.members:
        fe.add_member(m.name, m.i, m.j, "R" if m.rigid else "C", m.section)
    rot = frame.base_fixed
    for nd in frame.nodes:
        if nd.name.startswith("B"):
            fe.def_support(nd.name, True, True, True, rot, rot, rot)
    return fe


def end_forces(fe: Any, member: str, combo: str) -> np.ndarray:
    """Local end force vector (12) of a member: [Fx, Fy, Fz, Mx, My, Mz] at i, then at j."""
    return np.asarray(fe.members[member].f(combo), dtype=float).ravel()


def nvm(f: np.ndarray) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """(N, V, M) at end i and at end j; N > 0 in compression, V and M biaxial resultants."""
    return (
        (float(f[0]), float(math.hypot(f[1], f[2])), float(math.hypot(f[4], f[5]))),
        (float(-f[6]), float(math.hypot(f[7], f[8])), float(math.hypot(f[10], f[11]))),
    )


# --------------------------------------------------------------------------- #
# Hand portal (ref_08 columns_portal)
# --------------------------------------------------------------------------- #


def portal(
    n_columns: int,
    height_m: float,
    H_top_kn: float,
    *,
    base: str = "fixed",
    top: str = "rigid_ring",
    vertical: bool = True,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[dict[str, float], list[CalcStep]]:
    """n vertical columns of height h, rigid ring at the top, horizontal force H at the centre.
    Hand values: V = H / n per column, M = V h / 2 at the base (fixed base, no top rotation)."""
    cfgs = cfgs or {}
    cc = cfgs.get("columns") or load_config("columns")
    if top != "rigid_ring" or not vertical:
        raise NotImplementedError("portal: rigid ring and vertical columns only")
    if base not in ("fixed", "pinned"):
        raise ValueError(f"unknown base {base!r}")
    mat = cfgs.get("materials") or load_config("materials")
    poisson = (cfgs.get("structure") or load_config("structure"))["poisson"]
    pc = cc["portal_check"]
    rec = Recorder("M4", "spec_M12 §1.1")
    e_kpa = float(bael91.eij(mat=mat).value) * 1000
    ring = rect_section(cc["brace"]["b_m"], cc["brace"]["h_m"])
    frame = _ring_frame(n_columns, [0.0, height_m], lambda y: pc["radius_m"],
                        circle_section(pc["column_d_m"]), ring, None, ring, base == "fixed")  # fmt: skip
    fe = build_fe(frame, e_kpa, poisson, cc["top_rigidity_factor"])
    fe.add_node_load("C", "FX", H_top_kn, case="H")
    fe.add_load_combo("H", {"H": 1.0})
    fe.analyze(check_statics=False)
    ends = [nvm(end_forces(fe, m.name, "H")) for m in frame.of_kind("column")]
    v = rec("PORTAL.V", "9.5.2", "Effort tranchant par poteau (portique, PyNite)",
            "V = max(V_i)", {f"V_{k}": e[0][1] for k, e in enumerate(ends)},
            lambda **kw: max(kw.values()), "kN", note=f"hand: H / n = {H_top_kn / n_columns:.3g} kN")  # fmt: skip
    m = rec("PORTAL.M_base", "9.5.2", "Moment en pied de poteau (portique, PyNite)",
            "M = max(M_i)", {f"M_{k}": e[0][2] for k, e in enumerate(ends)},
            lambda **kw: max(kw.values()), "kNm",
            note="hand (fixed base, rigid top): V h / 2")  # fmt: skip
    return {"shear_per_column_kN": v, "moment_base_kNm": m}, rec.steps


# --------------------------------------------------------------------------- #
# Lateral stiffness (before M3: fed to Housner)
# --------------------------------------------------------------------------- #


def _ctx(cfgs: Mapping[str, Mapping[str, Any]] | None) -> dict[str, Any]:
    cfgs = cfgs or {}

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    mat = cfg("materials")
    return {
        "cc": cfg("columns"), "scfg": cfg("structure"), "mat": mat, "cfg": cfg,
        "e_kpa": float(bael91.eij(mat=mat).value) * 1000,
    }  # fmt: skip


def lateral_stiffness(
    geom: ColumnsGeometry, *, cfgs: Mapping[str, Mapping[str, Any]] | None = None
) -> tuple[float, list[CalcStep]]:
    """K = F / dx of the centre node under a horizontal force F (columns.yaml), direction 0.
    Same frame as analyze_columns; E = Eij (BAEL, as M3)."""
    c = _ctx(cfgs)
    frame = frame_of(geom, c["cc"])
    fe = build_fe(frame, c["e_kpa"], c["scfg"]["poisson"], c["cc"]["top_rigidity_factor"])
    f_u = c["cc"]["lateral_unit_load_kn"]
    fe.add_node_load("C", "FX", f_u, case="UNIT")
    fe.add_load_combo("UNIT", {"UNIT": 1.0})
    fe.analyze(check_statics=False)
    rec = Recorder("M4", "spec_M12 §1.1")
    dx = rec("COL.dx_unit", "9.5.3", "Déplacement de la cuve sous une force horizontale (PyNite)",
             "dx = DX_C", {"DX_C": float(fe.nodes["C"].DX["UNIT"])}, lambda DX_C: abs(DX_C), "m",
             "PyNite linear analysis", note=f"F = {f_u:g} kN at the centre node (frame top)")  # fmt: skip
    k = rec("COL.K", "9.5.3", "Raideur latérale du portique de poteaux",
            "K = F / dx", {"F": f_u, "dx": dx}, lambda F, dx: F / dx, "kN/m",
            note="used by M3 instead of 3EI/L^3 (periods, Housner)")  # fmt: skip
    return k, rec.steps


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #


class ColumnPair(BaseModel):
    """(N, M) at a column end, for the RC design (M5) and the lowest panel."""

    combination: str
    type: str
    case: str
    direction: int
    member: str
    panel: int
    N_kn: float  # compression > 0
    V_kn: float
    M_knm: float  # biaxial resultant


class BeamEnvelope(BaseModel):
    group: str  # ring, radial, brace_<j>
    type: str  # ELU, ELS, ACC
    M_max_knm: float
    V_max_kn: float
    N_max_kn: float  # compression
    N_min_kn: float  # tension < 0
    T_max_knm: float  # torsion (reported, not designed: joints detailing)
    combination: str  # of M_max
    length_m: float  # span (node to node)


class BaseRow(BaseModel):
    """Reaction at a column base, frame axes: N up = compression in the column."""

    combination: str
    type: str
    case: str
    direction: int
    column: int
    N_kn: float
    Hx_kn: float
    Hz_kn: float
    Mx_knm: float
    Mz_knm: float


class PanelRow(BaseModel):
    panel: int  # 0 = lowest
    z_bottom_m: float
    z_top_m: float
    l0_m: float  # column length in the panel
    lf_m: float
    slenderness: float
    K_kn_m: float  # panel stiffness (storey shear / drift) under the unit load
    drift_els_m: float
    drift_limit_m: float
    theta: float
    theta_combination: str


class ColumnsStructureResult(StructureResult):
    """StructureResult of a columns support: `base` / `table` = sums at the column bases."""

    n_columns: int
    K_frame_kn_m: float
    directions_deg: list[float]
    panels: list[PanelRow]
    column_pairs: list[ColumnPair]
    beam_envelopes: list[BeamEnvelope]
    base_rows: list[BaseRow]
    N_column_max_kn: float
    M_column_max_knm: float
    N_column_min_empty_kn: float  # most tensile (or least compressed) base, EMPTY + W / E
    uplift_column: int
    uplift_combination: str


# --------------------------------------------------------------------------- #
# Analysis
# --------------------------------------------------------------------------- #


def _apply_lateral(fe: Any, frame: Frame, pl: Any, theta: float, case: str) -> None:
    """Horizontal point loads (z, H) of M3 in the plan direction theta: above the frame top at
    the centre node (force + moment), within the columns height shared by the n columns."""
    cx, cz = math.cos(theta), math.sin(theta)
    lv = frame.levels_z_m
    top = lv[-1]
    cols = frame.of_kind("column")
    fx = fz = mx = mz = 0.0
    for z, h in zip(pl.z, pl.h, strict=True):
        if h == 0:
            continue
        if z >= top:
            e = z - top
            fx, fz = fx + h * cx, fz + h * cz
            mz, mx = mz - e * h * cx, mx + e * h * cz
            continue
        if z <= lv[0]:
            continue  # below the column bases
        p = max(k for k in range(len(lv) - 1) if lv[k] <= z)
        for m in (c for c in cols if c.level == p):
            x = (z - lv[p]) / (lv[p + 1] - lv[p]) * length(frame, m)
            for d, comp in (("FX", cx), ("FZ", cz)):
                if comp:
                    fe.add_member_pt_load(m.name, d, h * comp / frame.n, x, case=case)
    for d, v in (("FX", fx), ("FZ", fz), ("MX", mx), ("MZ", mz)):
        if abs(v) > 1e-12:
            fe.add_node_load("C", d, v, case=case)


def _gravity(fe: Any, frame: Frame, geom: ColumnsGeometry, loads: LoadsResult) -> dict[str, float]:
    """Cases G, WA, Q as member loads: container / water / live on the ring beam under the tank,
    staging weights (M3 take-down rows of the M2 elements) on their own members."""
    w = {r.name: r.weight_kn for r in loads.takedown.rows}
    td = loads.takedown
    rings = frame.of_kind("ring")
    l_ring = sum(length(frame, m) for m in rings)
    for case, total in (("G", td.G_container_kn), ("WA", td.W_water_kn), ("Q", td.Q_live_kn)):
        for m in rings:
            fe.add_member_dist_load(m.name, "FY", -total / l_ring, -total / l_ring, case=case)
    groups: dict[str, list[FrameMember]] = {"columns": frame.of_kind("column")}
    for j in range(1, len(frame.levels_z_m) - 1):
        groups[f"bracing_{j}"] = [m for m in frame.of_kind("brace") if m.level == j]
    if geom.radial_enabled:
        groups["radial_beams"] = frame.of_kind("radial")
    for name, members in groups.items():
        lt = sum(length(frame, m) for m in members)
        for m in members:
            fe.add_member_dist_load(m.name, "FY", -w[name] / lt, -w[name] / lt, case="G")
    return {name: w[name] for name in groups}


def analyze_columns(
    geom: ColumnsGeometry,
    loads: LoadsResult,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
    fe_full: bool = True,
) -> tuple[Any, list[CalcStep]]:
    """M4 of a columns support. fe_full=False (design loop): linear analysis only, no modal
    analysis and no P-Delta."""
    t0 = time.perf_counter()
    c = _ctx(cfgs)
    cc, scfg, cfg = c["cc"], c["scfg"], c["cfg"]
    g_w = cfg("demo_assumptions")["physics"]["g_weights_m_s2"]
    combos = [k for k in cfg("combinations")["combinations"]
              if not (k["E"] and loads.seismic is None)]  # fmt: skip
    model = _build_model(geom, loads, cfgs or {})  # wind slices and Housner forces of M3
    frame = frame_of(geom, cc)
    n = frame.n
    rec = Recorder("M4", "spec_M12 §1.1")
    e_kpa, poisson, rigid = c["e_kpa"], scfg["poisson"], cc["top_rigidity_factor"]
    fe = build_fe(frame, e_kpa, poisson, rigid)
    _gravity(fe, frame, geom, loads)
    dirs = [0.0, PI / n]
    seis_cases = list(model.seis)
    for d, th in enumerate(dirs):
        _apply_lateral(fe, frame, model.wind, th, f"W{d}")
        for name in seis_cases:
            _apply_lateral(fe, frame, model.seis[name], th, f"{name}{d}")
            fe.add_load_combo(f"{name}_D{d}", {f"{name}{d}": 1.0})
    f_u = cc["lateral_unit_load_kn"]
    fe.add_node_load("C", "FX", f_u, case="UNIT")
    fe.add_load_combo("UNIT", {"UNIT": 1.0})
    names: list[tuple[Mapping[str, Any], str, int, str]] = []
    for k in combos:
        for case in CASES:
            for d in range(len(dirs)):
                name = f"{k['name']}_{case}_D{d}"
                fe.add_load_combo(name, {"G": k["G"], "WA": k["Wa"] if case == "FULL" else 0.0,
                                         "Q": k["Q"], f"W{d}": k["W"]})  # fmt: skip
                names.append((k, case, d, name))
    fe.analyze(check_statics=False)

    # --- combined end forces (gravity + wind factored, seismic SRSS signed by impulsive) -----
    def seismic(vec: Any, case: str, d: int) -> np.ndarray:
        if case == "FULL":
            vi, vc = vec(f"EI_FULL_D{d}"), vec(f"EC_FULL_D{d}")
            return np.where(vi >= 0, 1.0, -1.0) * np.hypot(vi, vc)
        return vec(f"EI_EMPTY_D{d}")

    def combined(vec: Any, k: Mapping[str, Any], case: str, d: int) -> np.ndarray:
        out = vec(f"{k['name']}_{case}_D{d}")
        if k["E"] and seis_cases:
            out = out + k["E"] * seismic(vec, case, d)
        return out

    forces: dict[tuple[str, str], np.ndarray] = {}  # (member, combo name) -> 12 end forces
    for m in frame.members:
        cache: dict[str, np.ndarray] = {}

        def vec(combo: str, m: FrameMember = m, cache: dict[str, np.ndarray] = cache) -> np.ndarray:
            if combo not in cache:
                cache[combo] = end_forces(fe, m.name, combo)
            return cache[combo]

        for k, case, d, name in names:
            forces[(m.name, name)] = combined(vec, k, case, d)

    # --- 1. statics: sum of the base reactions vs the M3 combinations ----------------------
    bases = [nd for nd in frame.nodes if nd.name.startswith("B")]

    def reactions(combo: str) -> np.ndarray:
        """[FX, FY, FZ, MX, MY, MZ] summed about the centre of the base level + per node."""
        tot = np.zeros(6)
        for nd in bases:
            node = fe.nodes[nd.name]
            f = np.array([node.RxnFX[combo], node.RxnFY[combo], node.RxnFZ[combo]])
            mo = np.array([node.RxnMX[combo], node.RxnMY[combo], node.RxnMZ[combo]])
            tot[:3] += f
            tot[3:] += mo + np.cross([nd.x, 0.0, nd.z], f)
        return tot

    base_rows: list[BaseRow] = []
    node_r: dict[tuple[str, str], np.ndarray] = {}
    for k, case, d, name in names:
        for i, nd in enumerate(bases):
            node = fe.nodes[nd.name]

            def rv(combo: str, node: Any = node) -> np.ndarray:
                return np.array([node.RxnFX[combo], node.RxnFY[combo], node.RxnFZ[combo],
                                 node.RxnMX[combo], node.RxnMZ[combo]])  # fmt: skip

            r = combined(rv, k, case, d)
            node_r[(nd.name, name)] = r
            base_rows.append(BaseRow(combination=k["name"], type=k["type"], case=case,
                                     direction=d, column=i, N_kn=float(r[1]), Hx_kn=float(r[0]),
                                     Hz_kn=float(r[2]), Mx_knm=float(r[3]), Mz_knm=float(r[4])))  # fmt: skip

    def global_nvm(k: Mapping[str, Any], case: str, d: int) -> tuple[float, float, float]:
        r = reactions(f"{k['name']}_{case}_D{d}")
        nn, v, mm = r[1], math.hypot(r[0], r[2]), math.hypot(r[3], r[5])
        if k["E"] and seis_cases:
            parts = ([f"EI_FULL_D{d}", f"EC_FULL_D{d}"] if case == "FULL" else [f"EI_EMPTY_D{d}"])
            rs = [reactions(p) for p in parts]
            v += k["E"] * math.sqrt(sum(math.hypot(x[0], x[2]) ** 2 for x in rs))
            mm += k["E"] * math.sqrt(sum(math.hypot(x[3], x[5]) ** 2 for x in rs))
        return float(nn), float(v), float(mm)

    m3rows = {(r.name, r.case): r for r in loads.combinations}
    base: list[Any] = []
    checks: list[Any] = []
    reacts: list[Any] = []
    for k in combos:
        for case in CASES:
            r3 = m3rows[(k["name"], case)]
            nn, v, mm = global_nvm(k, case, 0)
            sid = f"COL.BASE.{k['name']}.{case}"
            where = f"{k['name']} {case}, pieds de poteaux (somme)"
            nn = rec(f"{sid}.N", "9.5.1", f"Effort normal total, {where}", "N = sum(R_y)",
                     {"R_y": nn}, lambda R_y: R_y, "kN", "PyNite linear analysis")  # fmt: skip
            v = rec(f"{sid}.V", "9.5.1", f"Effort tranchant total, {where}",
                    "V = |sum(R_h)|", {"R_h": v}, lambda R_h: R_h, "kN", "PyNite linear analysis",
                    note="seismic: impulsive and convective combined by SRSS")  # fmt: skip
            mm = rec(f"{sid}.M", "9.5.1", f"Moment de renversement, {where}",
                     "M = |sum(M_i + r_i x R_i)|", {"M_r": mm}, lambda M_r: M_r, "kNm",
                     "PyNite linear analysis", note="about the centre of the column bases")  # fmt: skip
            row = SectionRow(combination=k["name"], type=k["type"], case=case, z_m=geom.z_base_m,
                             x_m=0.0, N_kn=nn, V_kn=v, M_knm=mm)  # fmt: skip
            base.append(row)

            def pct(a: float, b: float, ref: float) -> float:
                return abs(a - b) / ref * 100 if ref > 1e-9 else 0.0

            v_ref = max(abs(r3.V_shaft_base_kn), max(abs(x.V_shaft_base_kn) for x in loads.combinations))
            m_ref = max(abs(r3.M_shaft_base_knm), max(abs(x.M_shaft_base_knm) for x in loads.combinations))
            diff = max(pct(nn, r3.N_shaft_base_kn, r3.N_shaft_base_kn),
                       pct(v, r3.V_shaft_base_kn, v_ref), pct(mm, r3.M_shaft_base_knm, m_ref))  # fmt: skip
            checks.append(FECheckRow(combination=k["name"], case=case,
                                     N_statics_kn=r3.N_shaft_base_kn, N_fe_kn=nn,
                                     V_statics_kn=r3.V_shaft_base_kn, V_fe_kn=v,
                                     M_statics_knm=r3.M_shaft_base_knm, M_fe_knm=mm,
                                     max_diff_pct=diff))  # fmt: skip
            tot = reactions(f"{k['name']}_{case}_D0")
            reacts.append(Reaction(combination=k["name"], case=case, RX_kn=float(tot[0]),
                                   RY_kn=float(tot[1]), MZ_knm=float(tot[5])))  # fmt: skip
    worst = max(checks, key=lambda x: x.max_diff_pct)
    rec.check("FE.check_base", "9.5.2", "Somme des réactions du portique = descente de charges M3",
              "diff <= tol", worst.max_diff_pct, cc["statics_tolerance_pct"], "%", "diff", "tol",
              reference="PyNiteFEA 3.2.1 linear analysis",
              note=f"N, V, M at the column bases vs M3 (largest: {worst.combination} {worst.case})")  # fmt: skip

    # --- 2. member envelopes ---------------------------------------------------------------
    pairs: list[ColumnPair] = []
    lv = frame.levels_z_m
    for k, case, d, name in names:
        for p in range(len(lv) - 1):
            ends = []
            for m in (x for x in frame.of_kind("column") if x.level == p):
                for e in nvm(forces[(m.name, name)]):
                    ends.append((m.name, *e))
            picks = {max(ends, key=lambda x: x[3]), min(ends, key=lambda x: x[1]),
                     max(ends, key=lambda x: x[1])}  # fmt: skip
            for mname, nn, v, mm in sorted(picks):
                pairs.append(ColumnPair(combination=k["name"], type=k["type"], case=case,
                                        direction=d, member=mname, panel=p, N_kn=nn, V_kn=v,
                                        M_knm=mm))  # fmt: skip
    envs: list[BeamEnvelope] = []
    groups: dict[str, list[FrameMember]] = {"ring": frame.of_kind("ring")}
    if geom.radial_enabled:
        groups["radial"] = frame.of_kind("radial")
    for j in range(1, len(lv) - 1):
        groups[f"brace_{j}"] = [m for m in frame.of_kind("brace") if m.level == j]
    for gname, ms in groups.items():
        for typ in sorted({k["type"] for k in combos}):
            rows = []
            for k, case, d, name in names:
                if k["type"] != typ:
                    continue
                for m in ms:
                    f = forces[(m.name, name)]
                    for nn, v, mm in nvm(f):
                        rows.append((mm, v, nn, abs(f[3]), f"{k['name']} {case} D{d}"))
            if not rows:
                continue
            gm = max(rows, key=lambda x: x[0])
            envs.append(BeamEnvelope(group=gname, type=typ, M_max_knm=gm[0],
                                     V_max_kn=max(x[1] for x in rows),
                                     N_max_kn=max(x[2] for x in rows),
                                     N_min_kn=min(x[2] for x in rows),
                                     T_max_knm=max(x[3] for x in rows), combination=gm[4],
                                     length_m=length(frame, ms[0])))  # fmt: skip
    for e in envs:
        rec(f"ENV.{e.group}.{e.type}.M", "9.5.1",
            f"Moment maximal, {e.group} ({e.type}, {e.combination})", "M = max(|M|)",
            {"M_max": e.M_max_knm}, lambda M_max: M_max, "kNm", "PyNite linear analysis",
            note=f"V_max = {e.V_max_kn:.1f} kN, N = {e.N_min_kn:.1f} to {e.N_max_kn:.1f} kN, "
            f"torsion max = {e.T_max_knm:.1f} kNm (joints detailing)")  # fmt: skip

    # column extremes and uplift of the windward column (EMPTY + wind / seismic)
    design = [x for x in pairs if x.type in ("ELU", "ACC")]
    pn = max(design, key=lambda x: x.N_kn)
    pm = max(design, key=lambda x: x.M_knm)
    n_max = rec("COL.N_max", "9.5.1", f"Effort normal maximal dans un poteau ({pn.combination} "
                f"{pn.case}, {pn.member})", "N_max = max(N)", {"N": pn.N_kn}, lambda N: N, "kN")  # fmt: skip
    m_max = rec("COL.M_max", "9.5.1", f"Moment maximal dans un poteau ({pm.combination} "
                f"{pm.case}, {pm.member})", "M_max = max(sqrt(My^2 + Mz^2))", {"M": pm.M_knm},
                lambda M: M, "kNm", note=f"concurrent N = {pm.N_kn:.1f} kN")  # fmt: skip
    by_name = {k["name"]: k for k in combos}
    lateral = [x for x in base_rows if x.case == "EMPTY"
               and (by_name[x.combination]["W"] or by_name[x.combination]["E"])]  # fmt: skip
    up = min(lateral, key=lambda x: x.N_kn)
    n_min = rec("COL.N_min_empty", "9.5.1",
                f"Effort normal minimal en pied de poteau, cuve vide ({up.combination}, poteau "
                f"{up.column}, direction {up.direction})", "N_min = min(N)", {"N": up.N_kn},
                lambda N: N, "kN",
                note="negative = the windward column is in tension (uplift, checked in M6)")  # fmt: skip

    # --- 3. panels: buckling lengths, stiffness (no soft storey), drifts, theta ----------
    bk = cc["column_design"]
    disp_name = scfg["displacement_combination"]
    seis_q = (cfg("seismic")["behaviour_factor_q"]) if seis_cases else 1.0
    col0 = [m for m in frame.of_kind("column") if m.column == 0]

    def horiz(node: str, combo: str) -> np.ndarray:
        nd = fe.nodes[node]
        return np.array([nd.DX[combo], nd.DZ[combo]])

    def drift(p: int, combo: str) -> float:
        """Largest horizontal drift of the panel over the columns."""
        out = 0.0
        for m in (x for x in frame.of_kind("column") if x.level == p):
            out = max(out, float(np.linalg.norm(horiz(m.j, combo) - horiz(m.i, combo))))
        return out

    def drift_vec(p: int, combo: str) -> np.ndarray:
        m = col0[p]
        return horiz(m.j, combo) - horiz(m.i, combo)

    panels: list[PanelRow] = []
    ok_lambda = True
    for p in range(len(lv) - 1):
        l0 = length(frame, col0[p])
        tag = f"P{p}"
        what = "panneau inférieur" if p == 0 else f"panneau {p}"
        lf = rec(f"COL.lf_{tag}", "9.5.2", f"Longueur de flambement des poteaux, {what}",
                 "lf = k * l0", {"k": bk["buckling_k"], "l0": l0}, lambda k, l0: k * l0, "m",
                 "columns.yaml column_design.buckling_k (BAEL B.8.3,31)",
                 note="l0 = column length between two rings")  # fmt: skip
        lam = rec(f"COL.lambda_{tag}", "9.5.2", f"Élancement des poteaux, {what}",
                  "lambda = lf / (D / 4)", {"lf": lf, "D": geom.column_d_m},
                  lambda lf, D: lf / (D / 4), "-", "BAEL A.8.4 (i = D / 4, circular section)")  # fmt: skip
        ok_lambda &= rec.check(f"COL.check_lambda_{tag}", "9.5.2", f"Élancement des poteaux, {what}",
                               "lambda <= lambda_max", lam, bk["slenderness_max"], "-", "lambda",
                               "lambda_max", reference="BAEL A.8.4")  # fmt: skip
        h_p = lv[p + 1] - lv[p]
        k_p = rec(f"COL.K_{tag}", "9.5.3", f"Raideur latérale du {what}",
                  "K_p = F / d_p", {"F": f_u, "d_p": drift(p, "UNIT")},
                  lambda F, d_p: F / d_p, "kN/m", "PyNite linear analysis",
                  note="storey shear = F at every panel (force at the tank)")  # fmt: skip
        d_els = max(drift(p, f"{disp_name}_FULL_D{d}") for d in range(len(dirs)))
        d_els = rec(f"COL.drift_{tag}", "9.5.4", f"Déplacement relatif du {what} sous vent ({disp_name} FULL)",
                    "d_p = max(|u_top - u_bottom|)", {"d": d_els}, lambda d: d, "m",
                    "PyNite linear analysis")  # fmt: skip
        d_lim = rec(f"COL.drift_lim_{tag}", "9.5.4", f"Limite du déplacement relatif, {what}",
                    "d_lim = h_p / k", {"h_p": h_p, "k": cc["drift_limit_ratio"]},
                    lambda h_p, k: h_p / k, "m", "columns.yaml drift_limit_ratio")  # fmt: skip
        rec.check(f"COL.check_drift_{tag}", "9.5.4", f"Déplacement relatif sous vent, {what}",
                  "d_p <= d_lim", d_els, d_lim, "m", "d_p", "d_lim")  # fmt: skip
        # theta = P d_r / (V h): P = sum of column N at the panel bottom, V = storey shear
        best = (0.0, "", 0.0, 0.0, 0.0)
        for k, case, d, name in names:
            if case != "FULL" or not (k["W"] or k["E"]) or k["type"] == "ELS":
                continue
            p_tot = sum(nvm(forces[(m.name, name)])[0][0]
                        for m in frame.of_kind("column") if m.level == p)  # fmt: skip
            v_w, _ = _vm(model.wind, lv[p])
            dr = float(np.linalg.norm(drift_vec(p, name)))
            v_tot = k["W"] * v_w
            if k["E"] and seis_cases:
                vi, _ = _vm(model.seis["EI_FULL"], lv[p])
                vc, _ = _vm(model.seis["EC_FULL"], lv[p])
                v_tot += k["E"] * math.hypot(vi, vc)
                di = np.linalg.norm(drift_vec(p, f"EI_FULL_D{d}"))
                dc_ = np.linalg.norm(drift_vec(p, f"EC_FULL_D{d}"))
                dr += seis_q * k["E"] * float(math.hypot(di, dc_))
            th = p_tot * dr / (v_tot * h_p) if v_tot > 1e-9 else 0.0
            if th >= best[0]:
                best = (th, f"{k['name']} D{d}", p_tot, dr, v_tot)
        theta = rec(f"COL.theta_{tag}", "9.5.2",
                    f"Sensibilité aux effets du second ordre, {what} ({best[1]} FULL)",
                    "theta = P * d_r / (V * h)", {"P": best[2], "d_r": best[3], "V": best[4], "h": h_p},
                    lambda P, d_r, V, h: P * d_r / (V * h) if V > 1e-9 else 0.0, "-",
                    "EC8-1 4.4.2.2", note="seismic drift d_r = q d_e")  # fmt: skip
        rec.check(f"COL.check_theta_{tag}", "9.5.2", f"Effets du second ordre négligeables, {what}",
                  "theta <= theta_max", theta, cc["theta_max"], "-", "theta", "theta_max",
                  reference="EC8-1 4.4.2.2")  # fmt: skip
        panels.append(PanelRow(panel=p, z_bottom_m=lv[p], z_top_m=lv[p + 1], l0_m=l0, lf_m=lf,
                               slenderness=lam, K_kn_m=k_p, drift_els_m=d_els,
                               drift_limit_m=d_lim, theta=theta, theta_combination=best[1]))  # fmt: skip
    if len(panels) > 1:
        rec.check("COL.check_soft_storey", "9.5.3",
                  "Régularité : le panneau inférieur n'est pas un niveau souple",
                  "K_0 >= r * K_1", panels[0].K_kn_m, cc["soft_storey_ratio"] * panels[1].K_kn_m,
                  "kN/m", "K_0", "r * K_1", sense=">=",
                  reference="EC8-1 4.2.3.3 (columns.yaml soft_storey_ratio)",
                  note="damage concentrates in the lowest staging panel (literature)")  # fmt: skip
    else:
        rec.info("COL.soft_storey", "9.5.3", "Régularité du panneau inférieur",
                 "un seul panneau (pas de ceinture) : pas de comparaison")  # fmt: skip

    # --- 4. top displacement (ELS wind, FULL) ---------------------------------------------
    d_top = max(float(np.linalg.norm(horiz("C", f"{disp_name}_FULL_D{d}"))) for d in range(len(dirs)))
    delta = rec("DISP.delta", "9.5.4", f"Déplacement de la cuve sous vent ({disp_name} FULL)",
                "d_top = max(|u_C|)", {"u_C": d_top}, lambda u_C: u_C, "m",
                "PyNite linear analysis", note="centre node at the frame top, both directions")  # fmt: skip
    d_lim = rec("DISP.limit", "9.5.4", "Displacement limit", "d_lim = H / k",
                {"H": geom.tower_height_m, "k": scfg["displacement_limit_ratio"]},
                lambda H, k: H / k, "m", reference="structure.yaml displacement_limit_ratio",
                note="H = tower height (ground -> tank floor)")  # fmt: skip
    rec.check("DISP.check", "9.5.4", f"Top displacement under wind ({disp_name} FULL)",
              "d_top <= d_lim", delta, d_lim, "m", "d_top", "d_lim")  # fmt: skip

    per = loads.periods
    k_frame = f_u / abs(float(fe.nodes["C"].DX["UNIT"]))
    t_lump: dict[str, float | None] = {"EMPTY": None, "FULL": None}
    t_dist: dict[str, float | None] = {"EMPTY": None, "FULL": None}
    diffs: dict[str, float | None] = {"EMPTY": None, "FULL": None}
    pdelta: dict[str, float] = {}
    if fe_full:
        # --- 5. modal: M3 lumped mass at the centre node (vs M3), then distributed masses ---
        t_an = {"EMPTY": per.T_empty_s, "FULL": per.T_full_s}
        m_m3 = {"EMPTY": per.m_empty_t, "FULL": per.m_full_t}
        td = loads.takedown
        for case in CASES:
            c_ = case.lower()
            t1 = _modal(frame, e_kpa, poisson, rigid, g_w, {"C": m_m3[case] * g_w}, None)
            t_lump[case] = rec(f"MODAL.T_lumped_{c_}", "9.5.3",
                               f"Première période par PyNite, masse M3 concentrée ({case})",
                               "T = 1 / f1", {"f1": 1 / t1}, lambda f1: 1 / f1, "s",
                               "PyNite analyze_modal",
                               note=f"mass {m_m3[case]:.2f} t at the centre node, massless frame")  # fmt: skip
            diffs[case] = rec(f"MODAL.diff_M3_{c_}", "9.5.3",
                              f"Écart de période PyNite / M3 ({case})",
                              "dT = (T_fe - T_M3) / T_M3 * 100", {"T_fe": t_lump[case], "T_M3": t_an[case]},
                              lambda T_fe, T_M3: (T_fe - T_M3) / T_M3 * 100, "%")  # fmt: skip
            rec.check(f"MODAL.check_{c_}", "9.5.3",
                      f"Période PyNite = 2 pi sqrt(m / K) de M3 ({case})", "|dT| <= tol",
                      abs(diffs[case]), scfg["period_tolerance_pct"], "%", "|dT|", "tol")  # fmt: skip
            top = td.G_container_kn + (td.W_water_kn if case == "FULL" else 0.0)
            t2 = _modal(frame, e_kpa, poisson, rigid, g_w, {"C": top}, (geom, loads))
            t_dist[case] = rec(f"MODAL.T_{c_}", "9.5.3",
                               f"Première période par PyNite, masses réparties ({case})",
                               "T = 1 / f1", {"f1": 1 / t2}, lambda f1: 1 / f1, "s",
                               "PyNite analyze_modal",
                               note="tank at the centre node + staging masses on their members")  # fmt: skip
            rec(f"MODAL.diff_dist_M3_{c_}", "9.5.3",
                f"Écart période masses réparties / M3 ({case})",
                "dT = (T_dist - T_M3) / T_M3 * 100", {"T_dist": t_dist[case], "T_M3": t_an[case]},
                lambda T_dist, T_M3: (T_dist - T_M3) / T_M3 * 100, "%",
                note="M3 lumps f_s of the staging mass at the top (seismic.yaml shaft_mass_fraction)")  # fmt: skip
        # --- 6. P-Delta on the FULL wind combinations (largest column moment) --------------
        if scfg["pdelta"]:
            wind_full = [nm for k, case, d, nm in names if k["W"] and case == "FULL"]
            cols = frame.of_kind("column")

            def col_m(combo: str) -> float:
                return max(max(e[2] for e in nvm(end_forces(fe, m.name, combo))) for m in cols)

            lin = {nm: col_m(nm) for nm in wind_full}
            fe.analyze_PDelta(check_stability=False)
            for nm in wind_full:
                pdelta[nm] = col_m(nm) / lin[nm] if lin[nm] else 1.0
            if pdelta:
                k_max = max(pdelta, key=pdelta.get)
                rec("FE.pdelta", "9.5.2", "Amplification P-Delta du moment des poteaux",
                    "a = M_PDelta / M_linear",
                    {"M_PDelta": pdelta[k_max] * lin[k_max], "M_linear": lin[k_max]},
                    lambda M_PDelta, M_linear: M_PDelta / M_linear, "-",
                    reference="PyNite analyze_PDelta", note=f"largest: {k_max}")  # fmt: skip

    result = ColumnsStructureResult(
        support_type="columns", z_base_m=geom.z_base_m, z_top_m=geom.z_frame_top_m,
        L_m=geom.z_frame_top_m - geom.z_base_m, A_m2=n * PI * geom.column_d_m**2 / 4,
        I_m4=per.I_m4, sections_z_m=list(lv), table=base, base=base, fe_check=checks,
        fe_max_diff_pct=worst.max_diff_pct, reactions=reacts, pdelta_amplification=pdelta,
        T_fe_empty_s=t_lump["EMPTY"], T_fe_full_s=t_lump["FULL"],
        T_fe_dist_empty_s=t_dist["EMPTY"], T_fe_dist_full_s=t_dist["FULL"],
        T_analytic_empty_s=per.T_empty_s, T_analytic_full_s=per.T_full_s,
        period_diff_empty_pct=diffs["EMPTY"], period_diff_full_pct=diffs["FULL"],
        top_displacement_m=delta, top_displacement_fe_m=delta, displacement_limit_m=d_lim,
        files={}, runtime_s=0.0, n_columns=n, K_frame_kn_m=k_frame,
        directions_deg=[math.degrees(t) for t in dirs], panels=panels, column_pairs=pairs,
        beam_envelopes=envs, base_rows=base_rows, N_column_max_kn=n_max,
        M_column_max_knm=m_max, N_column_min_empty_kn=n_min, uplift_column=up.column,
        uplift_combination=f"{up.combination} {up.case} D{up.direction}",
    )  # fmt: skip
    result.runtime_s = time.perf_counter() - t0
    return result, rec.steps


def _modal(frame: Frame, e_kpa: float, poisson: float, rigid: float, g_w: float,
           node_weights: Mapping[str, float], staging: tuple[ColumnsGeometry, LoadsResult] | None,
           ) -> float:  # fmt: skip
    """First period [s] by PyNite: weights (kN) at nodes (+ staging weights on their members)
    turned into masses with gravity g_w (as the shaft model of M4)."""
    fe = build_fe(frame, e_kpa, poisson, rigid)
    for node, w in node_weights.items():
        fe.add_node_load(node, "FY", -w, case="MASS")
    if staging is not None:
        geom, loads = staging
        sub = _MassOnly(fe)
        _gravity(sub, frame, geom, loads)
    fe.add_load_combo("MASS", {"MASS": 1.0})
    fe.analyze_modal(num_modes=3, mass_combo_name="MASS", mass_direction="Y", gravity=g_w)
    f1 = float(min(f for f in fe.frequencies if f > 1e-6))
    return 1.0 / f1


class _MassOnly:
    """Proxy of a PyNite model for _gravity: keeps the staging weights of case G only (masses),
    drops the container / water / live loads on the ring (they are the node weights)."""

    def __init__(self, fe: Any) -> None:
        self.fe = fe

    def add_member_dist_load(self, name: str, d: str, w1: float, w2: float, case: str) -> None:
        if case == "G" and not name.startswith("RING"):
            self.fe.add_member_dist_load(name, d, w1, w2, case="MASS")
