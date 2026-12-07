"""M4 — Structural analysis of the support (spec_M4), v1: shaft (fût).

`analyze_support(geom, loads, support_type) -> (StructureResult, list[CalcStep])`
  1. Statics: N, V, M at sections every 2 m (+ top) for every combination of
     combinations.yaml, cases EMPTY and FULL.
  2. PyNite cross-check: shaft = vertical cantilever fixed at the raft top; loads
     identical to the statics (wind slices of M3 as point loads on the shaft, loads
     above the shaft top as force + moment at the top node, seismic impulsive and
     convective groups as separate cases combined by SRSS). Base N, V, M within 1 %.
     P-Delta amplification reported for the FULL wind combinations.
     Every section N, V, M is a CalcStep `STAT.<combo>.<case>.S<k>.<N|V|M>`.
  3. Modal: PyNite with the M3 lumped mass at the top (spec model) checked against
     T = 2 pi sqrt(m/K) of M3 within 5 %; PyNite with the distributed shaft mass
     checked against Rayleigh (33/140), its difference with M3 reported.
  4. Top displacement under wind (ELS, FULL): analytic cantilever superposition, always
     (also in the design loop, fe=False), delta <= H/500 (H = tower height); PyNite
     displacement cross-checked against it. PyNite deformed shape of every combination
     (horizontal displacement and rotation per section) for the drawing of the Studio.
  5. Tables + PNG diagrams of N, V, M along the height (whenever out_dir is given).
Note sections 9.5.1-9.5.4 (support = shaft).

PyNite facts checked on the installed version (PyNiteFEA 3.2.1, import `Pynite`):
member.axial > 0 in compression; shear("Fy") and moment("Mz") positive for a +X
load; node load "MZ" = -h * FX transfers a force applied h above a node;
add_member_self_weight("FY", -1) with rho = unit weight (kN/m3) gives gamma*A*L;
analyze_modal(mass_combo_name, mass_direction="Y", gravity) -> model.frequencies (Hz).
Units: kN, m, kPa; masses in t with gravity = 10 (1 t = 10 kN, as in M3).
"""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import Geometry
from hydra_etudes.m3_loads import LoadsResult, wind_slices
from hydra_etudes.trace import CalcStep, Recorder

Case = Literal["EMPTY", "FULL"]
CASES: tuple[Case, ...] = ("EMPTY", "FULL")


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #


class SectionRow(BaseModel):
    combination: str
    type: str
    case: Case
    z_m: float  # absolute level (0 = ground)
    x_m: float  # height above the shaft base
    N_kn: float  # compression > 0
    V_kn: float
    M_knm: float


class FECheckRow(BaseModel):
    combination: str
    case: Case
    N_statics_kn: float
    N_fe_kn: float
    V_statics_kn: float
    V_fe_kn: float
    M_statics_knm: float
    M_fe_knm: float
    max_diff_pct: float


class DeformedRow(BaseModel):
    """Elastic deformed shape (PyNite, linear): horizontal displacement and slope du/dz."""

    combination: str
    case: Case
    z_m: float
    u_m: float
    slope_rad: float


class Reaction(BaseModel):
    combination: str
    case: Case
    RX_kn: float
    RY_kn: float
    MZ_knm: float


class StructureResult(BaseModel):
    support_type: str
    z_base_m: float
    z_top_m: float
    L_m: float
    A_m2: float
    I_m4: float
    sections_z_m: list[float]
    table: list[SectionRow]
    base: list[SectionRow]
    # PyNite part (None when analyze_support(..., fe=False): statics only, design loop)
    fe_check: list[FECheckRow] = []
    fe_max_diff_pct: float | None = None
    reactions: list[Reaction] = []
    deformed: list[DeformedRow] = []
    pdelta_amplification: dict[str, float] = {}  # "ELU2_FULL" -> M_PDelta / M_linear
    T_fe_empty_s: float | None = None  # PyNite, M3 lumped mass (spec model, checked vs M3)
    T_fe_full_s: float | None = None
    T_fe_dist_empty_s: float | None = None  # PyNite, distributed shaft mass (vs Rayleigh)
    T_fe_dist_full_s: float | None = None
    T_analytic_empty_s: float
    T_analytic_full_s: float
    period_diff_empty_pct: float | None = None
    period_diff_full_pct: float | None = None
    top_displacement_m: float | None = None  # analytic (always computed)
    top_displacement_fe_m: float | None = None  # PyNite
    displacement_limit_m: float | None = None
    files: dict[str, str]
    runtime_s: float


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


def analyze_support(
    geom: Geometry,
    loads: LoadsResult,
    support_type: Literal["shaft", "columns"] = "shaft",
    *,
    out_dir: Path | None = None,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
    fe: bool = True,
) -> tuple[StructureResult, list[CalcStep]]:
    """Analyse the support. 'columns' = columns + bracing rings frame (spec_M12 §1.1,
    m12_reservoir.columns_frame; needs the ColumnsGeometry of M2 and the loads of M3 run with the
    frame stiffness). fe=False: statics only (shaft) / linear frame only (columns), fast; used
    inside the design loop."""
    if support_type == "columns":
        from hydra_etudes.m2_geometry import ColumnsGeometry
        from hydra_etudes.m12_reservoir import columns_frame

        if not isinstance(geom, ColumnsGeometry):
            raise ValueError("columns support: run M2 with support_type='columns' first")
        return columns_frame.analyze_columns(geom, loads, cfgs=cfgs, fe_full=fe)
    if support_type != "shaft":
        raise ValueError(f"Unknown support type {support_type!r}")
    return _analyze_shaft(geom, loads, out_dir=out_dir, cfgs=cfgs or {}, fe=fe)


# --------------------------------------------------------------------------- #
# Load model shared by statics and FE
# --------------------------------------------------------------------------- #


class _PointLoads(BaseModel):
    """Horizontal point loads (z [m], H [kN]) of one action."""

    z: list[float]
    h: list[float]


class _Model(BaseModel):
    z_b: float
    z_t: float
    A: float
    gamma_c: float
    G_top: float  # container weight on the shaft top
    W_top: float  # water
    Q_top: float  # live
    wind: _PointLoads  # per combination factor 1, normal wind
    seis: dict[str, _PointLoads]  # "EI_FULL", "EC_FULL", "EI_EMPTY"


def _build_model(geom: Geometry, loads: LoadsResult, cfgs: Mapping[str, Any]) -> _Model:
    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    td, w, s = loads.takedown, loads.wind, loads.seismic
    zs, t = wind_slices(geom, cfg("wind"), w.delta)
    wind = _PointLoads(z=list(map(float, zs)), h=list(map(float, t * w.q10_kpa)))
    seis: dict[str, _PointLoads] = {}
    if s is not None:
        zf = geom.z_floor_m
        z_s = zf + (td.zg_container_m - zf)
        sd_e = s.Sd_empty_m_s2
        seis = {
            "EI_FULL": _PointLoads(
                z=[zf + s.hi_m, z_s], h=[s.mi_t * s.Sd_i_m_s2, s.ms_t * s.Sd_i_m_s2]
            ),
            "EC_FULL": _PointLoads(z=[zf + s.hc_m], h=[s.mc_t * s.Sd_c_m_s2]),
            "EI_EMPTY": _PointLoads(z=[z_s], h=[s.ms_t * sd_e]),
        }
    z_b = -geom.raft_depth_m + geom.raft_thickness_m
    d_e, d_i = geom.shaft_d_ext_m, geom.shaft_d_int_m
    return _Model(
        z_b=z_b,
        z_t=z_b + geom.L_shaft_m,
        A=math.pi * (d_e**2 - d_i**2) / 4,
        gamma_c=cfg("materials")["concrete"]["unit_weight_kn_m3"],
        G_top=td.G_container_kn,
        W_top=td.W_water_kn,
        Q_top=td.Q_live_kn,
        wind=wind,
        seis=seis,
    )


def _vm(pl: _PointLoads, z: float) -> tuple[float, float]:
    """Shear and moment at level z from the point loads above z."""
    v = m = 0.0
    for zi, hi in zip(pl.z, pl.h, strict=True):
        if zi > z:
            v += hi
            m += hi * (zi - z)
    return v, m


def _sections(z_b: float, z_t: float, step: float) -> list[float]:
    zs = list(np.arange(z_b, z_t - 1e-9, step))
    return [float(z) for z in zs] + [z_t]


def _hv_parts(model: _Model, z: float, case: Case) -> dict[str, float]:
    """Unfactored horizontal actions above z: wind V_w, M_w; seismic impulsive V_i, M_i
    and convective V_c, M_c (EMPTY: impulsive of the empty tank, no convective)."""
    vw, mw = _vm(model.wind, z)
    vi = mi = vc = mc = 0.0
    if model.seis:
        if case == "FULL":
            vi, mi = _vm(model.seis["EI_FULL"], z)
            vc, mc = _vm(model.seis["EC_FULL"], z)
        else:
            vi, mi = _vm(model.seis["EI_EMPTY"], z)
    return {"V_w": vw, "M_w": mw, "V_i": vi, "M_i": mi, "V_c": vc, "M_c": mc}


def _statics(model: _Model, z: float, c: Mapping[str, float], case: Case) -> tuple[float, ...]:
    """N, V, M at level z (untraced; the traced version is _statics_traced)."""
    wa = model.W_top if case == "FULL" else 0.0
    n = (
        c["G"] * (model.G_top + model.gamma_c * model.A * (model.z_t - z))
        + c["Wa"] * wa
        + c["Q"] * model.Q_top
    )
    p = _hv_parts(model, z, case)
    v = c["W"] * p["V_w"] + c["E"] * math.hypot(p["V_i"], p["V_c"])
    m = c["W"] * p["M_w"] + c["E"] * math.hypot(p["M_i"], p["M_c"])
    return n, v, m


def _statics_traced(rec: Recorder, model: _Model, k: int, z: float, c: Mapping[str, Any],
                    case: Case) -> tuple[float, float, float]:  # fmt: skip
    """Same as _statics, one CalcStep per N, V, M (id STAT.<combo>.<case>.S<k>.<N|V|M>)."""
    sid = f"STAT.{c['name']}.{case}.S{k:02d}"
    where = f"{c['name']} {case}, section z = {z:.2f} m"
    n = rec(f"{sid}.N", "9.5.1", f"Axial force N, {where}",
            "N = gG * (G_top + gamma_c * A * (z_t - z)) + gWa * W + gQ * Q",
            {"gG": c["G"], "G_top": model.G_top, "gamma_c": model.gamma_c, "A": model.A,
             "z_t": model.z_t, "z": z, "gWa": c["Wa"],
             "W": model.W_top if case == "FULL" else 0.0, "gQ": c["Q"], "Q": model.Q_top},
            lambda gG, G_top, gamma_c, A, z_t, z, gWa, W, gQ, Q:
                gG * (G_top + gamma_c * A * (z_t - z)) + gWa * W + gQ * Q,
            "kN", note="container + shaft above z + water (FULL) + live load")  # fmt: skip
    p = _hv_parts(model, z, case)
    note = ("sum over the loads above z: wind slices of M3 (V_w, M_w = sum H (z_i - z)), "
            "seismic impulsive V_i, M_i and convective V_c, M_c (SRSS)")
    v = rec(f"{sid}.V", "9.5.1", f"Shear force V, {where}",
            "V = gW * V_w + gE * sqrt(V_i^2 + V_c^2)",
            {"gW": c["W"], "V_w": p["V_w"], "gE": c["E"], "V_i": p["V_i"], "V_c": p["V_c"]},
            lambda gW, V_w, gE, V_i, V_c: gW * V_w + gE * math.hypot(V_i, V_c), "kN",
            note=note)  # fmt: skip
    m = rec(f"{sid}.M", "9.5.1", f"Bending moment M, {where}",
            "M = gW * M_w + gE * sqrt(M_i^2 + M_c^2)",
            {"gW": c["W"], "M_w": p["M_w"], "gE": c["E"], "M_i": p["M_i"], "M_c": p["M_c"]},
            lambda gW, M_w, gE, M_i, M_c: gW * M_w + gE * math.hypot(M_i, M_c), "kNm",
            note=note)  # fmt: skip
    return float(n), float(v), float(m)


def _top_deflection_unit_wind(model: _Model, L: float, ei: float) -> tuple[float, float, float]:
    """Top deflection of the cantilever (Euler-Bernoulli) under the wind slices, factor 1:
    F at height a <= L: F a^2 (3L - a) / (6EI); above the top: F L^3/3EI + F e L^2/2EI.
    Returns (delta, sum of the shaft-slice terms, sum of the above-top terms)."""
    d_shaft = d_top = 0.0
    for zi, hi in zip(model.wind.z, model.wind.h, strict=True):
        a = zi - model.z_b
        if a <= 0:
            continue
        if a >= L:
            d_top += hi * L**3 / (3 * ei) + hi * (a - L) * L**2 / (2 * ei)
        else:
            d_shaft += hi * a**2 * (3 * L - a) / (6 * ei)
    return d_shaft + d_top, d_shaft, d_top


# --------------------------------------------------------------------------- #
# PyNite
# --------------------------------------------------------------------------- #


def _fe_model(loads: LoadsResult, model: _Model, xs: list[float], poisson: float) -> Any:
    from Pynite import FEModel3D

    fe = FEModel3D()
    for i, x in enumerate(xs):
        fe.add_node(f"N{i}", 0.0, x, 0.0)
    e = loads.periods.E_kpa
    fe.add_material("C", E=e, G=e / (2 * (1 + poisson)), nu=poisson, rho=model.gamma_c)
    i_ = loads.periods.I_m4
    fe.add_section("S", A=model.A, Iy=i_, Iz=i_, J=2 * i_)
    for i in range(len(xs) - 1):
        fe.add_member(f"M{i}", f"N{i}", f"N{i + 1}", "C", "S")
    fe.def_support("N0", True, True, True, True, True, True)
    return fe


def _add_horizontal(fe: Any, pl: _PointLoads, model: _Model, xs: list[float], case: str) -> None:
    top = f"N{len(xs) - 1}"
    L = xs[-1]
    fx_top = mz_top = 0.0
    for zi, hi in zip(pl.z, pl.h, strict=True):
        x = zi - model.z_b
        if x <= 0:
            continue  # below the shaft base: no effect on the shaft
        if x >= L:
            fx_top += hi
            mz_top += -hi * (x - L)
            continue
        k = int(np.searchsorted(xs, x, side="right")) - 1
        fe.add_member_pt_load(f"M{k}", "FX", hi, x - xs[k], case=case)
    if fx_top:
        fe.add_node_load(top, "FX", fx_top, case=case)
        fe.add_node_load(top, "MZ", mz_top, case=case)


def _member_forces(fe: Any, xs: list[float], k: int, combo: str) -> tuple[float, float, float]:
    """N, V, M at node k (bottom end of member k, top end of the last member)."""
    if k < len(xs) - 1:
        mem, x = fe.members[f"M{k}"], 0.0
    else:
        mem, x = fe.members[f"M{k - 1}"], xs[k] - xs[k - 1]
    return mem.axial(x, combo), mem.shear("Fy", x, combo), mem.moment("Mz", x, combo)


def _modal_period(loads: LoadsResult, model: _Model, xs: list[float], poisson: float,
                  top_mass_t: float, g_w: float, shaft_mass: bool) -> float:  # fmt: skip
    """First period by PyNite modal analysis. Masses come from the MASS load combination
    (PyNite converts loads / gravity to masses; checked: a massless shaft with a top mass
    gives exactly 1/(2 pi) sqrt(3EI/(m L^3))): lumped top mass, plus the distributed
    shaft self weight when shaft_mass is True."""
    fe = _fe_model(loads, model, xs, poisson)
    fe.add_node_load(f"N{len(xs) - 1}", "FY", -top_mass_t * g_w, case="MASS")
    if shaft_mass:
        fe.add_member_self_weight("FY", -1.0, case="MASS")
    fe.add_load_combo("MASS", {"MASS": 1.0})
    fe.analyze_modal(num_modes=3, mass_combo_name="MASS", mass_direction="Y", gravity=g_w)
    f1 = float(min(f for f in fe.frequencies if f > 1e-6))
    return 1.0 / f1


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #


def _analyze_shaft(geom: Geometry, loads: LoadsResult, *, out_dir: Path | None,
                   cfgs: Mapping[str, Any], fe: bool = True,
                   ) -> tuple[StructureResult, list[CalcStep]]:  # fmt: skip
    t0 = time.perf_counter()

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    scfg = cfg("structure")
    g_w = cfg("demo_assumptions")["physics"]["g_weights_m_s2"]
    combos = [c for c in cfg("combinations")["combinations"]
              if not (c["E"] and loads.seismic is None)]  # fmt: skip
    model = _build_model(geom, loads, cfgs)
    rec = Recorder("M4", "spec_M4")
    zs = _sections(model.z_b, model.z_t, scfg["section_step_m"])
    xs = [z - model.z_b for z in zs]
    L = model.z_t - model.z_b
    per = loads.periods

    # 1. Statics: N, V, M per section, combination and case (one CalcStep each) -------
    table: list[SectionRow] = []
    for c in combos:
        for case in CASES:
            for k, (z, x) in enumerate(zip(zs, xs, strict=True)):
                n, v, m = _statics_traced(rec, model, k, z, c, case)
                table.append(SectionRow(combination=c["name"], type=c["type"], case=case,
                                        z_m=z, x_m=x, N_kn=n, V_kn=v, M_knm=m))  # fmt: skip
    base = [r for r in table if r.x_m == 0.0]
    for key, unit, label in (("N_kn", "kN", "N"), ("V_kn", "kN", "V"), ("M_knm", "kNm", "M")):
        row = max(base, key=lambda r, k=key: getattr(r, k))
        cands = {f"{label}_{r.combination}_{r.case}": float(getattr(r, key)) for r in base}
        rec(f"STAT.{label}_max", "9.5.1", f"Largest {label} at the shaft base",
            f"{label}_max = max({', '.join(cands)})", cands, lambda **kw: max(kw.values()),
            unit, note=f"{row.combination} {row.case}")  # fmt: skip

    # 4. Top displacement under wind (ELS, FULL): analytic, always (also in the loop) --
    disp_name = scfg["displacement_combination"]
    c_disp = next(c for c in combos if c["name"] == disp_name)
    ei = per.E_kpa * per.I_m4
    _, d_sh, d_tp = _top_deflection_unit_wind(model, L, ei)
    delta_an = rec("DISP.delta", "9.5.4", f"Top displacement under wind ({disp_name} FULL)",
                   "d_top = gW * (d_shaft + d_above)",
                   {"gW": c_disp["W"], "d_shaft": d_sh, "d_above": d_tp},
                   lambda gW, d_shaft, d_above: gW * (d_shaft + d_above), "m",
                   reference="cantilever, Euler-Bernoulli superposition",
                   note=f"EI = {ei:.4g} kNm2, L = {L:.2f} m; d_shaft = sum F a^2 (3L - a)/(6EI) "
                   "over the shaft wind slices, d_above = sum F L^3/(3EI) + F e L^2/(2EI) "
                   "for the wind above the shaft top")  # fmt: skip
    d_lim = rec("DISP.limit", "9.5.4", "Displacement limit", "d_lim = H / k",
                {"H": geom.tower_height_m, "k": scfg["displacement_limit_ratio"]},
                lambda H, k: H / k, "m", reference="structure.yaml displacement_limit_ratio",
                note="H = tower height (ground -> tank floor)")  # fmt: skip
    rec.check("DISP.check", "9.5.4", f"Top displacement under wind ({disp_name} FULL)",
              "d_top <= d_lim", delta_an, d_lim, "m", "d_top", "d_lim")  # fmt: skip

    if not fe:
        res = StructureResult(
            support_type="shaft", z_base_m=model.z_b, z_top_m=model.z_t, L_m=L, A_m2=model.A,
            I_m4=per.I_m4, sections_z_m=zs, table=table, base=base,
            T_analytic_empty_s=per.T_empty_s, T_analytic_full_s=per.T_full_s,
            top_displacement_m=delta_an, displacement_limit_m=d_lim, files={}, runtime_s=0.0,
        )  # fmt: skip
        if out_dir is not None:
            res.files = _diagrams(res, Path(out_dir))
        res.runtime_s = time.perf_counter() - t0
        return res, rec.steps

    # 2. PyNite cross-check ------------------------------------------------------
    poisson = scfg["poisson"]
    fem = _fe_model(loads, model, xs, poisson)
    top = f"N{len(xs) - 1}"
    fem.add_node_load(top, "FY", -model.G_top, case="G")
    fem.add_member_self_weight("FY", -1.0, case="G")
    fem.add_node_load(top, "FY", -model.W_top, case="WA")
    fem.add_node_load(top, "FY", -model.Q_top, case="Q")
    _add_horizontal(fem, model.wind, model, xs, "W")
    for name, pl in model.seis.items():
        _add_horizontal(fem, pl, model, xs, name)
        fem.add_load_combo(name, {name: 1.0})
    for c in combos:
        for case in CASES:
            fem.add_load_combo(f"{c['name']}_{case}", {
                "G": c["G"], "WA": c["Wa"] if case == "FULL" else 0.0, "Q": c["Q"], "W": c["W"],
            })  # fmt: skip
    fem.analyze(check_statics=False)

    def fe_base(c: Mapping[str, Any], case: Case, k: int = 0) -> tuple[float, float, float]:
        n, v, m = _member_forces(fem, xs, k, f"{c['name']}_{case}")
        v, m = abs(v), abs(m)
        if c["E"] and model.seis:
            if case == "FULL":
                _, vi, mi = _member_forces(fem, xs, k, "EI_FULL")
                _, vc, mc = _member_forces(fem, xs, k, "EC_FULL")
                v += c["E"] * math.hypot(vi, vc)
                m += c["E"] * math.hypot(mi, mc)
            else:
                _, vi, mi = _member_forces(fem, xs, k, "EI_EMPTY")
                v += c["E"] * abs(vi)
                m += c["E"] * abs(mi)
        return n, v, m

    def pct(a: float, b: float, ref: float) -> float:
        return abs(a - b) / ref * 100 if ref > 1e-9 else 0.0

    checks: list[FECheckRow] = []
    reactions: list[Reaction] = []
    for c in combos:
        for case in CASES:
            r = next(x for x in base if x.combination == c["name"] and x.case == case)
            n, v, m = fe_base(c, case)
            # a zero statics value is compared against the largest value of its kind
            v_ref = max(r.V_kn, max(b.V_kn for b in base))
            m_ref = max(r.M_knm, max(b.M_knm for b in base))
            d = max(pct(r.N_kn, n, r.N_kn), pct(r.V_kn, v, v_ref if r.V_kn == 0 else r.V_kn),
                    pct(r.M_knm, m, m_ref if r.M_knm == 0 else r.M_knm))  # fmt: skip
            checks.append(FECheckRow(
                combination=c["name"], case=case, N_statics_kn=r.N_kn, N_fe_kn=n,
                V_statics_kn=r.V_kn, V_fe_kn=v, M_statics_knm=r.M_knm, M_fe_knm=m,
                max_diff_pct=d,
            ))  # fmt: skip
            nd = fem.nodes["N0"]
            combo = f"{c['name']}_{case}"
            reactions.append(Reaction(combination=c["name"], case=case,
                                      RX_kn=float(nd.RxnFX[combo]), RY_kn=float(nd.RxnFY[combo]),
                                      MZ_knm=float(nd.RxnMZ[combo])))  # fmt: skip
    worst = max(checks, key=lambda x: x.max_diff_pct)
    rec.check("FE.check_base", "9.5.2", "PyNite base forces equal the statics",
              "diff <= tol", worst.max_diff_pct, scfg["fe_tolerance_pct"], "%", "diff", "tol",
              reference="PyNiteFEA 3.2.1 linear analysis",
              note=f"largest difference: {worst.combination} {worst.case}")  # fmt: skip

    # top displacement by PyNite (linear) vs the analytic value
    d_fe = rec("FE.delta", "9.5.4", f"Top displacement by PyNite ({disp_name} FULL)",
               "d_fe = abs(DX_top)", {"DX_top": float(fem.nodes[top].DX[f"{disp_name}_FULL"])},
               lambda DX_top: abs(DX_top), "m", reference="PyNite linear analysis")  # fmt: skip
    rec.check("FE.check_disp", "9.5.4", "PyNite top displacement equals the analytic value",
              "dd <= tol", abs(d_fe - delta_an) / delta_an * 100 if delta_an else 0.0,
              scfg["fe_tolerance_pct"], "%", "dd", "tol")  # fmt: skip

    # deformed shape per combination (read before P-Delta, which replaces the node results)
    def moved(k: int, combo: str, dof: str) -> float:
        return float(getattr(fem.nodes[f"N{k}"], dof)[combo])

    deformed: list[DeformedRow] = []
    for c in combos:
        for case in CASES:
            g_e = c["E"] if model.seis else 0.0

            def parts(k: int, dof: str, c: Any = c, case: Case = case, g_e: float = g_e,
                      ) -> tuple[float, float, float]:  # fmt: skip
                """Wind (factored), seismic impulsive and convective (unfactored)."""
                return (moved(k, f"{c['name']}_{case}", dof),
                        moved(k, f"EI_{case}", dof) if g_e else 0.0,
                        moved(k, "EC_FULL", dof) if g_e and case == "FULL" else 0.0)  # fmt: skip

            for k, z in enumerate(zs):
                u, slope = (abs(w) + g_e * math.hypot(i, cv)
                            for w, i, cv in (parts(k, "DX"), parts(k, "RZ")))  # fmt: skip
                deformed.append(DeformedRow(combination=c["name"], case=case, z_m=z, u_m=u,
                                            slope_rad=slope))  # fmt: skip
            d_w, d_i, d_c = parts(len(xs) - 1, "DX")
            rec(f"DEF.{c['name']}.{case}", "9.5.4",
                f"Top displacement by PyNite ({c['name']} {case})",
                "d = abs(d_W) + gE * sqrt(d_i^2 + d_c^2)",
                {"d_W": d_w, "gE": g_e, "d_i": d_i, "d_c": d_c},
                lambda d_W, gE, d_i, d_c: abs(d_W) + gE * math.hypot(d_i, d_c), "m",
                reference="PyNite linear analysis",
                note="top of the deformed shape; d_W: factored wind, d_i, d_c: seismic impulsive "
                "and convective (SRSS, as the forces). Seismic: under the design forces, not "
                "multiplied by the behaviour factor q")  # fmt: skip

    # P-Delta on the FULL wind combinations
    pdelta: dict[str, float] = {}
    if scfg["pdelta"]:
        wind_full = [f"{c['name']}_FULL" for c in combos if c["W"]]
        lin = {k: abs(_member_forces(fem, xs, 0, k)[2]) for k in wind_full}
        fem.analyze_PDelta()
        for k in wind_full:
            pdelta[k] = abs(_member_forces(fem, xs, 0, k)[2]) / lin[k] if lin[k] else 1.0
        if pdelta:
            k_max = max(pdelta, key=pdelta.get)
            rec("FE.pdelta", "9.5.2", "P-Delta amplification of the base moment",
                "a = M_PDelta / M_linear",
                {"M_PDelta": pdelta[k_max] * lin[k_max], "M_linear": lin[k_max]},
                lambda M_PDelta, M_linear: M_PDelta / M_linear, "-",
                reference="PyNite analyze_PDelta", note=f"largest: {k_max}")  # fmt: skip

    # 3. Modal ---------------------------------------------------------------------
    m_water = per.m_full_t - per.m_empty_t
    m_cont = model.G_top / g_w
    m_m3 = {"EMPTY": per.m_empty_t, "FULL": per.m_full_t}
    t_an = {"EMPTY": per.T_empty_s, "FULL": per.T_full_s}
    f_r = scfg["rayleigh_shaft_mass_fraction"]
    m_shaft = model.gamma_c * model.A * L / g_w
    t_lump: dict[str, float] = {}
    t_dist: dict[str, float] = {}
    diffs: dict[str, float] = {}
    for case in CASES:
        c_ = case.lower()
        m_top = m_cont + (m_water if case == "FULL" else 0.0)
        # (a) spec model: M3 lumped mass at the top, massless shaft -> compared with M3
        t1 = _modal_period(loads, model, xs, poisson, m_m3[case], g_w, shaft_mass=False)
        t_lump[case] = rec(
            f"MODAL.T_lumped_{c_}", "9.5.3", f"First period by PyNite, M3 lumped mass ({case})",
            "T = 1 / f1", {"f1": 1 / t1}, lambda f1: 1 / f1, "s",
            reference="PyNite analyze_modal",
            note=f"top mass = M3 mass {m_m3[case]:.2f} t (container (+ water) + f_s shaft), "
            "massless shaft",
        )  # fmt: skip
        diffs[case] = rec(
            f"MODAL.diff_M3_{c_}", "9.5.3", f"Period difference PyNite vs M3 ({case})",
            "dT = (T_fe - T_M3) / T_M3 * 100", {"T_fe": t_lump[case], "T_M3": t_an[case]},
            lambda T_fe, T_M3: (T_fe - T_M3) / T_M3 * 100, "%")  # fmt: skip
        rec.check(f"MODAL.check_{c_}", "9.5.3",
                  f"PyNite period vs M3 T = 2 pi sqrt(m/K) ({case})", "|dT| <= tol",
                  abs(diffs[case]), scfg["period_tolerance_pct"], "%", "|dT|", "tol")  # fmt: skip
        # (b) distributed shaft mass (closer to reality) vs Rayleigh; difference with M3
        t2 = _modal_period(loads, model, xs, poisson, m_top, g_w, shaft_mass=True)
        t_dist[case] = rec(
            f"MODAL.T_{c_}", "9.5.3", f"First period by PyNite, distributed shaft mass ({case})",
            "T = 1 / f1", {"f1": 1 / t2}, lambda f1: 1 / f1, "s",
            reference="PyNite analyze_modal",
            note="lumped container (+ water) at the shaft top + distributed shaft mass",
        )  # fmt: skip
        t_r = rec(
            f"MODAL.T_rayleigh_{c_}", "9.5.3", f"Analytical period, Rayleigh shaft mass ({case})",
            "T = 2 * pi * sqrt((m_top + f_R * m_s) / K)",
            {"m_top": m_top, "f_R": f_r, "m_s": m_shaft, "K": per.K_kn_m},
            lambda m_top, f_R, m_s, K: 2 * math.pi * math.sqrt((m_top + f_R * m_s) / K), "s",
            reference="Rayleigh, uniform cantilever (33/140)",
        )  # fmt: skip
        rec.check(f"MODAL.check_rayleigh_{c_}", "9.5.3",
                  f"PyNite distributed-mass period vs Rayleigh ({case})", "dT <= tol",
                  abs(t_dist[case] - t_r) / t_r * 100, scfg["period_tolerance_pct"], "%",
                  "dT", "tol")  # fmt: skip
        rec(f"MODAL.diff_dist_M3_{c_}", "9.5.3",
            f"Difference distributed-mass period vs M3 ({case})",
            "dT = (T_dist - T_M3) / T_M3 * 100", {"T_dist": t_dist[case], "T_M3": t_an[case]},
            lambda T_dist, T_M3: (T_dist - T_M3) / T_M3 * 100, "%",
            note="M3 lumps 1/3 of the shaft mass at the top (common simplification); the FE "
            "model distributes it, equivalent to 33/140 = 0.236: the shaft's own distributed "
            "mass explains the difference")  # fmt: skip

    result = StructureResult(
        support_type="shaft", z_base_m=model.z_b, z_top_m=model.z_t, L_m=L,
        A_m2=model.A, I_m4=per.I_m4, sections_z_m=zs, table=table, base=base,
        fe_check=checks, fe_max_diff_pct=worst.max_diff_pct, reactions=reactions,
        deformed=deformed, pdelta_amplification=pdelta,
        T_fe_empty_s=t_lump["EMPTY"], T_fe_full_s=t_lump["FULL"],
        T_fe_dist_empty_s=t_dist["EMPTY"], T_fe_dist_full_s=t_dist["FULL"],
        T_analytic_empty_s=t_an["EMPTY"], T_analytic_full_s=t_an["FULL"],
        period_diff_empty_pct=diffs["EMPTY"], period_diff_full_pct=diffs["FULL"],
        top_displacement_m=delta_an, top_displacement_fe_m=d_fe, displacement_limit_m=d_lim,
        files={}, runtime_s=0.0,
    )  # fmt: skip
    if out_dir is not None:
        result.files = _diagrams(result, Path(out_dir))
    result.runtime_s = time.perf_counter() - t0
    return result, rec.steps


def _diagrams(res: StructureResult, out: Path) -> dict[str, str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out.mkdir(parents=True, exist_ok=True)
    path = out / "shaft_NVM.png"
    fig, axes = plt.subplots(1, 3, figsize=(12, 6), sharey=True)
    names = list(dict.fromkeys(r.combination for r in res.table))
    colors = plt.get_cmap("tab10")
    for i, name in enumerate(names):
        for case, ls in (("FULL", "-"), ("EMPTY", "--")):
            rows = [r for r in res.table if r.combination == name and r.case == case]
            z = [r.z_m for r in rows]
            for ax, key in zip(axes, ("N_kn", "V_kn", "M_knm"), strict=True):
                ax.plot([getattr(r, key) for r in rows], z, ls, color=colors(i % 10), lw=1.2,
                        label=f"{name} {case}" if key == "N_kn" else None)  # fmt: skip
    for ax, title, unit in zip(axes, ("N (compression)", "V", "M"), ("kN", "kN", "kNm"),
                               strict=True):  # fmt: skip
        ax.set_title(title)
        ax.set_xlabel(unit)
        ax.axvline(0, color="#656d76", lw=0.8)
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("Level z (m, 0 = ground)")
    axes[0].legend(fontsize=7, loc="upper right")
    fig.suptitle("Shaft internal forces (solid = FULL, dashed = EMPTY)")
    fig.tight_layout()
    fig.text(0.995, 0.005, load_config("outputs")["notice"], ha="right", fontsize=8,
             color="#b42324")  # fmt: skip
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return {"nvm_diagrams": str(path)}
