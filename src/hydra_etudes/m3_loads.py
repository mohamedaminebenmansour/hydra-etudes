"""M3 — Loads: load take-down, hydrostatic hoop tension, wind NV65, periods,
seismic Housner, combinations (spec_M3).

`run(geom, ...) -> (LoadsResult, list[CalcStep])`. Note sections:
6.1 load take-down, 6.2 hoop tension per band, 6.3 combinations,
7.1-7.2 wind, 7.3 periods, 8.x seismic.

Units: kN, m, kPa, t (1 t = 10 kN for weights, spec_00), masses in t so that
t x m/s2 = kN and T = 2 pi sqrt(m [t] / K [kN/m]). Seismic g = 9.81 m/s2.
Lever arms are measured from the raft top (shaft base) and the raft underside.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel

from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import Geometry
from hydra_etudes.models import ProjectInput
from hydra_etudes.trace import CalcStep, Recorder

Convention = Literal["bottom_edge", "mid_band"]
Case = Literal["EMPTY", "FULL"]
PI = math.pi


# --------------------------------------------------------------------------- #
# Result models
# --------------------------------------------------------------------------- #


class TakeDownRow(BaseModel):
    name: str
    volume_m3: float
    unit_weight_kn_m3: float
    weight_kn: float
    weight_t: float
    z_m: float


class TakeDown(BaseModel):
    rows: list[TakeDownRow]  # elements + waterproofing (+ water as last row)
    G_container_kn: float  # tank body + waterproofing (above the shaft)
    G_shaft_kn: float
    G_raft_kn: float
    G_empty_kn: float  # whole structure incl. raft
    W_water_kn: float
    G_full_kn: float
    zg_empty_m: float
    zg_full_m: float
    zg_container_m: float
    Q_live_kn: float
    z_live_m: float


class HoopBand(BaseModel):
    band: int  # 1 = bottom
    z_bottom_m: float  # from tank floor
    z_top_m: float
    h_m: float  # water depth used
    T_kn_per_m: float
    T_E_kn_per_m: float = 0.0  # hydrodynamic hoop tension (seismic, review C6), 0 without seismic


class HoopResult(BaseModel):
    convention: Convention
    band_height_m: float
    bands: list[HoopBand]
    T_max_kn_per_m: float


class WindSlice(BaseModel):
    """Normal wind on one slice of the height (mid-height z)."""

    z_m: float
    q_kpa: float  # qH(z)
    t_kn_m: float  # force per metre of height


class WindResult(BaseModel):
    q10_kpa: float
    q10_extreme_kpa: float
    delta: float
    kH_top: float
    qH_top_kpa: float
    V_kn: float
    M_shaft_base_knm: float
    M_raft_knm: float
    V_extreme_kn: float
    M_shaft_base_extreme_knm: float
    M_raft_extreme_knm: float
    z_resultant_m: float  # where V acts (z = 0 at ground)
    profile: list[WindSlice] = []


class Periods(BaseModel):
    E_kpa: float
    I_m4: float
    K_kn_m: float
    m_empty_t: float
    m_full_t: float
    T_empty_s: float
    T_full_s: float


class SeismicResult(BaseModel):
    ag_m_s2: float
    S: float
    TB: float
    TC: float
    TD: float
    q: float
    q_convective: float
    eta_i: float
    eta_c: float
    m_water_t: float
    mi_t: float
    mc_t: float
    ms_t: float
    hi_m: float
    hc_m: float
    Ti_s: float
    Tc_s: float
    Sd_i_m_s2: float
    Sd_c_m_s2: float
    Vi_kn: float
    Vc_kn: float
    V_kn: float
    Mi_knm: float
    Mc_knm: float
    M_shaft_base_knm: float
    M_raft_knm: float
    d_max_m: float
    d_i_m: float  # peak displacements of the two masses: drawing only, used by no check
    d_c_m: float
    T_empty_s: float
    Sd_empty_m_s2: float
    V_empty_kn: float
    M_shaft_base_empty_knm: float
    M_raft_empty_knm: float


class CombinationRow(BaseModel):
    name: str
    type: str
    case: Case
    N_shaft_base_kn: float
    V_shaft_base_kn: float
    M_shaft_base_knm: float
    N_raft_kn: float
    V_raft_kn: float
    M_raft_knm: float


class LoadsResult(BaseModel):
    takedown: TakeDown
    hoop: HoopResult
    wind: WindResult
    periods: Periods
    seismic: SeismicResult | None
    combinations: list[CombinationRow]


# --------------------------------------------------------------------------- #
# Reusable pure pieces (also used by the validator adapters)
# --------------------------------------------------------------------------- #


def hoop_bands(
    gamma_w: float,
    hw: float,
    r_int: float,
    band_h: float,
    convention: Convention,
    rec: Recorder | None = None,
) -> HoopResult:
    """Hoop tension per band from the bottom: T_i = gamma_w * h_i * R_int (6.2)."""
    if convention not in ("bottom_edge", "mid_band"):
        raise ValueError(f"Unknown band convention {convention!r}")
    rec = rec or Recorder("M3", "spec_M3 §2")
    bands = []
    n = math.ceil(hw / band_h - 1e-9)
    for i in range(1, n + 1):
        z0, z1 = (i - 1) * band_h, min(i * band_h, hw)
        h = hw - z0 if convention == "bottom_edge" else hw - (z0 + z1) / 2
        t = rec(
            f"HOOP.B{i}",
            "6.2",
            f"Hoop tension — band {i} ({z0:g}-{z1:g} m)",
            "T = gamma_w * h * R",
            {"gamma_w": gamma_w, "h": h, "R": r_int},
            lambda gamma_w, h, R: gamma_w * h * R,
            "kN/m",
            note=f"h at {'band lower edge' if convention == 'bottom_edge' else 'mid-band'}",
        )
        bands.append(HoopBand(band=i, z_bottom_m=z0, z_top_m=z1, h_m=h, T_kn_per_m=t))
    return HoopResult(
        convention=convention,
        band_height_m=band_h,
        bands=bands,
        T_max_kn_per_m=max(b.T_kn_per_m for b in bands),
    )


def wind_height_factor(h: float, wcfg: Mapping[str, Any]) -> float:
    """NV65: qH / q10 = a (H + b) / (H + c)."""
    f = wcfg["height_factor"]
    return f["a"] * (h + f["b"]) / (h + f["c"])


def _interp(x: float, table: list[Mapping[str, float]], kx: str, ky: str) -> float:
    xs = [r[kx] for r in table]
    ys = [r[ky] for r in table]
    return float(np.interp(x, xs, ys))


def housner_ratios(
    d: float, h: float, g: float, scfg: Mapping[str, Any], rec: Recorder | None = None
) -> dict[str, float]:
    """Housner two-mass model ratios (8.1): mi/m, mc/m, hi, hc, Tc."""
    k = scfg["housner"]
    rec = rec or Recorder("M3", "spec_M3 §4")
    ref = "Housner (1963), EC8-4 style"
    mi = rec(
        "SEIS.mi_ratio",
        "8.1",
        "Impulsive mass ratio",
        "mi_m = tanh(k_i * D / H) / (k_i * D / H)",
        {"k_i": k["k_i"], "D": d, "H": h},
        lambda k_i, D, H: math.tanh(k_i * D / H) / (k_i * D / H),
        "-",
        ref,
    )
    mc = rec(
        "SEIS.mc_ratio",
        "8.1",
        "Convective mass ratio",
        "mc_m = c_c * (D / H) * tanh(k_c * H / D)",
        {"c_c": k["c_c"], "D": d, "H": h, "k_c": k["k_c"]},
        lambda c_c, D, H, k_c: c_c * (D / H) * math.tanh(k_c * H / D),
        "-",
        ref,
    )
    if h / d <= k["hi_ratio_limit"]:
        hi = rec(
            "SEIS.hi",
            "8.1",
            "Height of the impulsive mass",
            "hi = r_i * H",
            {"r_i": k["hi_ratio"], "H": h},
            lambda r_i, H: r_i * H,
            "m",
            ref,
        )
    else:
        s = k["hi_slender"]
        hi = rec(
            "SEIS.hi",
            "8.1",
            "Height of the impulsive mass (slender tank)",
            "hi = H * (a - b * D / H)",
            {"H": h, "a": s["a"], "b": s["b"], "D": d},
            lambda H, a, b, D: H * (a - b * D / H),
            "m",
            "ACI 350.3",
        )
    hc = rec(
        "SEIS.hc",
        "8.1",
        "Height of the convective mass",
        "hc = H * (1 - (cosh(k_c * H / D) - 1) / (k_c * H / D * sinh(k_c * H / D)))",
        {"H": h, "k_c": k["k_c"], "D": d},
        lambda H, k_c, D: (
            H * (1 - (math.cosh(k_c * H / D) - 1) / (k_c * H / D * math.sinh(k_c * H / D)))
        ),
        "m",
        ref,
    )
    r = d / 2
    wc = rec(
        "SEIS.wc",
        "8.1",
        "Convective circular frequency",
        "wc = sqrt(k_w * g / R * tanh(k_w * H / R))",
        {"k_w": k["k_w"], "g": g, "R": r, "H": h},
        lambda k_w, g, R, H: math.sqrt(k_w * g / R * math.tanh(k_w * H / R)),
        "rad/s",
        ref,
    )
    tc = rec(
        "SEIS.Tc",
        "8.1",
        "Convective period",
        "Tc = 2 * pi / wc",
        {"wc": wc},
        lambda wc: 2 * PI / wc,
        "s",
        ref,
    )
    return {"mi_over_m": mi, "mc_over_m": mc, "hi_m": hi, "hc_m": hc, "Tc_s": tc}


def wall_force_density(P: float, h: float, H: float, y: float) -> float:
    """Force per unit height at y (from the floor) of a wall resultant P applied at height h,
    linear in y (ACI 350.3-06 §5.3.3): w = P / H^2 [4H - 6h - (6H - 12h) y / H] (>= 0).
    Integral over H = P, moment about the floor = P h."""
    return max(0.0, P / H**2 * (4 * H - 6 * h - (6 * H - 12 * h) * y / H))


def hydrodynamic_hoop(hoop: HoopResult, H: float, seis: SeismicResult, rec: Recorder) -> HoopResult:
    """Seismic hoop tension per band (review C6). The impulsive (mi Sd_i at hi) and convective
    (mc Sd_c at hc) wall forces are spread over the height (wall_force_density); with a pressure
    p0(y) cos(theta) round the wall, the resultant per height is w = pi R p0, so the hoop tension
    is N = p0 R = w / pi. Impulsive and convective are combined SRSS (EC8-4 / ACI 350.3)."""
    pi_ = seis.mi_t * seis.Sd_i_m_s2
    pc_ = seis.mc_t * seis.Sd_c_m_s2
    ref = "ACI 350.3-06 §5.3.3 (vertical distribution), EC8-4 A.2 (SRSS)"
    bands = []
    for b in hoop.bands:
        y = (b.z_bottom_m + b.z_top_m) / 2 if hoop.convention == "mid_band" else b.z_bottom_m
        n_i = rec(f"HOOP.B{b.band}.N_i", "8.8", f"Impulsive hoop tension, band {b.band}",
                  "N_i = P_i / (pi H^2) * (4H - 6h_i - (6H - 12h_i) y / H)",
                  {"P_i": pi_, "H": H, "h_i": seis.hi_m, "y": y},
                  lambda P_i, H, h_i, y: wall_force_density(P_i, h_i, H, y) / math.pi, "kN/m",
                  ref)  # fmt: skip
        n_c = rec(f"HOOP.B{b.band}.N_c", "8.8", f"Convective hoop tension, band {b.band}",
                  "N_c = P_c / (pi H^2) * (4H - 6h_c - (6H - 12h_c) y / H)",
                  {"P_c": pc_, "H": H, "h_c": seis.hc_m, "y": y},
                  lambda P_c, H, h_c, y: wall_force_density(P_c, h_c, H, y) / math.pi, "kN/m",
                  ref)  # fmt: skip
        n_e = rec(f"HOOP.B{b.band}.N_E", "8.8", f"Hydrodynamic hoop tension, band {b.band}",
                  "N_E = sqrt(N_i^2 + N_c^2)", {"N_i": n_i, "N_c": n_c},
                  lambda N_i, N_c: math.sqrt(N_i**2 + N_c**2), "kN/m", ref)  # fmt: skip
        bands.append(b.model_copy(update={"T_E_kn_per_m": n_e}))
    return hoop.model_copy(update={"bands": bands})


def damping_eta(xi: float, eta_min: float) -> float:
    """EC8: eta = max(sqrt(10 / (5 + xi)), eta_min), xi in %."""
    return max(math.sqrt(10 / (5 + xi)), eta_min)


def spectrum_design(
    t: float,
    ag: float,
    soil: Mapping[str, float],
    q: float,
    scfg: Mapping[str, Any],
    eta: float = 1.0,
) -> float:
    """EC8 design spectrum Sd(T) [m/s2] with behaviour factor q and damping
    correction eta (eta = 1 at 5 %; spec_M3 §4: 5 % impulsive, 0.5 % convective)."""
    s, tb, tc, td = soil["S"], soil["TB"], soil["TC"], soil["TD"]
    p, lo, beta = (
        scfg["spectrum"]["plateau"] * eta,
        scfg["spectrum"]["low_period"],
        scfg["beta_lower_bound"],
    )
    if t <= tb:
        return ag * s * (lo + t / tb * (p / q - lo))
    if t <= tc:
        return ag * s * p / q
    if t <= td:
        return max(ag * s * p / q * tc / t, beta * ag)
    return max(ag * s * p / q * tc * td / t**2, beta * ag)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #


def run(
    geom: Geometry,
    *,
    ag_g: float = 0.0,
    soil_class: str | None = None,
    q10_kpa: float | None = None,
    E_mpa: float | None = None,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
    K_support_kn_m: float | None = None,
) -> tuple[LoadsResult, list[CalcStep]]:
    """All loads for one geometry. `cfgs` may override any of: materials, loads,
    wind, seismic, combinations, demo_assumptions. `K_support_kn_m`: lateral stiffness of a
    columns frame (PyNite, m12_reservoir.columns_frame.lateral_stiffness), used instead of the
    shaft cantilever 3EI/L^3 in the periods and in Housner (spec_M12 §1.1)."""
    cfgs = cfgs or {}

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    mat, lcfg, wcfg, scfg = cfg("materials"), cfg("loads"), cfg("wind"), cfg("seismic")
    phys = cfg("demo_assumptions")["physics"]
    g_w, g_s = phys["g_weights_m_s2"], phys["g_seismic_m_s2"]
    rec = Recorder("M3", "spec_M3")

    td = _takedown(geom, mat, lcfg, g_w, rec)
    hoop = hoop_bands(
        mat["water"]["unit_weight_kn_m3"],
        geom.Hw_m,
        geom.R_int_m,
        lcfg["hoop_band_height_m"],
        lcfg["hoop_band_convention"],
        rec,
    )
    wind = _wind(geom, wcfg, q10_kpa, rec)
    e_mpa = E_mpa if E_mpa is not None else float(bael91.eij(mat=mat).value)
    per = _periods(geom, td, e_mpa, g_w, scfg, mat, rec, K_support_kn_m)
    soil = soil_class if soil_class is not None else scfg["default_soil_class"]
    seis = _seismic(geom, td, per, ag_g, soil, g_w, g_s, scfg, mat, rec)
    if seis is not None:
        hoop = hydrodynamic_hoop(hoop, geom.Hw_m, seis, rec)
    combos = _combinations(td, wind, seis, cfg("combinations"), rec)
    return LoadsResult(
        takedown=td, hoop=hoop, wind=wind, periods=per, seismic=seis, combinations=combos
    ), rec.steps


def run_for_project(
    geom: Geometry, p: ProjectInput, **kw: Any
) -> tuple[LoadsResult, list[CalcStep]]:
    return run(geom, ag_g=p.seismic_ag_g, soil_class=p.soil_class, q10_kpa=p.wind_q_kpa, **kw)


# 6.1 ----------------------------------------------------------------------------


def _takedown(
    geom: Geometry, mat: Mapping[str, Any], lcfg: Mapping[str, Any], g_w: float, rec: Recorder
) -> TakeDown:
    gc = mat["concrete"]["unit_weight_kn_m3"]
    gw = mat["water"]["unit_weight_kn_m3"]
    rows: list[TakeDownRow] = []

    def row(name: str, vol: float, gamma: float, w: float, z: float) -> None:
        rows.append(
            TakeDownRow(
                name=name,
                volume_m3=vol,
                unit_weight_kn_m3=gamma,
                weight_kn=w,
                weight_t=w / g_w,
                z_m=z,
            )
        )

    for e in geom.elements:
        w = rec(
            f"TD.{e.name}",
            "6.1",
            f"Self weight — {e.name}",
            "W = gamma_c * V",
            {"gamma_c": gc, "V": e.volume_m3},
            lambda gamma_c, V: gamma_c * V,
            "kN",
        )
        row(e.name, e.volume_m3, gc, w, e.z_centroid_m)
    d, hp, h = geom.D_m, geom.Hp_m, geom.z_floor_m
    a_wall, a_floor = PI * d * hp, PI * d**2 / 4
    w_wp = rec(
        "TD.waterproofing",
        "6.1",
        "Waterproofing (wall + floor)",
        "W = q_wp * (pi * D * Hp + pi * D^2 / 4)",
        {"q_wp": lcfg["waterproofing_kn_m2"], "D": d, "Hp": hp},
        lambda q_wp, D, Hp: q_wp * (PI * D * Hp + PI * D**2 / 4),
        "kN",
    )
    z_wp = (a_wall * (h + hp / 2) + a_floor * h) / (a_wall + a_floor)
    row("waterproofing", 0.0, 0.0, w_wp, z_wp)
    v_w = PI * geom.R_int_m**2 * geom.Hw_m
    w_water = rec(
        "TD.water",
        "6.1",
        "Water weight",
        "W = gamma_w * (1 + k_hd) * V_w",
        {"gamma_w": gw, "k_hd": lcfg["hydrodynamic_factor"], "V_w": v_w},
        lambda gamma_w, k_hd, V_w: gamma_w * (1 + k_hd) * V_w,
        "kN",
        note="k_hd = optional hydrodynamic factor (loads.yaml)",
    )
    z_water = h + geom.Hw_m / 2

    def by_group(gr: str) -> list[TakeDownRow]:
        names = {e.name for e in geom.elements if e.group == gr}
        return [r for r in rows if r.name in names]

    cont = by_group("container") + [rows[-1]]  # + waterproofing
    g_cont = sum(r.weight_kn for r in cont)
    zg_cont = sum(r.weight_kn * r.z_m for r in cont) / g_cont
    g_shaft = sum(r.weight_kn for r in by_group("shaft"))
    g_raft = sum(r.weight_kn for r in by_group("foundation"))
    w_vars = {f"W_{r.name}": r.weight_kn for r in rows}
    z_vars = {f"z_{r.name}": r.z_m for r in rows}
    g_empty = rec(
        "TD.G_empty",
        "6.1",
        "Total weight, tank empty",
        "G_empty = " + " + ".join(w_vars),
        w_vars,
        lambda **w: sum(w.values()),
        "kN",
    )
    zg_e = rec(
        "TD.zg_empty",
        "6.1",
        "Centre of gravity, tank empty",
        "zg = (" + " + ".join(f"W_{r.name} * z_{r.name}" for r in rows) + ") / G_empty",
        {**w_vars, **z_vars, "G_empty": g_empty},
        lambda G_empty, **kw: sum(kw[f"W_{r.name}"] * kw[f"z_{r.name}"] for r in rows) / G_empty,
        "m",
    )
    g_full = rec(
        "TD.G_full",
        "6.1",
        "Total weight, tank full",
        "G_full = G_empty + W_water",
        {"G_empty": g_empty, "W_water": w_water},
        lambda G_empty, W_water: G_empty + W_water,
        "kN",
    )
    zg_f = rec(
        "TD.zg_full",
        "6.1",
        "Centre of gravity, tank full",
        "zg = (G_empty * zg_e + W_water * z_w) / G_full",
        {"G_empty": g_empty, "zg_e": zg_e, "W_water": w_water, "z_w": z_water, "G_full": g_full},
        lambda G_empty, zg_e, W_water, z_w, G_full: (G_empty * zg_e + W_water * z_w) / G_full,
        "m",
    )
    r_ext = geom.D_ext_m / 2
    w_ww = lcfg["walkway_width_m"]
    q_live = rec(
        "TD.Q_live",
        "6.1",
        "Live loads (roof + walkway)",
        "Q = q_r * pi * R_ext^2 + q_w * pi * ((R_ext + b_w)^2 - R_ext^2)",
        {
            "q_r": lcfg["roof_live_kn_m2"],
            "R_ext": r_ext,
            "q_w": lcfg["walkway_live_kn_m2"],
            "b_w": w_ww,
        },
        lambda q_r, R_ext, q_w, b_w: (
            q_r * PI * R_ext**2 + q_w * PI * ((R_ext + b_w) ** 2 - R_ext**2)
        ),
        "kN",
    )
    rows.append(
        TakeDownRow(
            name="water",
            volume_m3=v_w,
            unit_weight_kn_m3=gw,
            weight_kn=w_water,
            weight_t=w_water / g_w,
            z_m=z_water,
        )
    )
    return TakeDown(
        rows=rows,
        G_container_kn=g_cont,
        G_shaft_kn=g_shaft,
        G_raft_kn=g_raft,
        G_empty_kn=g_empty,
        W_water_kn=w_water,
        G_full_kn=g_full,
        zg_empty_m=zg_e,
        zg_full_m=zg_f,
        zg_container_m=zg_cont,
        Q_live_kn=q_live,
        z_live_m=geom.z_top_m,
    )


# 7.1-7.2 ----------------------------------------------------------------------


def wind_slices(
    geom: Geometry, wcfg: Mapping[str, Any], delta: float
) -> tuple[np.ndarray, np.ndarray]:
    """Wind slices from ground to top: (mid-heights z [m], force of each slice per kPa
    of q10 [kN/kPa]) = qH(z)/q10 * Ks * Km * delta * beta * Ct * width(z) * dz."""
    h_top = geom.z_top_m
    n = max(1, math.ceil(h_top / wcfg["dz_m"]))
    zs = (np.arange(n) + 0.5) * (h_top / n)
    widths = np.array([geom.width_at(z) for z in zs])
    coef = wcfg["Ks"] * wcfg["Km"] * delta * wcfg["beta"] * wcfg["Ct"]
    hf = wcfg["height_factor"]
    kz = hf["a"] * (zs + hf["b"]) / (zs + hf["c"])
    return zs, kz * coef * widths * (h_top / n)


def _wind(
    geom: Geometry, wcfg: Mapping[str, Any], q10_kpa: float | None, rec: Recorder
) -> WindResult:
    ref = "NV65"
    q10 = rec(
        "WIND.q10",
        "7.1",
        "Normal dynamic pressure at 10 m",
        "q10 = q10_site",
        {"q10_site": q10_kpa if q10_kpa is not None else wcfg["q10_normal_kpa"]},
        lambda q10_site: q10_site,
        "kPa",
        "project input" if q10_kpa is not None else "wind.yaml q10_normal_kpa",
    )
    q10x = rec(
        "WIND.q10_extreme",
        "7.1",
        "Extreme dynamic pressure at 10 m",
        "q10_ext = k_ext * q10",
        {"k_ext": wcfg["extreme_factor"], "q10": q10},
        lambda k_ext, q10: k_ext * q10,
        "kPa",
        ref,
    )
    hf = wcfg["height_factor"]
    h_top = geom.z_top_m
    k_h = rec(
        "WIND.kH",
        "7.1",
        "Height factor at the top",
        "kH = a * (H + b) / (H + c)",
        {"a": hf["a"], "H": h_top, "b": hf["b"], "c": hf["c"]},
        lambda a, H, b, c: a * (H + b) / (H + c),
        "-",
        ref,
    )
    q_h = rec(
        "WIND.qH",
        "7.1",
        "Normal dynamic pressure at the top",
        "qH = kH * q10",
        {"kH": k_h, "q10": q10},
        lambda kH, q10: kH * q10,
        "kPa",
        ref,
    )
    delta = rec(
        "WIND.delta",
        "7.1",
        "Size effect coefficient",
        "delta = table(H)",
        {"H": h_top},
        lambda H: _interp(H, wcfg["delta_table"], "dim_m", "delta"),
        "-",
        "wind.yaml delta_table",
    )

    zs, t = wind_slices(geom, wcfg, delta)
    n = len(zs)
    z_sb = -geom.raft_depth_m + geom.raft_thickness_m
    z_rf = -geom.raft_depth_m
    unit_v, unit_ms, unit_mr = (
        float(t.sum()),
        float((t * (zs - z_sb)).sum()),
        float((t * (zs - z_rf)).sum()),
    )
    integ = "sum over dz of qH(z) * Ks * Km * delta * beta * Ct * D(z)"
    common = {
        "Ks": wcfg["Ks"],
        "Km": wcfg["Km"],
        "delta": delta,
        "beta": wcfg["beta"],
        "Ct": wcfg["Ct"],
    }
    out = {}
    for tag, q in (("", q10), ("_extreme", q10x)):
        v = rec(
            f"WIND.V{tag}",
            "7.2",
            f"Wind base shear{tag.replace('_', ' ')}",
            f"V = {integ} * dz",
            {"q10": q, **common},
            lambda **kw: unit_v * kw["q10"],
            "kN",
            ref,
            note=f"numerical integration, dz = {h_top / n:.3f} m, z = 0 to {h_top:.2f} m",
        )
        ms = rec(
            f"WIND.M_shaft_base{tag}",
            "7.2",
            f"Wind moment at shaft base{tag.replace('_', ' ')}",
            f"M = {integ} * (z - z_sb) * dz",
            {"q10": q, "z_sb": z_sb, **common},
            lambda **kw: unit_ms * kw["q10"],
            "kNm",
            ref,
        )
        mr = rec(
            f"WIND.M_raft{tag}",
            "7.2",
            f"Wind moment at raft underside{tag.replace('_', ' ')}",
            f"M = {integ} * (z - z_rf) * dz",
            {"q10": q, "z_rf": z_rf, **common},
            lambda **kw: unit_mr * kw["q10"],
            "kNm",
            ref,
        )
        out[tag] = (v, ms, mr)
    z_r = rec(
        "WIND.z_R",
        "7.2",
        "Height of the wind resultant (above ground)",
        "z_R = z_sb + M / V",
        {"z_sb": z_sb, "M": out[""][1], "V": out[""][0]},
        lambda z_sb, M, V: z_sb + M / V,
        "m",
        note="same height for normal and extreme wind",
    )
    return WindResult(
        q10_kpa=q10,
        q10_extreme_kpa=q10x,
        delta=delta,
        kH_top=k_h,
        qH_top_kpa=q_h,
        V_kn=out[""][0],
        M_shaft_base_knm=out[""][1],
        M_raft_knm=out[""][2],
        V_extreme_kn=out["_extreme"][0],
        M_shaft_base_extreme_knm=out["_extreme"][1],
        M_raft_extreme_knm=out["_extreme"][2],
        z_resultant_m=z_r,
        profile=[
            WindSlice(z_m=z, q_kpa=wind_height_factor(z, wcfg) * q10, t_kn_m=f * q10 * n / h_top)
            for z, f in zip(map(float, zs), map(float, t), strict=True)
        ],
    )


# 7.3 -----------------------------------------------------------------------------


def _periods(
    geom: Geometry,
    td: TakeDown,
    e_mpa: float,
    g_w: float,
    scfg: Mapping[str, Any],
    mat: Mapping[str, Any],
    rec: Recorder,
    k_support: float | None = None,
) -> Periods:
    e_kpa = rec(
        "PER.E",
        "7.3",
        "Young's modulus of the shaft (Eij)",
        "E = Eij * 1000",
        {"Eij": e_mpa},
        lambda Eij: Eij * 1000,
        "kPa",
        "BAEL 91 A.2.1,21",
    )
    if k_support is not None and geom.support_type in ("ground", "semi_buried"):
        # spec_M12 §1.2: tank on the ground, rigid (Ti close to 0)
        k = rec("PER.K", "7.3", "Raideur latérale du réservoir posé sur le sol",
                "K = K_ground", {"K_ground": k_support}, lambda K_ground: K_ground, "kN/m",
                "M12.EC8.K_eq (EC8-4 A.3.2) if ground_tank.yaml ec8_4_periods.use, "
                "else ground_tank.yaml lateral_stiffness_kn_m (rigid)")  # fmt: skip
        i_ = rec("PER.I", "7.3", "Inertie équivalente (sans objet: pas de support)",
                 "I_eq = 0", {}, lambda: 0.0, "m4",
                 note="for the record only: the periods use K")  # fmt: skip
    elif k_support is not None:  # columns frame: stiffness of the PyNite frame (M4)
        k = rec("PER.K", "7.3", "Raideur latérale du portique de poteaux (PyNite)",
                "K = K_frame", {"K_frame": k_support}, lambda K_frame: K_frame, "kN/m",
                "M4.COL.K (PyNite 3D frame, load at the tank)")  # fmt: skip
        i_ = rec("PER.I", "7.3", "Inertie équivalente du support (même raideur en console)",
                 "I_eq = K * L^3 / (3 * E)", {"K": k, "L": geom.L_shaft_m, "E": e_kpa},
                 lambda K, L, E: K * L**3 / (3 * E), "m4",
                 note="for the record only: the periods use K")  # fmt: skip
    else:
        i_ = rec(
            "PER.I",
            "7.3",
            "Second moment of area of the shaft",
            "I = pi / 64 * (Ds^4 - Di^4)",
            {"Ds": geom.shaft_d_ext_m, "Di": geom.shaft_d_int_m},
            lambda Ds, Di: PI / 64 * (Ds**4 - Di**4),
            "m4",
        )
        k = rec(
            "PER.K",
            "7.3",
            "Lateral stiffness of the shaft (cantilever)",
            "K = 3 * E * I_s / L^3",
            {"E": e_kpa, "I_s": i_, "L": geom.L_shaft_m},
            lambda E, I_s, L: 3 * E * I_s / L**3,
            "kN/m",
        )
    f_s = scfg["housner"]["shaft_mass_fraction"]
    m_e = rec(
        "PER.m_empty",
        "7.3",
        "Mass at the top, tank empty",
        "m = (G_c + f_s * G_s) / g_w",
        {"G_c": td.G_container_kn, "f_s": f_s, "G_s": td.G_shaft_kn, "g_w": g_w},
        lambda G_c, f_s, G_s, g_w: (G_c + f_s * G_s) / g_w,
        "t",
    )
    m_water = mat["water"]["density_kg_m3"] / 1000 * PI * geom.R_int_m**2 * geom.Hw_m
    m_f = rec(
        "PER.m_full",
        "7.3",
        "Mass at the top, tank full",
        "m = m_empty + m_w",
        {"m_empty": m_e, "m_w": m_water},
        lambda m_empty, m_w: m_empty + m_w,
        "t",
    )
    t_e = rec(
        "PER.T_empty",
        "7.3",
        "Fundamental period, tank empty",
        "T = 2 * pi * sqrt(m / K)",
        {"m": m_e, "K": k},
        lambda m, K: 2 * PI * math.sqrt(m / K),
        "s",
    )
    t_f = rec(
        "PER.T_full",
        "7.3",
        "Fundamental period, tank full",
        "T = 2 * pi * sqrt(m / K)",
        {"m": m_f, "K": k},
        lambda m, K: 2 * PI * math.sqrt(m / K),
        "s",
    )
    return Periods(
        E_kpa=e_kpa, I_m4=i_, K_kn_m=k, m_empty_t=m_e, m_full_t=m_f, T_empty_s=t_e, T_full_s=t_f
    )


# 8.x ------------------------------------------------------------------------------


def _seismic(
    geom: Geometry,
    td: TakeDown,
    per: Periods,
    ag_g: float,
    soil_class: str,
    g_w: float,
    g_s: float,
    scfg: Mapping[str, Any],
    mat: Mapping[str, Any],
    rec: Recorder,
) -> SeismicResult | None:
    if ag_g <= 0:
        rec.info("SEIS.none", "8.1", "Seismic action", "pas d'action sismique (ag = 0, zone 0)")
        return None
    ref = "EC8-1 §3.2.2 / EC8-4"
    soil = scfg["soil"][soil_class]
    hr = housner_ratios(geom.D_m, geom.Hw_m, g_s, scfg, rec)
    ag = rec(
        "SEIS.ag",
        "8.2",
        "Design ground acceleration",
        "ag = gamma_I * ag_g * g",
        {"gamma_I": scfg["importance_factor"], "ag_g": ag_g, "g": g_s},
        lambda gamma_I, ag_g, g: gamma_I * ag_g * g,
        "m/s2",
        ref,
    )
    m_w = rec(
        "SEIS.m_water",
        "8.3",
        "Water mass",
        "m = rho * pi * R^2 * Hw",
        {"rho": mat["water"]["density_kg_m3"] / 1000, "R": geom.R_int_m, "Hw": geom.Hw_m},
        lambda rho, R, Hw: rho * PI * R**2 * Hw,
        "t",
    )
    mi = rec(
        "SEIS.mi",
        "8.3",
        "Impulsive mass",
        "mi = mi_m * m",
        {"mi_m": hr["mi_over_m"], "m": m_w},
        lambda mi_m, m: mi_m * m,
        "t",
    )
    mc = rec(
        "SEIS.mc",
        "8.3",
        "Convective mass",
        "mc = mc_m * m",
        {"mc_m": hr["mc_over_m"], "m": m_w},
        lambda mc_m, m: mc_m * m,
        "t",
    )
    f_s = scfg["housner"]["shaft_mass_fraction"]
    ms = rec(
        "SEIS.ms",
        "8.3",
        "Structure mass at the top",
        "ms = (G_c + f_s * G_s) / g_w",
        {"G_c": td.G_container_kn, "f_s": f_s, "G_s": td.G_shaft_kn, "g_w": g_w},
        lambda G_c, f_s, G_s, g_w: (G_c + f_s * G_s) / g_w,
        "t",
    )
    ti = rec(
        "SEIS.Ti",
        "8.3",
        "Impulsive period",
        "Ti = 2 * pi * sqrt((mi + ms) / K)",
        {"mi": mi, "ms": ms, "K": per.K_kn_m},
        lambda mi, ms, K: 2 * PI * math.sqrt((mi + ms) / K),
        "s",
    )
    q = scfg["behaviour_factor_q"]
    q_c = scfg["behaviour_factor_q_convective"]
    eta_i = rec(
        "SEIS.eta_i",
        "8.4",
        "Damping correction, impulsive",
        "eta = max(sqrt(10 / (5 + xi)), eta_min)",
        {"xi": scfg["damping_impulsive"] * 100, "eta_min": scfg["eta_min"]},
        damping_eta,
        "-",
        ref,
    )
    sd_i = rec(
        "SEIS.Sd_i",
        "8.4",
        "Design spectrum at Ti (impulsive damping, q)",
        "Sd = Sd_EC8(Ti, ag, S, q, eta)",
        {"Ti": ti, "ag": ag, "S": soil["S"], "q": q, "eta": eta_i},
        lambda Ti, ag, S, q, eta: spectrum_design(Ti, ag, soil, q, scfg, eta),
        "m/s2",
        ref,
    )
    eta_c = rec(
        "SEIS.eta_c",
        "8.4",
        "Damping correction, convective",
        "eta = max(sqrt(10 / (5 + xi)), eta_min)",
        {"xi": scfg["damping_convective"] * 100, "eta_min": scfg["eta_min"]},
        damping_eta,
        "-",
        ref,
    )
    sd_c = rec(
        "SEIS.Sd_c",
        "8.4",
        "Design spectrum at Tc (convective damping, q_c)",
        "Sd = Sd_EC8(Tc, ag, S, q_c, eta)",
        {"Tc": hr["Tc_s"], "ag": ag, "S": soil["S"], "q_c": q_c, "eta": eta_c},
        lambda Tc, ag, S, q_c, eta: spectrum_design(Tc, ag, soil, q_c, scfg, eta),
        "m/s2",
        ref,
        note="EC8-4: convective response with q_c (seismic.yaml behaviour_factor_q_convective)",
    )
    vi = rec(
        "SEIS.Vi",
        "8.5",
        "Impulsive base shear",
        "Vi = (mi + ms) * Sd_i",
        {"mi": mi, "ms": ms, "Sd_i": sd_i},
        lambda mi, ms, Sd_i: (mi + ms) * Sd_i,
        "kN",
    )
    vc = rec(
        "SEIS.Vc",
        "8.5",
        "Convective base shear",
        "Vc = mc * Sd_c",
        {"mc": mc, "Sd_c": sd_c},
        lambda mc, Sd_c: mc * Sd_c,
        "kN",
    )
    v = rec(
        "SEIS.V",
        "8.5",
        "Total seismic base shear",
        "V = sqrt(Vi^2 + Vc^2)",
        {"Vi": vi, "Vc": vc},
        lambda Vi, Vc: math.sqrt(Vi**2 + Vc**2),
        "kN",
    )
    z_sb = -geom.raft_depth_m + geom.raft_thickness_m
    lev = geom.z_floor_m - z_sb  # raft top -> tank floor (base of the water)
    z_s = td.zg_container_m - geom.z_floor_m
    mi_m = rec(
        "SEIS.Mi",
        "8.5",
        "Impulsive moment at shaft base",
        "Mi = mi * (L + hi) * Sd_i + ms * (L + z_s) * Sd_i",
        {"mi": mi, "L": lev, "hi": hr["hi_m"], "Sd_i": sd_i, "ms": ms, "z_s": z_s},
        lambda mi, L, hi, Sd_i, ms, z_s: mi * (L + hi) * Sd_i + ms * (L + z_s) * Sd_i,
        "kNm",
        note="L = raft top to tank floor; z_s = container centroid above the floor",
    )
    mc_m = rec(
        "SEIS.Mc",
        "8.5",
        "Convective moment at shaft base",
        "Mc = mc * (L + hc) * Sd_c",
        {"mc": mc, "L": lev, "hc": hr["hc_m"], "Sd_c": sd_c},
        lambda mc, L, hc, Sd_c: mc * (L + hc) * Sd_c,
        "kNm",
    )
    m_sb = rec(
        "SEIS.M_shaft_base",
        "8.5",
        "Seismic moment at shaft base",
        "M = sqrt(Mi^2 + Mc^2)",
        {"Mi": mi_m, "Mc": mc_m},
        lambda Mi, Mc: math.sqrt(Mi**2 + Mc**2),
        "kNm",
    )
    m_rf = rec(
        "SEIS.M_raft",
        "8.5",
        "Seismic moment at raft underside",
        "M_r = M + V * t_r",
        {"M": m_sb, "V": v, "t_r": geom.raft_thickness_m},
        lambda M, V, t_r: M + V * t_r,
        "kNm",
    )
    d_max = rec(
        "SEIS.d_max",
        "8.6",
        "Sloshing wave height",
        "d = k_s * R * Sd_c / g",
        {"k_s": scfg["housner"]["slosh_k"], "R": geom.R_int_m, "Sd_c": sd_c, "g": g_s},
        lambda k_s, R, Sd_c, g: k_s * R * Sd_c / g,
        "m",
        ref,
    )
    rec.check(
        "SEIS.check_freeboard",
        "8.6",
        "Sloshing wave within the freeboard",
        "d <= f",
        d_max,
        geom.freeboard_m,
        "m",
        "d",
        "f",
    )
    # Peak displacements of the two masses, for the animation of the Studio
    moves = {}
    for tag, name, t, sd, q_d in (
        ("i", "impulsive", ti, sd_i, q),
        ("c", "convective", hr["Tc_s"], sd_c, q_c),
    ):
        moves[tag] = rec(
            f"SEIS.d_{tag}",
            "8.6",
            f"Displacement of the {name} mass",
            "d = q * Sd * (T / (2 * pi))^2",
            {"q": q_d, "Sd": sd, "T": t},
            lambda q, Sd, T: q * Sd * (T / (2 * PI)) ** 2,
            "m",
            "EC8-1 §4.3.4",
            note="information only: used by no check",
        )
    # Tank empty: structure mass only
    t_e = rec(
        "SEIS.T_empty",
        "8.7",
        "Period, tank empty",
        "T = 2 * pi * sqrt(ms / K)",
        {"ms": ms, "K": per.K_kn_m},
        lambda ms, K: 2 * PI * math.sqrt(ms / K),
        "s",
    )
    sd_e = rec(
        "SEIS.Sd_empty",
        "8.7",
        "Design spectrum at T_empty (impulsive damping, q)",
        "Sd = Sd_EC8(T, ag, S, q, eta)",
        {"T": t_e, "ag": ag, "S": soil["S"], "q": q, "eta": eta_i},
        lambda T, ag, S, q, eta: spectrum_design(T, ag, soil, q, scfg, eta),
        "m/s2",
        ref,
    )
    v_e = rec(
        "SEIS.V_empty",
        "8.7",
        "Seismic base shear, tank empty",
        "V = ms * Sd(T_empty)",
        {"ms": ms, "Sd": sd_e},
        lambda ms, Sd: ms * Sd,
        "kN",
    )
    m_e = rec(
        "SEIS.M_shaft_base_empty",
        "8.7",
        "Seismic moment at shaft base, tank empty",
        "M = ms * (L + z_s) * Sd",
        {"ms": ms, "L": lev, "z_s": z_s, "Sd": sd_e},
        lambda ms, L, z_s, Sd: ms * (L + z_s) * Sd,
        "kNm",
    )
    m_re = rec(
        "SEIS.M_raft_empty",
        "8.7",
        "Seismic moment at raft underside, tank empty",
        "M_r = M + V * t_r",
        {"M": m_e, "V": v_e, "t_r": geom.raft_thickness_m},
        lambda M, V, t_r: M + V * t_r,
        "kNm",
    )
    return SeismicResult(
        ag_m_s2=ag,
        S=soil["S"],
        TB=soil["TB"],
        TC=soil["TC"],
        TD=soil["TD"],
        q=q,
        q_convective=q_c,
        eta_i=eta_i,
        eta_c=eta_c,
        m_water_t=m_w,
        mi_t=mi,
        mc_t=mc,
        ms_t=ms,
        hi_m=hr["hi_m"],
        hc_m=hr["hc_m"],
        Ti_s=ti,
        Tc_s=hr["Tc_s"],
        Sd_i_m_s2=sd_i,
        Sd_c_m_s2=sd_c,
        Vi_kn=vi,
        Vc_kn=vc,
        V_kn=v,
        Mi_knm=mi_m,
        Mc_knm=mc_m,
        M_shaft_base_knm=m_sb,
        M_raft_knm=m_rf,
        d_max_m=d_max,
        d_i_m=moves["i"],
        d_c_m=moves["c"],
        T_empty_s=t_e,
        Sd_empty_m_s2=sd_e,
        V_empty_kn=v_e,
        M_shaft_base_empty_knm=m_e,
        M_raft_empty_knm=m_re,
    )


# 6.3 ------------------------------------------------------------------------------


def _combinations(
    td: TakeDown,
    wind: WindResult,
    seis: SeismicResult | None,
    ccfg: Mapping[str, Any],
    rec: Recorder,
) -> list[CombinationRow]:
    rec.info(
        "COMB.water",
        "6.3",
        "Water in the combinations",
        f"water treated as {ccfg['water_treated_as']}; factors per combination in "
        "combinations.yaml",
        "combinations.yaml",
    )
    if seis is None:
        rec.info(
            "COMB.no_seismic",
            "6.3",
            "Accidental combinations",
            "no seismic action: accidental combinations not evaluated",
        )
    g_sb = rec(
        "COMB.G_sb",
        "6.3",
        "Self weight above the shaft base section",
        "G_sb = G_c + G_s",
        {"G_c": td.G_container_kn, "G_s": td.G_shaft_kn},
        lambda G_c, G_s: G_c + G_s,
        "kN",
    )
    rows = []
    for c in ccfg["combinations"]:
        if c["E"] and seis is None:
            continue
        for case in ("EMPTY", "FULL"):
            wa = td.W_water_kn if case == "FULL" else 0.0
            if seis is None:
                ve = mse = mre = 0.0
            elif case == "FULL":
                ve, mse, mre = seis.V_kn, seis.M_shaft_base_knm, seis.M_raft_knm
            else:
                ve, mse, mre = seis.V_empty_kn, seis.M_shaft_base_empty_knm, seis.M_raft_empty_knm
            pre = f"COMB.{c['name']}.{case}"
            sec = "6.3"
            ttl = f"{c['name']} ({c['type']}), tank {case.lower()}"
            ref = "combinations.yaml"
            fw = {"gW": c["W"], "gE": c["E"]}
            n_sb = rec(
                f"{pre}.N_sb", sec, f"{ttl} — N at shaft base",
                "N = gG * G_sb + gWa * Wa + gQ * Q",
                {"gG": c["G"], "G_sb": g_sb, "gWa": c["Wa"], "Wa": wa, "gQ": c["Q"],
                 "Q": td.Q_live_kn},
                lambda gG, G_sb, gWa, Wa, gQ, Q: gG * G_sb + gWa * Wa + gQ * Q, "kN", ref,
            )  # fmt: skip
            v_sb = rec(
                f"{pre}.V_sb", sec, f"{ttl} — V at shaft base", "V = gW * Vw + gE * VE",
                {**fw, "Vw": wind.V_kn, "VE": ve},
                lambda gW, gE, Vw, VE: gW * Vw + gE * VE, "kN", ref,
            )  # fmt: skip
            m_sb = rec(
                f"{pre}.M_sb", sec, f"{ttl} — M at shaft base", "M = gW * Mw + gE * ME",
                {**fw, "Mw": wind.M_shaft_base_knm, "ME": mse},
                lambda gW, gE, Mw, ME: gW * Mw + gE * ME, "kNm", ref,
            )  # fmt: skip
            n_rf = rec(
                f"{pre}.N_raft", sec, f"{ttl} — N at raft underside", "N_r = N + gG * G_r",
                {"N": n_sb, "gG": c["G"], "G_r": td.G_raft_kn},
                lambda N, gG, G_r: N + gG * G_r, "kN", ref,
            )  # fmt: skip
            v_rf = rec(
                f"{pre}.V_raft", sec, f"{ttl} — V at raft underside", "V_r = V",
                {"V": v_sb}, lambda V: V, "kN", ref,
            )  # fmt: skip
            m_rf = rec(
                f"{pre}.M_raft", sec, f"{ttl} — M at raft underside", "M_r = gW * Mw_r + gE * ME_r",
                {**fw, "Mw_r": wind.M_raft_knm, "ME_r": mre},
                lambda gW, gE, Mw_r, ME_r: gW * Mw_r + gE * ME_r, "kNm", ref,
            )  # fmt: skip
            rows.append(
                CombinationRow(
                    name=c["name"],
                    type=c["type"],
                    case=case,
                    N_shaft_base_kn=n_sb,
                    V_shaft_base_kn=v_sb,
                    M_shaft_base_knm=m_sb,
                    N_raft_kn=n_rf,
                    V_raft_kn=v_rf,
                    M_raft_knm=m_rf,
                )
            )
    return rows
