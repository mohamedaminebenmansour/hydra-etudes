"""M5 — Reinforced concrete design, BAEL 91 + Fascicule 74 practice (spec_M5).

`run(geom, loads, structure) -> (RCResult, list[CalcStep])`. Note sections:
9.1 roof, 9.2 ring beams, 9.3 wall (9.3.1 hoop bands, 9.3.2 base bending),
9.4 bottom slab, 9.5.5 shaft (M4 has 9.5.1-9.5.4).

Units: kN, m, kPa internally; stresses from bael91 in MPa are converted (x1000).
Steel areas in m2 (per metre width where stated: m2/m). Water-retaining elements
use the FTP steel stress (materials.yaml cracking_water_elements).

v1 simplifications (recorded in notes): bottom ring beam = hydrostatic hoop over
its height; bottom slab = circular plate on its edge (envelope simply supported /
fixed), the shaft support inside the edge is not modelled; shaft openings ignored.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np
from pydantic import BaseModel

from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import Geometry
from hydra_etudes.m3_loads import LoadsResult
from hydra_etudes.m4_structure import StructureResult
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
KPA = 1000.0  # MPa -> kPa


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #


class Bars(BaseModel):
    bar_mm: int
    count: float  # bars per metre per layer (distributed) or total count (ring)
    layers: int
    spacing_m: float | None
    As_prov_m2: float
    label: str
    fits: bool


class ElementDesign(BaseModel):
    element: str
    force: str  # description of the governing internal force
    As_req_m2: float
    As_min_m2: float
    bars: Bars
    checks_ok: bool
    steel_kg: float


class RCResult(BaseModel):
    elements: list[ElementDesign]
    steel_total_kg: float
    wall_bands: list[dict[str, Any]]  # band table: band, T, As_req, bars, As_prov, sigma_b
    shaft_As_total_m2: float
    all_ok: bool


# --------------------------------------------------------------------------- #
# Pure helpers (also used by the validator adapters)
# --------------------------------------------------------------------------- #


def ring_tension_steel(Tu_kn: float, fe_mpa: float, gamma_s: float) -> float:
    """Au = Tu / fsu [m2] (pure tension, ELU)."""
    return Tu_kn / (fe_mpa / gamma_s * KPA)


def hoop_steel(T_kn_per_m: float, sigma_s_mpa: float) -> float:
    """As = T / sigma_s [m2/m] (pure tension, ELS)."""
    return T_kn_per_m / (sigma_s_mpa * KPA)


def circular_plate_moments(p: float, a: float, nu: float, pcfg: Mapping[str, Any]) -> dict:
    """Timoshenko circular plate, uniform load p [kPa], radius a [m] -> kNm/m."""
    return {
        "ss_center": (pcfg["ss_center_k"] + nu) * p * a**2 / 16,
        "fixed_center": (pcfg["fixed_center_k"] + nu) * p * a**2 / 16,
        "fixed_edge": -p * a**2 / pcfg["fixed_edge_div"],
    }


def els_rect(m_ser: float, As: float, b: float, d: float, n: float) -> tuple[float, float]:
    """Elastic cracked rectangular section (singly reinforced): (sigma_bc, sigma_s) [kPa]."""
    if As <= 0:
        return math.inf, math.inf
    # b y^2 / 2 = n As (d - y)
    y = (-n * As + math.sqrt((n * As) ** 2 + 2 * b * n * As * d)) / b
    inertia = b * y**3 / 3 + n * As * (d - y) ** 2
    return m_ser * y / inertia, n * m_ser * (d - y) / inertia


def choose_bars(As_req: float, layers: int, rc: Mapping[str, Any]) -> Bars:
    """Distributed bars per metre: smallest diameter with spacing in [s_min, s_max]."""
    s_min, s_max = rc["spacing"]["min_m"], rc["spacing"]["max_m"]
    per_layer = As_req / layers
    n_min = math.ceil(1 / s_max - 1e-9)
    for dmm in rc["bars_mm"]:
        a = PI * (dmm / 1000) ** 2 / 4
        n = max(math.ceil(per_layer / a - 1e-9), n_min)
        if 1 / n >= s_min - 1e-9:
            return _bars(dmm, n, layers, a, True)
    dmm = rc["bars_mm"][-1]
    a = PI * (dmm / 1000) ** 2 / 4
    n = math.ceil(per_layer / a - 1e-9)
    return _bars(dmm, n, layers, a, False)


def _bars(dmm: int, n: int, layers: int, a: float, fits: bool) -> Bars:
    pre = f"{layers} × " if layers > 1 else ""
    return Bars(
        bar_mm=dmm,
        count=n,
        layers=layers,
        spacing_m=1 / n,
        As_prov_m2=layers * n * a,
        label=f"{pre}{n} HA{dmm}/ml (s = {100 / n:.0f} cm)",
        fits=fits,
    )


def choose_ring_bars(As_req: float, rc: Mapping[str, Any]) -> Bars:
    """Total bars in a ring beam section: smallest diameter with count <= max."""
    lo, hi = rc["ring_bars"]["min_count"], rc["ring_bars"]["max_count"]
    for dmm in rc["bars_mm"]:
        a = PI * (dmm / 1000) ** 2 / 4
        n = max(math.ceil(As_req / a - 1e-9), lo)
        if n <= hi:
            return Bars(
                bar_mm=dmm,
                count=n,
                layers=1,
                spacing_m=None,
                As_prov_m2=n * a,
                label=f"{n} HA{dmm}",
                fits=True,
            )
    dmm = rc["bars_mm"][-1]
    a = PI * (dmm / 1000) ** 2 / 4
    n = math.ceil(As_req / a - 1e-9)
    return Bars(
        bar_mm=dmm,
        count=n,
        layers=1,
        spacing_m=None,
        As_prov_m2=n * a,
        label=f"{n} HA{dmm}",
        fits=False,
    )


def wall_base_coefficient(h2_de: float, rc: Mapping[str, Any]) -> float:
    t = rc["wall_base_moment"]["table"]
    return float(np.interp(h2_de, [r["h2_de"] for r in t], [r["coef"] for r in t]))


# --------------------------------------------------------------------------- #
# Context
# --------------------------------------------------------------------------- #


class _Ctx:
    def __init__(self, cfgs: Mapping[str, Mapping[str, Any]]) -> None:
        def cfg(name: str) -> Mapping[str, Any]:
            return cfgs.get(name) or load_config(name)

        self.mat = cfg("materials")
        self.rc = cfg("rc_design")
        self.loads_cfg = cfg("loads")
        mats, _ = bael91.materials(mat=self.mat)
        self.m = mats
        self.fc28, self.fe, self.ft28 = mats.fc28_mpa, mats.fe_mpa, mats.ft28_mpa
        self.fbu = mats.fbu_mpa * KPA
        self.fbu_acc = mats.fbu_acc_mpa * KPA
        self.fsu = mats.fsu_mpa * KPA
        self.fsu_acc = mats.fsu_acc_mpa * KPA
        self.sigma_s_w = mats.sigma_s_water_mpa * KPA  # FTP for water-retaining elements
        self.sigma_s_fp = mats.sigma_s_FP_mpa * KPA
        self.sigma_bc = mats.sigma_bc_mpa * KPA
        self.es = self.mat["steel"]["es_mpa"] * KPA
        self.gc = self.mat["concrete"]["unit_weight_kn_m3"]
        self.gw = self.mat["water"]["unit_weight_kn_m3"]
        elu = next(
            c
            for c in cfg("combinations")["combinations"]
            if c["name"] == self.rc["elu_combination"]
        )
        self.kG, self.kWa, self.kQ = elu["G"], elu["Wa"], elu["Q"]
        self.n = self.rc["modular_ratio_n"]
        self.rho_s = self.rc["steel_density_kg_m3"]
        self.cracking = mats.cracking_water_elements


# --------------------------------------------------------------------------- #
# Section design: rectangular 1 m strip in bending (§3)
# --------------------------------------------------------------------------- #


def _rect_bending(
    rec: Recorder,
    cx: _Ctx,
    pid: str,
    sec: str,
    mu: float,
    mser: float,
    h: float,
    c: float,
    sigma_s_lim: float,
) -> tuple[float, float, bool]:
    """Returns (As_req, As_min, ok) for a 1 m wide strip. Moments in kNm/m."""
    b = 1.0
    d = rec(
        f"{pid}.d", sec, "Effective depth", "d = h - c", {"h": h, "c": c}, lambda h, c: h - c, "m"
    )
    mu_r = rec(
        f"{pid}.mu",
        sec,
        "Reduced moment",
        "mu = Mu / (b * d^2 * fbu)",
        {"Mu": mu, "b": b, "d": d, "fbu": cx.fbu},
        lambda Mu, b, d, fbu: Mu / (b * d**2 * fbu),
        "-",
        "BAEL 91 A.4.3",
    )
    ok = rec.check(
        f"{pid}.check_mu",
        sec,
        "No compression steel needed",
        "mu <= mu_l",
        mu_r,
        cx.rc["mu_limit"],
        "-",
        "mu",
        "mu_l",
        reference="BAEL 91",
    )
    alpha = rec(
        f"{pid}.alpha",
        sec,
        "Neutral axis ratio",
        "alpha = 1.25 * (1 - sqrt(1 - 2 * mu))",
        {"mu": min(mu_r, 0.5)},
        lambda mu: 1.25 * (1 - math.sqrt(1 - 2 * mu)),
        "-",
        "BAEL 91",
    )
    z = rec(
        f"{pid}.z",
        sec,
        "Lever arm",
        "z = d * (1 - 0.4 * alpha)",
        {"d": d, "alpha": alpha},
        lambda d, alpha: d * (1 - 0.4 * alpha),
        "m",
        "BAEL 91",
    )
    as_u = rec(
        f"{pid}.As_u",
        sec,
        "Steel area, ELU",
        "As_u = Mu / (z * fsu)",
        {"Mu": mu, "z": z, "fsu": cx.fsu},
        lambda Mu, z, fsu: Mu / (z * fsu),
        "m2/m",
        "BAEL 91",
    )
    # ELS: smallest As with sigma_s <= limit (bisection on the cracked elastic section)
    lo, hi = 1e-7, 0.05
    if mser > 0:
        for _ in range(60):
            mid = (lo + hi) / 2
            if els_rect(mser, mid, b, d, cx.n)[1] > sigma_s_lim:
                lo = mid
            else:
                hi = mid
    as_ser = rec(
        f"{pid}.As_ser",
        sec,
        f"Steel area, ELS ({cx.cracking})",
        "As_ser = As(sigma_s = sigma_s_lim)",
        {"Mser": mser, "sigma_s_lim": sigma_s_lim},
        lambda Mser, sigma_s_lim: hi if Mser > 0 else 0.0,
        "m2/m",
        "BAEL 91 A.4.5",
        note="cracked elastic section, n = 15, bisection",
    )
    as_min = rec(
        f"{pid}.As_min",
        sec,
        "Minimum steel (non-fragility)",
        "As_min = k * b * d * ft28 / fe",
        {"k": cx.rc["min_steel"]["bending_k"], "b": b, "d": d, "ft28": cx.ft28, "fe": cx.fe},
        lambda k, b, d, ft28, fe: k * b * d * ft28 / fe,
        "m2/m",
        "BAEL 91 A.4.2,1",
    )
    as_req = rec(
        f"{pid}.As_req",
        sec,
        "Steel area required",
        "As = max(As_u, As_ser, As_min)",
        {"As_u": as_u, "As_ser": as_ser, "As_min": as_min},
        lambda As_u, As_ser, As_min: max(As_u, As_ser, As_min),
        "m2/m",
    )
    sbc, _ = els_rect(mser, as_req, b, d, cx.n) if mser > 0 else (0.0, 0.0)
    ok &= rec.check(
        f"{pid}.check_sigma_bc",
        sec,
        "Concrete compression, ELS",
        "sigma_bc <= sigma_bc_lim",
        sbc,
        cx.sigma_bc,
        "kPa",
        "sigma_bc",
        "sigma_bc_lim",
        reference="BAEL 91 A.4.5,2",
    )
    return as_req, as_min, ok


def _rect_element(
    rec: Recorder,
    cx: _Ctx,
    name: str,
    pid: str,
    sec: str,
    mu: float,
    mser: float,
    h: float,
    c: float,
    sigma_lim: float,
    area_m2: float,
    directions: int,
    force: str,
) -> ElementDesign:
    as_req, as_min, ok = _rect_bending(rec, cx, pid, sec, mu, mser, h, c, sigma_lim)
    bars = choose_bars(as_req, 1, cx.rc)
    ok &= bars.fits
    kg = bars.As_prov_m2 * area_m2 * directions * cx.rho_s
    return ElementDesign(
        element=name,
        force=force,
        As_req_m2=as_req,
        As_min_m2=as_min,
        bars=bars,
        checks_ok=ok,
        steel_kg=kg,
    )


# --------------------------------------------------------------------------- #
# Elements
# --------------------------------------------------------------------------- #


def _roof(rec: Recorder, cx: _Ctx, geom: Geometry) -> tuple[list[ElementDesign], float, float]:
    """Returns (designs, ring tension ELS, ring tension ELU) for the top ring beam."""
    roof = geom.element("roof")
    q = cx.loads_cfg["roof_live_kn_m2"]
    pc = cx.rc["plate"]
    if geom.roof_type == "flat":
        t = roof.dims["t"]
        a = geom.R_int_m + geom.e_wall_m / 2
        g = cx.gc * t
        pu = rec(
            "ROOF.pu",
            "9.1",
            "Roof load, ELU",
            "pu = kG * g + kQ * q",
            {"kG": cx.kG, "g": g, "kQ": cx.kQ, "q": q},
            lambda kG, g, kQ, q: kG * g + kQ * q,
            "kPa",
        )
        mu = rec(
            "ROOF.Mu",
            "9.1",
            "Moment at centre, ELU (simply supported)",
            "Mu = (k + nu) * pu * a^2 / 16",
            {"k": pc["ss_center_k"], "nu": pc["nu_elu"], "pu": pu, "a": a},
            lambda k, nu, pu, a: (k + nu) * pu * a**2 / 16,
            "kNm/m",
            "Timoshenko",
        )
        ms = rec(
            "ROOF.Mser",
            "9.1",
            "Moment at centre, ELS",
            "Ms = (k + nu) * p * a^2 / 16",
            {"k": pc["ss_center_k"], "nu": pc["nu_els"], "p": g + q, "a": a},
            lambda k, nu, p, a: (k + nu) * p * a**2 / 16,
            "kNm/m",
            "Timoshenko",
        )
        d = _rect_element(
            rec,
            cx,
            "roof slab",
            "ROOF",
            "9.1",
            mu,
            ms,
            t,
            cx.rc["cover"]["other_m"],
            cx.sigma_s_fp,
            PI * a**2,
            2,
            f"Mu = {mu:.1f} kNm/m",
        )
        return [d], 0.0, 0.0
    # dome: membrane forces
    t, r_d = roof.dims["t"], roof.dims["R_d"]
    r = geom.R_int_m
    g = cx.gc * t
    phi0 = rec(
        "ROOF.phi0",
        "9.1",
        "Dome half-opening angle",
        "phi0 = asin(r / R_d)",
        {"r": r, "R_d": r_d},
        lambda r, R_d: math.asin(r / R_d),
        "rad",
    )
    out = {}
    for tag, p in (("ser", g + q), ("u", cx.kG * g + cx.kQ * q)):
        n_phi = rec(
            f"ROOF.Nphi_{tag}",
            "9.1",
            f"Meridian force at the base ({tag})",
            "Nphi = -p * R_d / (1 + cos(phi0))",
            {"p": p, "R_d": r_d, "phi0": phi0},
            lambda p, R_d, phi0: -p * R_d / (1 + math.cos(phi0)),
            "kN/m",
            "membrane theory",
        )
        rec(
            f"ROOF.Ntheta_{tag}",
            "9.1",
            f"Hoop force at the base ({tag})",
            "Ntheta = p * R_d * (1 / (1 + cos(phi0)) - cos(phi0))",
            {"p": p, "R_d": r_d, "phi0": phi0},
            lambda p, R_d, phi0: p * R_d * (1 / (1 + math.cos(phi0)) - math.cos(phi0)),
            "kN/m",
            "membrane theory",
        )
        hth = rec(
            f"ROOF.H_{tag}",
            "9.1",
            f"Horizontal thrust at the base ({tag})",
            "H = -Nphi * cos(phi0)",
            {"Nphi": n_phi, "phi0": phi0},
            lambda Nphi, phi0: -Nphi * math.cos(phi0),
            "kN/m",
        )
        out[tag] = (n_phi, hth)
    sig = abs(out["ser"][0]) / t
    ok = rec.check(
        "ROOF.check_sigma",
        "9.1",
        "Dome compression, ELS",
        "sigma <= sigma_bc_lim",
        sig,
        cx.sigma_bc,
        "kPa",
        "sigma",
        "sigma_bc_lim",
    )
    as_min = rec(
        "ROOF.As_min",
        "9.1",
        "Dome minimum steel (each direction)",
        "As = rho * t",
        {"rho": cx.rc["min_steel"]["dome_ratio"], "t": t},
        lambda rho, t: rho * t,
        "m2/m",
        note="minimum steel governs (compressed shell)",
    )
    bars = choose_bars(as_min, 1, cx.rc)
    area = 2 * PI * r_d * roof.dims["f_d"]
    d = ElementDesign(
        element="roof dome",
        force=f"Nphi = {out['u'][0]:.1f} kN/m",
        As_req_m2=as_min,
        As_min_m2=as_min,
        bars=bars,
        checks_ok=ok and bars.fits,
        steel_kg=bars.As_prov_m2 * area * 2 * cx.rho_s,
    )
    t_ser = rec(
        "ROOF.T_ring_ser",
        "9.2",
        "Top ring tension from the dome thrust (ELS)",
        "T = H * r",
        {"H": out["ser"][1], "r": r},
        lambda H, r: H * r,
        "kN",
    )
    t_u = rec(
        "ROOF.T_ring_u",
        "9.2",
        "Top ring tension from the dome thrust (ELU)",
        "T = H * r",
        {"H": out["u"][1], "r": r},
        lambda H, r: H * r,
        "kN",
    )
    return [d], t_ser, t_u


def _ring(
    rec: Recorder,
    cx: _Ctx,
    name: str,
    pid: str,
    t_ser: float,
    t_u: float,
    b: float,
    h: float,
    r_axis: float,
    note: str = "",
) -> ElementDesign:
    sec = "9.2"
    au = rec(
        f"{pid}.Au",
        sec,
        f"{name}: steel for tension, ELU",
        "Au = Tu / fsu",
        {"Tu": t_u, "fsu": cx.fsu},
        lambda Tu, fsu: Tu / fsu,
        "m2",
        "BAEL 91",
        note=note,
    )
    a_ser = rec(
        f"{pid}.As_ser",
        sec,
        f"{name}: steel for tension, ELS ({cx.cracking})",
        "As = T / sigma_s",
        {"T": t_ser, "sigma_s": cx.sigma_s_w},
        lambda T, sigma_s: T / sigma_s,
        "m2",
        "BAEL 91 A.4.5",
    )
    a_min = rec(
        f"{pid}.As_min",
        sec,
        f"{name}: minimum steel (non-fragility)",
        "As_min = B * ft28 / fe",
        {"B": b * h, "ft28": cx.ft28, "fe": cx.fe},
        lambda B, ft28, fe: B * ft28 / fe,
        "m2",
        "BAEL 91 A.4.2",
    )
    a_req = max(au, a_ser, a_min)
    bars = choose_ring_bars(a_req, cx.rc)
    ok = rec.check(
        f"{pid}.check_As",
        sec,
        f"{name}: steel provided",
        "As_prov >= As_req",
        bars.As_prov_m2,
        a_req,
        "m2",
        "As_prov",
        "As_req",
        sense=">=",
    )
    return ElementDesign(
        element=name,
        force=f"Tu = {t_u:.1f} kN",
        As_req_m2=a_req,
        As_min_m2=a_min,
        bars=bars,
        checks_ok=ok and bars.fits,
        steel_kg=bars.As_prov_m2 * 2 * PI * r_axis * cx.rho_s,
    )


def _wall(
    rec: Recorder, cx: _Ctx, geom: Geometry, loads: LoadsResult
) -> tuple[list[ElementDesign], list[dict[str, Any]]]:
    e = geom.e_wall_m
    d_mean = geom.D_m + e
    k_ft = cx.rc["watertightness"]["k_ft28"]
    sb_lim = k_ft * cx.ft28 * KPA
    rows, designs = [], []
    for band in loads.hoop.bands:
        pid, sec = f"WALL.B{band.band}", "9.3.1"
        t = band.T_kn_per_m
        tu = cx.kWa * t
        as_u = rec(
            f"{pid}.As_u",
            sec,
            f"Hoop steel band {band.band}, ELU",
            "As_u = Tu / fsu",
            {"Tu": tu, "fsu": cx.fsu},
            lambda Tu, fsu: Tu / fsu,
            "m2/m",
            "BAEL 91",
        )
        as_ser = rec(
            f"{pid}.As_ser",
            sec,
            f"Hoop steel band {band.band}, ELS ({cx.cracking})",
            "As = T / sigma_s",
            {"T": t, "sigma_s": cx.sigma_s_w},
            lambda T, sigma_s: T / sigma_s,
            "m2/m",
            "BAEL 91 A.4.5 / Fascicule 74",
        )
        mt = cx.rc["min_steel"]
        if mt["tension"] == "non_fragility":
            as_min = rec(
                f"{pid}.As_min",
                sec,
                f"Minimum hoop steel band {band.band}",
                "As_min = e * 1 * ft28 / fe",
                {"e": e, "ft28": cx.ft28, "fe": cx.fe},
                lambda e, ft28, fe: e * ft28 / fe,
                "m2/m",
                "BAEL 91 A.4.2",
            )
        else:
            as_min = rec(
                f"{pid}.As_min",
                sec,
                f"Minimum hoop steel band {band.band}",
                "As_min = rho * e",
                {"rho": mt["tension_ratio"], "e": e},
                lambda rho, e: rho * e,
                "m2/m",
            )
        as_req = max(as_u, as_ser, as_min)
        bars = choose_bars(as_req, 2, cx.rc)
        sb = rec(
            f"{pid}.sigma_b",
            sec,
            f"Concrete tension band {band.band} (watertightness)",
            "sigma_b = T / (e * 1 + n * As)",
            {"T": t, "e": e, "n": cx.n, "As": bars.As_prov_m2},
            lambda T, e, n, As: T / (e + n * As),
            "kPa",
            "Fascicule 74 practice",
            note="criterion and limit TO CONFIRM BY ENGINEER (rc_design.yaml)",
        )
        ok = rec.check(
            f"{pid}.check_watertight",
            sec,
            f"Watertightness band {band.band}",
            "sigma_b <= k * ft28",
            sb,
            sb_lim,
            "kPa",
            "sigma_b",
            "k * ft28",
            reference="Fascicule 74 practice",
        )
        kg = bars.As_prov_m2 * (band.z_top_m - band.z_bottom_m) * PI * d_mean * cx.rho_s
        rows.append(
            {
                "band": band.band,
                "T_kn_per_m": t,
                "As_req_m2": as_req,
                "bars": bars.label,
                "As_prov_m2": bars.As_prov_m2,
                "sigma_b_kpa": sb,
                "ok": str(ok),
            }
        )
        designs.append(
            ElementDesign(
                element=f"wall hoop band {band.band}",
                force=f"T = {t:.1f} kN/m",
                As_req_m2=as_req,
                As_min_m2=as_min,
                bars=bars,
                checks_ok=ok and bars.fits,
                steel_kg=kg,
            )
        )
    # 9.3.2 vertical bending at the base
    hw = geom.Hw_m
    method = cx.rc["wall_base_moment"]["method"]
    if method == "table":
        ratio = rec(
            "WALL.base.h2de",
            "9.3.2",
            "Shell parameter",
            "x = Hw^2 / (D * e)",
            {"Hw": hw, "D": geom.D_m, "e": e},
            lambda Hw, D, e: Hw**2 / (D * e),
            "-",
        )
        coef = rec(
            "WALL.base.coef",
            "9.3.2",
            "Base moment coefficient",
            "k = table(x)",
            {"x": ratio},
            lambda x: wall_base_coefficient(x, cx.rc),
            "-",
            "rc_design.yaml wall_base_moment.table (DEMO)",
        )
        ms = rec(
            "WALL.base.Mser",
            "9.3.2",
            "Wall base moment, ELS (shell coefficients)",
            "M = k * gamma_w * Hw^3",
            {"k": coef, "gamma_w": cx.gw, "Hw": hw},
            lambda k, gamma_w, Hw: k * gamma_w * Hw**3,
            "kNm/m",
            note="method: table",
        )
    else:
        ms = rec(
            "WALL.base.Mser",
            "9.3.2",
            "Wall base moment, ELS (simplified)",
            "M = k * gamma_w * Hw^3 / 6",
            {"k": cx.rc["wall_base_moment"]["simplified_k"], "gamma_w": cx.gw, "Hw": hw},
            lambda k, gamma_w, Hw: k * gamma_w * Hw**3 / 6,
            "kNm/m",
            note="method: simplified",
        )
    mu = rec(
        "WALL.base.Mu",
        "9.3.2",
        "Wall base moment, ELU",
        "Mu = k_Wa * M",
        {"k_Wa": cx.kWa, "M": ms},
        lambda k_Wa, M: k_Wa * M,
        "kNm/m",
    )
    d = _rect_element(
        rec,
        cx,
        "wall vertical (base)",
        "WALL.base",
        "9.3.2",
        mu,
        ms,
        e,
        cx.rc["cover"]["water_m"],
        cx.sigma_s_w,
        PI * d_mean * geom.Hp_m,
        2,
        f"Mu = {mu:.1f} kNm/m",
    )
    designs.append(d)
    return designs, rows


def _bottom(rec: Recorder, cx: _Ctx, geom: Geometry) -> list[ElementDesign]:
    sec = "9.4"
    pc = cx.rc["plate"]
    t = geom.element("bottom_slab").dims["t"]
    a = geom.R_int_m
    pw, pg = cx.gw * geom.Hw_m, cx.gc * t
    p_ser = rec(
        "SLAB.p_ser",
        sec,
        "Bottom slab load, ELS",
        "p = gamma_w * Hw + gamma_c * t",
        {"gamma_w": cx.gw, "Hw": geom.Hw_m, "gamma_c": cx.gc, "t": t},
        lambda gamma_w, Hw, gamma_c, t: gamma_w * Hw + gamma_c * t,
        "kPa",
    )
    p_u = rec(
        "SLAB.p_u",
        sec,
        "Bottom slab load, ELU",
        "pu = k_Wa * p_w + k_G * p_g",
        {"k_Wa": cx.kWa, "p_w": pw, "k_G": cx.kG, "p_g": pg},
        lambda k_Wa, p_w, k_G, p_g: k_Wa * p_w + k_G * p_g,
        "kPa",
    )
    mu = circular_plate_moments(p_u, a, pc["nu_elu"], pc)
    ms = circular_plate_moments(p_ser, a, pc["nu_els"], pc)
    edge = pc["bottom_slab_edge"]
    out = []
    span_u = {
        "simply_supported": mu["ss_center"],
        "fixed": mu["fixed_center"],
        "envelope": max(mu["ss_center"], mu["fixed_center"]),
    }[edge]
    span_s = {
        "simply_supported": ms["ss_center"],
        "fixed": ms["fixed_center"],
        "envelope": max(ms["ss_center"], ms["fixed_center"]),
    }[edge]
    rec(
        "SLAB.Mu_span",
        sec,
        f"Span moment at centre, ELU ({edge})",
        "Mu = (k + nu) * pu * a^2 / 16",
        {
            "k": pc["ss_center_k"] if edge != "fixed" else pc["fixed_center_k"],
            "nu": pc["nu_elu"],
            "pu": p_u,
            "a": a,
        },
        lambda k, nu, pu, a: (k + nu) * pu * a**2 / 16,
        "kNm/m",
        "Timoshenko",
        note="envelope of simply supported and fixed edge" if edge == "envelope" else "",
    )
    area = PI * a**2
    c = cx.rc["cover"]["water_m"]
    out.append(
        _rect_element(
            rec,
            cx,
            "bottom slab (span, bottom face)",
            "SLAB.span",
            sec,
            span_u,
            span_s,
            t,
            c,
            cx.sigma_s_w,
            area,
            2,
            f"Mu = {span_u:.1f} kNm/m",
        )
    )
    if edge in ("fixed", "envelope"):
        eu = rec(
            "SLAB.Mu_edge",
            sec,
            "Edge moment, ELU (fixed edge)",
            "Mu = pu * a^2 / k",
            {"pu": p_u, "a": a, "k": pc["fixed_edge_div"]},
            lambda pu, a, k: pu * a**2 / k,
            "kNm/m",
            "Timoshenko",
        )
        es = abs(ms["fixed_edge"])
        out.append(
            _rect_element(
                rec,
                cx,
                "bottom slab (edge, top face)",
                "SLAB.edge",
                sec,
                eu,
                es,
                t,
                c,
                cx.sigma_s_w,
                area,
                2,
                f"Mu = {eu:.1f} kNm/m",
            )
        )
    return out


# --------------------------------------------------------------------------- #
# Shaft: annular section, ELU numerical integration (§7)
# --------------------------------------------------------------------------- #


class _Annulus:
    def __init__(self, r_e: float, r_i: float, c: float, sc: Mapping[str, Any]) -> None:
        nt, nr = sc["n_theta"], sc["n_r"]
        th = (np.arange(nt) + 0.5) * 2 * PI / nt
        rr = np.linspace(r_i, r_e, nr + 1)
        r_mid = (rr[:-1] + rr[1:]) / 2
        self.yc = (r_mid[:, None] * np.cos(th)[None, :]).ravel()
        self.ac = ((rr[1:] ** 2 - rr[:-1] ** 2)[:, None] / 2 * (2 * PI / nt) * np.ones(nt)).ravel()
        r_out, r_in = r_e - c, r_i + c
        self.ys = np.concatenate([r_out * np.cos(th), r_in * np.cos(th)])
        self.r_e = r_e
        self.d_s = r_e + r_out  # depth of the most tensile steel from the compressed fibre
        self.h = 2 * r_e
        self.ns = 2 * nt
        self.eps_cu, self.eps_c2, self.eps_su = sc["eps_cu"], sc["eps_c2"], sc["eps_su"]

    def forces(
        self, x: Any, As: float, fbu: float, fsu: float, es: float
    ) -> tuple[np.ndarray, np.ndarray]:
        """(N, M) for neutral axis depth(s) x (array), compression > 0, about the centre.
        Pivots BAEL: A (steel 10 per mille), B (concrete 3.5 per mille), C (2 per mille at 3h/7)."""
        x = np.atleast_1d(np.asarray(x, dtype=float))
        x_ab = self.eps_cu / (self.eps_cu + self.eps_su) * self.d_s
        k = np.where(
            x <= x_ab,
            self.eps_su / np.maximum(self.d_s - x, 1e-12),
            np.where(
                x <= self.h, self.eps_cu / x, self.eps_c2 / np.maximum(x - 3 * self.h / 7, 1e-12)
            ),
        )
        eps_c = k[:, None] * (x[:, None] - (self.r_e - self.yc[None, :]))
        e = np.minimum(np.clip(eps_c, 0, None) / self.eps_c2, 1.0)
        sc = fbu * (1 - (1 - e) ** 2) * (eps_c > 0)
        eps_s = k[:, None] * (x[:, None] - (self.r_e - self.ys[None, :]))
        ss = np.clip(es * eps_s, -fsu, fsu)
        a_s = As / self.ns
        n = sc @ self.ac + ss.sum(axis=1) * a_s
        m = sc @ (self.ac * self.yc) + (ss @ self.ys) * a_s
        return n, m

    def m_rd(self, n_ed: float, As: float, fbu: float, fsu: float, es: float) -> float:
        """Resisting moment for an axial force n_ed; -inf if N_ed is outside the range.
        Vectorised search over the neutral axis depth x, from x -> -inf (pivot A, uniform
        tension at eps_su) to x -> +inf (pivot C, uniform compression): log-spaced
        depths on both sides, then 60 linear points in the bracket."""
        span = np.geomspace(1e-6, 50 * self.h, 60)
        xs = np.concatenate([-span[::-1] * 1e3, span])
        n, _ = self.forces(xs, As, fbu, fsu, es)
        if not (n[0] <= n_ed <= n[-1]):
            return -math.inf
        i = int(np.searchsorted(n, n_ed))
        i = min(max(i, 1), len(xs) - 1)
        xs2 = np.linspace(xs[i - 1], xs[i], 60)
        n2, m2 = self.forces(xs2, As, fbu, fsu, es)
        order = np.argsort(n2)
        return float(np.interp(n_ed, n2[order], m2[order]))


def _shaft(
    rec: Recorder, cx: _Ctx, geom: Geometry, st: StructureResult
) -> tuple[ElementDesign, float]:
    sec = "9.5.5"
    sc = cx.rc["shaft_integration"]
    r_e = geom.shaft_d_ext_m / 2
    r_i = geom.shaft_d_int_m / 2
    c = cx.rc["cover"]["other_m"]
    ann = _Annulus(r_e, r_i, c, sc)
    area = st.A_m2
    ms_cfg = cx.rc["min_steel"]
    as_min = rec(
        "SHAFT.As_min",
        sec,
        "Minimum vertical steel",
        "As_min = rho_v * A",
        {"rho_v": ms_cfg["shaft_vertical_ratio"], "A": area},
        lambda rho_v, A: rho_v * A,
        "m2",
        "rc_design.yaml (DEMO)",
    )
    design = [r for r in st.table if r.type in ("ELU", "ACC")]
    at_base = [r for r in design if r.x_m == 0.0]  # base governs a cantilever: size on it

    def ok_for(As: float, rows: list[Any]) -> bool:
        for r in sorted(rows, key=lambda r: -r.M_knm):
            fb, fs = (cx.fbu_acc, cx.fsu_acc) if r.type == "ACC" else (cx.fbu, cx.fsu)
            if ann.m_rd(r.N_kn, As, fb, fs, cx.es) < r.M_knm:
                return False
        return True

    as_max = sc["max_steel_ratio"] * area
    fits = ok_for(as_max, at_base)
    if ok_for(as_min, at_base):
        as_req = as_min
    elif not fits:
        as_req = as_max
    else:
        lo, hi = as_min, as_max
        for _ in range(16):  # (As_max - As_min) / 2^16: ~0.1 cm2 for the demo shaft
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if ok_for(mid, at_base) else (mid, hi)
        as_req = hi
    # then every section once (raise by 5 % steps if an upper section governed)
    while fits and not ok_for(as_req, design) and as_req < as_max:
        as_req = min(as_req * 1.05, as_max)
    fits = fits and ok_for(as_req, design)
    gov = max(design, key=lambda r: r.M_knm)
    fb, fs = (cx.fbu_acc, cx.fsu_acc) if gov.type == "ACC" else (cx.fbu, cx.fsu)
    as_cap = rec(
        "SHAFT.As_req",
        sec,
        "Vertical steel required (N + M, all ELU/ACC sections)",
        "As = min As with M_Rd(N_Ed) >= M_Ed",
        {"As_min": as_min},
        lambda As_min: max(as_req, As_min),
        "m2",
        "BAEL 91 A.4.3 (pivots A/B/C)",
        note="annular section, parabola-rectangle concrete, elastic-plastic steel, "
        f"{sc['n_theta']} x {sc['n_r']} fibres, 2 steel layers; openings ignored (v1)",
    )
    m_rd = rec(
        "SHAFT.M_Rd",
        sec,
        f"Resisting moment for the governing case ({gov.combination} "
        f"{gov.case}, z = {gov.z_m:.2f} m)",
        "M_Rd = M_Rd(N_Ed, As)",
        {"N_Ed": gov.N_kn, "As": as_cap},
        lambda N_Ed, As: ann.m_rd(N_Ed, As, fb, fs, cx.es),
        "kNm",
        "BAEL 91",
    )
    ok = rec.check(
        "SHAFT.check_MRd",
        sec,
        "Shaft bending capacity",
        "M_Ed <= M_Rd",
        gov.M_knm,
        m_rd,
        "kNm",
        "M_Ed",
        "M_Rd",
        note="" if fits else "max steel ratio exceeded: increase shaft thickness",
    )
    # ELS: sigma = N/A + M/W
    w_el = PI * (r_e**4 - r_i**4) / (4 * r_e)
    els = [r for r in st.table if r.type == "ELS"]
    g_els = max(els, key=lambda r: r.N_kn / area + r.M_knm / w_el)
    s_max = rec(
        "SHAFT.sigma_els",
        sec,
        f"Concrete stress, ELS ({g_els.combination} {g_els.case})",
        "sigma = N / A + M / W",
        {"N": g_els.N_kn, "A": area, "M": g_els.M_knm, "W": w_el},
        lambda N, A, M, W: N / A + M / W,
        "kPa",
    )
    ok &= rec.check(
        "SHAFT.check_sigma_els",
        sec,
        "Concrete compression, ELS",
        "sigma <= sigma_bc_lim",
        s_max,
        cx.sigma_bc,
        "kPa",
        "sigma",
        "sigma_bc_lim",
    )
    # shear: tau = 2 V / A (thin annulus)
    tau_c = cx.rc["tau_u"]
    worst_tau = []
    for r in design:
        gb = cx.mat["gamma_b"]["accidental" if r.type == "ACC" else "durable"]
        lim = min(tau_c["k_fc"] * cx.fc28 / gb, tau_c["max_mpa"]) * KPA
        worst_tau.append((2 * r.V_kn / area / lim, r, lim))
    ratio, r_t, lim = max(worst_tau, key=lambda x: x[0])
    tau = rec(
        "SHAFT.tau",
        sec,
        f"Shear stress ({r_t.combination} {r_t.case})",
        "tau = 2 * V / A",
        {"V": r_t.V_kn, "A": area},
        lambda V, A: 2 * V / A,
        "kPa",
        "thin annulus",
    )
    ok &= rec.check(
        "SHAFT.check_tau",
        sec,
        "Shear stress limit",
        "tau <= tau_lim",
        tau,
        lim,
        "kPa",
        "tau",
        "tau_lim",
        reference="BAEL 91 A.5.1,21 (FP/FTP)",
    )
    # bars: 2 layers around the mean circumferences
    d_mean = (geom.shaft_d_ext_m + geom.shaft_d_int_m) / 2
    per_m = as_cap / (PI * d_mean)  # m2 per metre of circumference (both layers)
    bars = choose_bars(per_m, 2, cx.rc)
    as_h = ms_cfg["shaft_horizontal_ratio"] * geom.shaft_thickness_m  # m2/m of height
    kg = (bars.As_prov_m2 * PI * d_mean * st.L_m + as_h * st.L_m * PI * d_mean) * cx.rho_s
    rec(
        "SHAFT.steel_kg",
        sec,
        "Shaft steel weight (vertical + horizontal)",
        "W = (As_v + As_h) * L * rho_s",
        {
            "As_v": bars.As_prov_m2 * PI * d_mean,
            "As_h": as_h * PI * d_mean,
            "L": st.L_m,
            "rho_s": cx.rho_s,
        },
        lambda As_v, As_h, L, rho_s: (As_v + As_h) * L * rho_s,
        "kg",
    )
    d = ElementDesign(
        element="shaft (vertical, per m of circumference)",
        force=f"N = {gov.N_kn:.0f} kN, M = {gov.M_knm:.0f} kNm, As total = {as_cap * 1e4:.1f} cm2",
        As_req_m2=per_m,
        As_min_m2=as_min / (PI * d_mean),
        bars=bars,
        checks_ok=ok and bars.fits and fits,
        steel_kg=kg,
    )
    return d, as_cap


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #


def run(
    geom: Geometry,
    loads: LoadsResult,
    structure: StructureResult,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[RCResult, list[CalcStep]]:
    cx = _Ctx(cfgs or {})
    rec = Recorder("M5", "spec_M5")
    roof, t_ser, t_u = _roof(rec, cx, geom)
    elements = list(roof)
    rt = geom.element("top_ring_beam").dims
    elements.append(
        _ring(
            rec,
            cx,
            "top ring beam",
            "RING.top",
            t_ser,
            t_u,
            rt["b"],
            rt["h"],
            geom.R_int_m + rt["b"] / 2,
            "flat roof: no thrust (minimum steel)" if geom.roof_type == "flat" else "dome thrust",
        )
    )
    rb = geom.element("bottom_ring_beam").dims
    t_b_ser = rec(
        "RING.bottom.T",
        "9.2",
        "Bottom ring tension (hydrostatic over its height)",
        "T = gamma_w * Hw * R * h_rb",
        {"gamma_w": cx.gw, "Hw": geom.Hw_m, "R": geom.R_int_m, "h_rb": rb["h"]},
        lambda gamma_w, Hw, R, h_rb: gamma_w * Hw * R * h_rb,
        "kN",
        note="v1 simplification: bending from the support not modelled",
    )
    elements.append(
        _ring(
            rec,
            cx,
            "bottom ring beam",
            "RING.bottom",
            t_b_ser,
            cx.kWa * t_b_ser,
            rb["b"],
            rb["h"],
            geom.R_int_m + rb["b"] / 2,
        )
    )
    wall, bands = _wall(rec, cx, geom, loads)
    elements += wall
    elements += _bottom(rec, cx, geom)
    shaft, as_shaft = _shaft(rec, cx, geom, structure)
    elements.append(shaft)
    total = sum(e.steel_kg for e in elements)
    rec(
        "STEEL.total",
        "9.5.5",
        "Total steel weight (tank + shaft)",
        "W = sum(W_i)",
        {},
        lambda: total,
        "kg",
    )
    return RCResult(
        elements=elements,
        steel_total_kg=total,
        wall_bands=bands,
        shaft_As_total_m2=as_shaft,
        all_ok=all(e.checks_ok for e in elements),
    ), rec.steps
