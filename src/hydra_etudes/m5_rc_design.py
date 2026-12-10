"""M5 — Reinforced concrete design, BAEL 91 + Fascicule 74 practice (spec_M5).

`run(geom, loads, structure) -> (RCResult, list[CalcStep])`. Note sections:
9.1 roof, 9.2 ring beams, 9.3 wall (9.3.1 hoop bands, 9.3.2 base bending),
9.4 bottom slab, 9.5.5 shaft (M4 has 9.5.1-9.5.4).

Units: kN, m, kPa internally; stresses from bael91 in MPa are converted (x1000).
Steel areas in m2 (per metre width where stated: m2/m). Water-retaining elements
use the FTP steel stress (materials.yaml cracking_water_elements).

Bottom slab: circular plate on the shaft (ring support at the shaft mean radius),
free edge loaded by wall + ring beams + roof, enveloped with the inner panel simply
supported / fixed on the shaft. Bottom ring: tension T = V0 R from the wall base
shear, hoop bending from the slab edge moment Mt(a). v1: shaft openings ignored.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from pydantic import BaseModel

from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import Geometry
from hydra_etudes.m3_loads import LoadsResult
from hydra_etudes.m4_structure import StructureResult
from hydra_etudes.trace import CalcStep, Recorder, check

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
    part: str  # M2 element whose concrete holds this steel
    step: str  # id prefix of its steps in the trace, e.g. "M5.WALL.B1"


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


class RingPlate:
    """Solid circular plate, radius a, free edge, on a rigid ring support at radius b.

    Axisymmetric Kirchhoff plate (Timoshenko & Woinowsky-Krieger, ch. 3), load p_in on
    r < b, p_out on b < r < a, line load q at r = a, all in the same direction
    (towards +w). Deflection per region (D = 1, moments do not depend on D):
        w = p r^4 / 64 + A r^2 + B + C ln r + E r^2 ln r   (C = E = 0 for r < b)
    Six conditions: w(b-) = w(b+) = 0, w' and Mr continuous at b, Mr(a) = 0,
    Qr(a) = q. Sign: M > 0 = tension on the face away from the load (far face).
    If b >= a the plate is simply supported on its edge.
    """

    def __init__(self, p_in: float, p_out: float, q: float, a: float, b: float, nu: float):
        self.p_in, self.p_out, self.q, self.a, self.b, self.nu = p_in, p_out, q, a, b, nu
        self.edge = b >= a
        if self.edge:  # simply supported at r = a: Mr(a) = 0
            a1 = -p_in * a**2 * (3 + nu) / (32 * (1 + nu))
            self.c1 = (a1, -p_in * a**4 / 64 - a1 * a**2)
            self.c2 = (0.0, 0.0, 0.0, 0.0)
            return
        lb, la, dp = math.log(b), math.log(a), p_in - p_out
        m = np.array(
            [
                [b**2, 1, 0, 0, 0, 0],
                [0, 0, b**2, 1, lb, b**2 * lb],
                [2 * b, 0, -2 * b, 0, -1 / b, -(2 * b * lb + b)],
                [2, 0, -2, 0, 1 / b**2, -(2 * lb + 3)],
                [0, 0, -2 * (1 + nu), 0, (1 - nu) / a**2, -(2 * (1 + nu) * la + 3 + nu)],
                [0, 0, 0, 0, 0, -4 / a],
            ]
        )
        rhs = np.array(
            [
                -p_in * b**4 / 64,
                -p_out * b**4 / 64,
                -dp * b**3 / 16,
                -3 * dp * b**2 / 16,
                (3 + nu) * p_out * a**2 / 16,
                q + p_out * a / 2,
            ]
        )
        x = np.linalg.solve(m, rhs)
        self.c1 = (float(x[0]), float(x[1]))
        self.c2 = tuple(float(v) for v in x[2:])

    def _coef(self, r: float) -> tuple[float, float, float, float]:
        if self.edge or r <= self.b:
            return self.p_in, self.c1[0], 0.0, 0.0
        p, a2, _, c2, e2 = self.p_out, *self.c2
        return p, a2, c2, e2

    def mr(self, r: float) -> float:
        p, a_, c_, e_ = self._coef(r)
        nu = self.nu
        lr = math.log(r) if r > 0 else 0.0
        val = 2 * a_ * (1 + nu) + (3 + nu) * p * r**2 / 16
        if c_ or e_:
            val += -(1 - nu) * c_ / r**2 + e_ * (2 * (1 + nu) * lr + 3 + nu)
        return -val

    def mt(self, r: float) -> float:
        p, a_, c_, e_ = self._coef(r)
        nu = self.nu
        lr = math.log(r) if r > 0 else 0.0
        val = 2 * a_ * (1 + nu) + (1 + 3 * nu) * p * r**2 / 16
        if c_ or e_:
            val += (1 - nu) * c_ / r**2 + e_ * (2 * (1 + nu) * lr + 1 + 3 * nu)
        return -val

    def reaction(self) -> float:
        """Ring reaction per metre of support (kN/m)."""
        b, a = self.b, self.a
        if self.edge:
            return self.p_in * a / 2 + self.q
        return (self.p_in * b**2 + self.p_out * (a**2 - b**2) + 2 * a * self.q) / (2 * b)

    def extremes(self, n: int) -> dict[str, tuple[float, float]]:
        """Max positive and max negative of Mr and Mt on n points per region: (M, r)."""
        rs = np.linspace(0.0, min(self.a, self.b), n)
        if not self.edge:
            rs = np.concatenate([rs, np.linspace(self.b, self.a, n)])
        vals = [(max(self.mr(r), self.mt(r)), min(self.mr(r), self.mt(r)), r) for r in rs]
        pos = max(vals, key=lambda v: v[0])
        neg = min(vals, key=lambda v: v[1])
        return {"positive": (pos[0], float(pos[2])), "negative": (neg[1], float(neg[2]))}


def ring_plate(p_in: float, p_out: float, q: float, a: float, b: float, nu: float) -> RingPlate:
    return RingPlate(p_in, p_out, q, a, b, nu)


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


def bar_checks(
    elements: Sequence[ElementDesign], steps: Sequence[CalcStep], rc: Mapping[str, Any]
) -> list[CalcStep]:
    """`Bars.fits` as traced checks: the chosen bars respect the smallest spacing or the largest
    number of bars (rc_design.yaml). `steps` = steps of the same run, for the note section.

    The design loop adds them to the trace after its last run: they do not drive the sizing.
    No margin: the number of bars is chosen to reach the limit, a small margin means nothing.
    """
    section = {s.id: s.section for s in steps}
    out = []
    for e in elements:
        if e.bars.spacing_m is None:
            what, crit = "number of bars", "n <= n_max"
            lhs, rhs, unit = e.bars.count, rc["ring_bars"]["max_count"], "-"
        else:
            what, crit = "bar spacing", "s >= s_min"
            lhs, rhs, unit = e.bars.spacing_m, rc["spacing"]["min_m"], "m"
        left, sense, right = crit.split()
        s = check(
            f"{e.step}.check_bars",
            f"{e.element}: {what}",
            crit,
            lhs,
            rhs,
            unit,
            "rc_design.yaml (spec_M5 §2)",
            sense="<=" if sense == "<=" else ">=",
            lhs_symbol=left,
            rhs_symbol=right,
            section=section[f"{e.step}.As_min"],
            note=e.bars.label,
        )
        assert s.check is not None
        out.append(s.model_copy(update={"check": s.check.model_copy(update={"margin_pct": None})}))
    return out


def wall_base_coefficient(h2_de: float, rc: Mapping[str, Any], table: str = "table") -> float:
    """Shell coefficient vs Hw^2 / (D e): base moment ('table') or base shear ('shear_table')."""
    t = rc["wall_base_moment"][table]
    return float(np.interp(h2_de, [r["h2_de"] for r in t], [r["coef"] for r in t]))


# --------------------------------------------------------------------------- #
# Context
# --------------------------------------------------------------------------- #


class _Ctx:
    def __init__(self, cfgs: Mapping[str, Mapping[str, Any]]) -> None:
        def cfg(name: str) -> Mapping[str, Any]:
            return cfgs.get(name) or load_config(name)

        self.cfg = cfg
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
    bk = cx.rc["bending"]
    alpha = rec(
        f"{pid}.alpha",
        sec,
        "Neutral axis ratio",
        "alpha = k_a * (1 - sqrt(1 - 2 * mu))",
        {"k_a": bk["alpha_k"], "mu": min(mu_r, bk["mu_clamp"])},
        lambda k_a, mu: k_a * (1 - math.sqrt(1 - 2 * mu)),
        "-",
        "BAEL 91 A.4.3",
    )
    z = rec(
        f"{pid}.z",
        sec,
        "Lever arm",
        "z = d * (1 - k_z * alpha)",
        {"d": d, "k_z": bk["z_k"], "alpha": alpha},
        lambda d, k_z, alpha: d * (1 - k_z * alpha),
        "m",
        "BAEL 91 A.4.3",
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
    part: str,
) -> ElementDesign:
    as_req, as_min, ok = _rect_bending(rec, cx, pid, sec, mu, mser, h, c, sigma_lim)
    bars = choose_bars(as_req, 1, cx.rc)
    rec(
        f"{pid}.As_prov",
        sec,
        f"Steel area provided ({bars.label})",
        "As_prov = layers * n * pi * phi^2 / 4",
        {"layers": bars.layers, "n": int(bars.count), "phi": bars.bar_mm / 1000},
        lambda layers, n, phi: layers * n * PI * phi**2 / 4,
        "m2/m",
        note="per face and per direction" + ("" if bars.fits else " (does not fit)"),
    )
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
        part=part,
        step=f"{rec.prefix}.{pid}",
    )


# --------------------------------------------------------------------------- #
# Elements
# --------------------------------------------------------------------------- #


def _roof(
    rec: Recorder, cx: _Ctx, geom: Geometry
) -> tuple[list[ElementDesign], float, float, float]:
    """Returns (designs, ring tension ELS, ring tension ELU, vertical edge load ELU per
    metre) for the top ring beam."""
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
        ms = _thermal(rec, cx, "ROOF", "9.1", "Roof slab", ms, t, "dT_roof_k")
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
            "roof",
        )
        v_u = rec(
            "ROOF.V_u",
            "9.1",
            "Roof edge reaction on the top ring, ELU",
            "Vu = pu * a / 2",
            {"pu": pu, "a": a},
            lambda pu, a: pu * a / 2,
            "kN/m",
        )
        return [d], 0.0, 0.0, v_u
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
        part="roof",
        step="M5.ROOF",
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
    v_u = rec(
        "ROOF.V_u",
        "9.1",
        "Dome vertical edge reaction on the top ring, ELU",
        "Vu = -Nphi * sin(phi0)",
        {"Nphi": out["u"][0], "phi0": phi0},
        lambda Nphi, phi0: -Nphi * math.sin(phi0),
        "kN/m",
    )
    return [d], t_ser, t_u, v_u


def _tau(
    rec: Recorder,
    cx: _Ctx,
    pid: str,
    sec: str,
    name: str,
    vu: float,
    d: float,
    kind: str,
    note: str = "",
) -> bool:
    """tau_u = Vu / (b0 d), b0 = 1 m. kind 'slab': no shear steel (BAEL A.5.2,2);
    'beam': FP/FTP limit min(k fc28 / gamma_b, max) (BAEL A.5.1,21)."""
    gb = cx.mat["gamma_b"]["durable"]
    tau = rec(
        f"{pid}.tau",
        sec,
        f"{name}: shear stress, ELU",
        "tau_u = Vu / (b0 * d)",
        {"Vu": vu, "b0": 1.0, "d": d},
        lambda Vu, b0, d: Vu / (b0 * d),
        "kPa",
        "BAEL 91 A.5.1,1",
        note=note,
    )
    if kind == "slab":
        lim = rec(
            f"{pid}.tau_lim",
            sec,
            f"{name}: shear limit without shear steel",
            "tau_lim = k * fc28 / gamma_b",
            {"k": cx.rc["tau_u_slab_k_fc"], "fc28": cx.fc28 * KPA, "gamma_b": gb},
            lambda k, fc28, gamma_b: k * fc28 / gamma_b,
            "kPa",
            "BAEL 91 A.5.2,2",
        )
    else:
        tc = cx.rc["tau_u"]
        lim = rec(
            f"{pid}.tau_lim",
            sec,
            f"{name}: shear limit (FP/FTP)",
            "tau_lim = min(k * fc28 / gamma_b, tau_max)",
            {"k": tc["k_fc"], "fc28": cx.fc28 * KPA, "gamma_b": gb, "tau_max": tc["max_mpa"] * KPA},
            lambda k, fc28, gamma_b, tau_max: min(k * fc28 / gamma_b, tau_max),
            "kPa",
            "BAEL 91 A.5.1,21",
        )
    return rec.check(
        f"{pid}.check_tau",
        sec,
        f"{name}: shear stress",
        "tau_u <= tau_lim",
        tau,
        lim,
        "kPa",
        "tau_u",
        "tau_lim",
        reference="BAEL 91 A.5.1",
    )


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
    m_ser: float = 0.0,
    m_u: float = 0.0,
    v_u: float = 0.0,
) -> ElementDesign:
    """Ring beam in tension T (+ hoop bending M): steel-only section, symmetric bars,
    As = (T + 2 M / z_s) / sigma (both steel layers at +/- z_s / 2, concrete ignored)."""
    sec = "9.2"
    c = cx.rc["cover"]["water_m"]
    z_s = rec(
        f"{pid}.z_s",
        sec,
        f"{name}: lever arm between the steel layers",
        "z_s = h - 2 * c",
        {"h": h, "c": c},
        lambda h, c: h - 2 * c,
        "m",
    )
    au = rec(
        f"{pid}.Au",
        sec,
        f"{name}: steel for tension + bending, ELU",
        "Au = (Tu + 2 * Mu / z_s) / fsu",
        {"Tu": t_u, "Mu": m_u, "z_s": z_s, "fsu": cx.fsu},
        lambda Tu, Mu, z_s, fsu: (Tu + 2 * Mu / z_s) / fsu,
        "m2",
        "BAEL 91 A.4.3 (section entirely in tension, concrete ignored)",
        note=note,
    )
    a_ser = rec(
        f"{pid}.As_ser",
        sec,
        f"{name}: steel for tension + bending, ELS ({cx.cracking})",
        "As = (T + 2 * M / z_s) / sigma_s",
        {"T": t_ser, "M": m_ser, "z_s": z_s, "sigma_s": cx.sigma_s_w},
        lambda T, M, z_s, sigma_s: (T + 2 * M / z_s) / sigma_s,
        "m2",
        "BAEL 91 A.4.5,34",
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
    a_req = rec(
        f"{pid}.As_req",
        sec,
        f"{name}: steel required",
        "As_req = max(Au, As_ser, As_min)",
        {"Au": au, "As_ser": a_ser, "As_min": a_min},
        lambda Au, As_ser, As_min: max(Au, As_ser, As_min),
        "m2",
    )
    bars = choose_ring_bars(a_req, cx.rc)
    a_prov = rec(
        f"{pid}.As_prov",
        sec,
        f"{name}: steel provided ({bars.label})",
        "As_prov = n * pi * phi^2 / 4",
        {"n": int(bars.count), "phi": bars.bar_mm / 1000},
        lambda n, phi: n * PI * phi**2 / 4,
        "m2",
        note=f"bars: {bars.label}" + ("" if bars.fits else " (max bar count exceeded)"),
    )
    ok = rec.check(
        f"{pid}.check_As",
        sec,
        f"{name}: steel provided",
        "As_prov >= As_req",
        a_prov,
        a_req,
        "m2",
        "As_prov",
        "As_req",
        sense=">=",
    )
    s_s = rec(
        f"{pid}.sigma_s",
        sec,
        f"{name}: steel stress, ELS",
        "sigma_s = (T + 2 * M / z_s) / As_prov",
        {"T": t_ser, "M": m_ser, "z_s": z_s, "As_prov": a_prov},
        lambda T, M, z_s, As_prov: (T + 2 * M / z_s) / As_prov,
        "kPa",
    )
    ok &= rec.check(
        f"{pid}.check_sigma_s",
        sec,
        f"{name}: steel stress, ELS ({cx.cracking})",
        "sigma_s <= sigma_s_lim",
        s_s,
        cx.sigma_s_w,
        "kPa",
        "sigma_s",
        "sigma_s_lim",
        reference="BAEL 91 A.4.5,34",
    )
    if v_u > 0:
        ok &= _tau(
            rec,
            cx,
            pid,
            sec,
            name,
            v_u,
            h - c,
            "beam",
            note="load transmitted through the ring height, per metre",
        )
    force = f"Tu = {t_u:.1f} kN" + (f", Mu = {m_u:.1f} kNm" if m_u else "")
    return ElementDesign(
        element=name,
        force=force,
        As_req_m2=a_req,
        As_min_m2=a_min,
        bars=bars,
        checks_ok=ok and bars.fits,
        steel_kg=bars.As_prov_m2 * 2 * PI * r_axis * cx.rho_s,
        part=name.replace(" ", "_"),
        step=f"M5.{pid}",
    )


class PlateDesignForces(BaseModel):
    M_span_u: float  # far face (positive)
    M_sup_u: float  # load face (hogging, as a positive value)
    M_span_s: float
    M_sup_s: float
    Mt_edge_u: float  # |Mt(a)| of the elastic solution (bottom ring bending)
    Mt_edge_s: float
    V_u: float  # max |Qr| at the ring support


def plate_on_ring(
    rec: Recorder,
    cx: _Ctx,
    pid: str,
    sec: str,
    name: str,
    loads_u: tuple[float, float, float],
    loads_s: tuple[float, float, float],
    a: float,
    b: float,
    mode: str,
) -> PlateDesignForces:
    """Circular plate on a ring support (RingPlate), ELU and ELS; mode 'envelope' adds
    the inner panel r < b simply supported and fixed on the ring (spec_M5 §5 envelope).
    loads = (p_in, p_out, q_edge). Returns positive design moments per face."""
    pc = cx.rc["plate"]
    npts = pc["n_points"]
    out: dict[str, float] = {}
    for tag, (p_in, p_out, q), nu in (
        ("u", loads_u, pc["nu_elu"]),
        ("ser", loads_s, pc["nu_els"]),
    ):
        lbl = "ELU" if tag == "u" else "ELS"
        v = {"p_in": p_in, "p_out": p_out, "q": q, "a": a, "b": b, "nu": nu}
        args = "(p_in, p_out, q, a, b, nu)"
        ref = "Timoshenko & Woinowsky-Krieger ch. 3 (axisymmetric plate)"
        rec(
            f"{pid}.Mr0_{tag}",
            sec,
            f"{name}: Mr = Mt at the centre, {lbl} (ring support)",
            f"M(0) = ring_plate{args}",
            v,
            lambda **k: ring_plate(**k).mr(0.0),
            "kNm/m",
            ref,
        )
        rec(
            f"{pid}.Mrb_{tag}",
            sec,
            f"{name}: radial moment over the support r = b, {lbl}",
            f"Mr(b) = ring_plate{args}",
            v,
            lambda **k: ring_plate(**k).mr(k["b"]),
            "kNm/m",
            ref,
        )
        rec(
            f"{pid}.Mtb_{tag}",
            sec,
            f"{name}: tangential moment over the support, {lbl}",
            f"Mt(b) = ring_plate{args}",
            v,
            lambda **k: ring_plate(**k).mt(k["b"]),
            "kNm/m",
            ref,
        )
        mta = rec(
            f"{pid}.Mta_{tag}",
            sec,
            f"{name}: tangential moment at the edge r = a, {lbl}",
            f"Mt(a) = ring_plate{args}",
            v,
            lambda **k: ring_plate(**k).mt(k["a"]),
            "kNm/m",
            ref,
        )
        ext = ring_plate(**v).extremes(npts)
        pos = rec(
            f"{pid}.Mpos_{tag}",
            sec,
            f"{name}: max positive moment (far face), {lbl}",
            "M_pos = max(Mr, Mt) over r",
            v,
            lambda **k: max(0.0, ring_plate(**k).extremes(npts)["positive"][0]) + 0.0,
            "kNm/m",
            ref,
            note=f"at r = {ext['positive'][1]:.3f} m",
        )
        neg = rec(
            f"{pid}.Mneg_{tag}",
            sec,
            f"{name}: max negative moment (load face), {lbl}",
            "M_neg = -min(Mr, Mt) over r",
            v,
            lambda **k: max(0.0, -ring_plate(**k).extremes(npts)["negative"][0]) + 0.0,
            "kNm/m",
            ref,
            note=f"at r = {ext['negative'][1]:.3f} m",
        )
        span, sup = pos, neg
        if mode == "envelope":
            mss = rec(
                f"{pid}.Mss_{tag}",
                sec,
                f"{name}: inner panel simply supported on the ring, centre, {lbl}",
                "M = (k + nu) * p_in * b^2 / 16",
                {"k": pc["ss_center_k"], "nu": nu, "p_in": p_in, "b": b},
                lambda k, nu, p_in, b: (k + nu) * p_in * b**2 / 16,
                "kNm/m",
                "Timoshenko",
            )
            mfx = rec(
                f"{pid}.Mfix_{tag}",
                sec,
                f"{name}: inner panel fixed on the ring, support, {lbl}",
                "M = p_in * b^2 / k",
                {"p_in": p_in, "b": b, "k": pc["fixed_edge_div"]},
                lambda p_in, b, k: p_in * b**2 / k,
                "kNm/m",
                "Timoshenko",
            )
            span = rec(
                f"{pid}.M_span_{tag}",
                sec,
                f"{name}: far-face design moment, {lbl}",
                "M_span = max(M_pos, M_ss)",
                {"M_pos": pos, "M_ss": mss},
                lambda **k: max(k.values()),
                "kNm/m",
                note="envelope: elastic ring support / inner panel simply supported",
            )
            sup = rec(
                f"{pid}.M_sup_{tag}",
                sec,
                f"{name}: load-face design moment, {lbl}",
                "M_sup = max(M_neg, M_fix)",
                {"M_neg": neg, "M_fix": mfx},
                lambda **k: max(k.values()),
                "kNm/m",
                note="envelope: elastic ring support / inner panel fixed",
            )
        out[f"span_{tag}"], out[f"sup_{tag}"], out[f"mta_{tag}"] = span, sup, abs(mta)
    p_in, p_out, q = loads_u
    vu = rec(
        f"{pid}.V_u",
        sec,
        f"{name}: shear at the ring support, ELU",
        "Vu = max(p_in * b / 2, (p_out * (a^2 - b^2) / 2 + q * a) / b)",
        {"p_in": p_in, "p_out": p_out, "q": q, "a": a, "b": b},
        lambda p_in, p_out, q, a, b: max(p_in * b / 2, (p_out * (a**2 - b**2) / 2 + q * a) / b),
        "kN/m",
        note="equilibrium of the inner disc / outer annulus",
    )
    return PlateDesignForces(
        M_span_u=out["span_u"],
        M_sup_u=out["sup_u"],
        M_span_s=out["span_ser"],
        M_sup_s=out["sup_ser"],
        Mt_edge_u=out["mta_u"],
        Mt_edge_s=out["mta_ser"],
        V_u=vu,
    )


def _crack_hoop_as(
    rec: Recorder, cx: _Ctx, pid: str, sec: str, band: Any, e: float, as_req: float
) -> float | None:
    """Review C9: when durability.yaml crack_control is on, the hoop steel is raised until the
    EN 1992-1-1 7.3.4 crack width under the ELS hoop tension meets the EN 1992-3 limit (bars of
    choose_bars, steps of 5 %). None when the option is off or the band needs no through-crack
    check (class 2-3)."""
    from hydra_etudes.m12_reservoir.durability import crack_width, wk_limit

    ccfg = cx.cfg("durability")["crack_control"]
    if not ccfg["enabled"]:
        return None
    lim = wk_limit(band.h_m, e, ccfg)
    if lim is None:
        return None
    c_axis = cx.rc["cover"]["water_m"]
    fct = cx.ft28 if ccfg["fct_eff"] == "ft28" else float(ccfg["fct_eff"])
    es = cx.es / 1000
    hc = min(ccfg["hc_eff_k"] * c_axis, e / 2)

    def wk(a: float) -> float:
        bars = choose_bars(a, 2, cx.rc)
        rho = bars.As_prov_m2 / (bars.layers * hc)
        sig = band.T_kn_per_m / bars.As_prov_m2 / 1000
        phi = bars.bar_mm / 1000
        return crack_width(sig, phi, c_axis - phi / 2, rho, fct, es, ccfg)[2]

    a = as_req
    for _ in range(80):
        if wk(a) <= lim:
            break
        a *= 1.05
    return rec(
        f"{pid}.As_crack",
        sec,
        f"Hoop steel band {band.band} for the crack width limit",
        "As = min As >= As_req with wk(As) <= wk_lim",
        {"As_req": as_req, "wk_lim": lim, "T": band.T_kn_per_m},
        lambda **_: a,
        "m2/m",
        "EN 1992-1-1 7.3.4 / EN 1992-3 7.3.1 (durability.yaml crack_control)",
    )


def thermal_moment(
    k_cr: float, ev_kpa: float, alpha: float, dt: float, e: float, nu: float
) -> float:
    """Moment per metre of a plate restrained against the curvature of a linear gradient dT."""
    return k_cr * ev_kpa * alpha * dt * e**2 / (12 * (1 - nu))


def _thermal(rec: Recorder, cx: _Ctx, pid: str, sec: str, what: str, ms: float, e: float,
             key: str) -> float:  # fmt: skip
    """Review C10: ELS moment + temperature gradient moment (rc_design.yaml thermal)."""
    th = cx.rc.get("thermal") or {}
    if not th.get("enabled"):
        return ms
    m_t = rec(f"{pid}.M_T", sec, f"{what}: temperature gradient moment, ELS",
              "M_T = k_cr * Ev * alpha * dT * e^2 / (12 * (1 - nu))",
              {"k_cr": th["k_cracked"], "Ev": cx.m.Evj_mpa * KPA, "alpha": th["alpha_per_k"],
               "dT": th[key], "e": e, "nu": cx.rc["plate"]["nu_els"]},
              lambda k_cr, Ev, alpha, dT, e, nu: thermal_moment(k_cr, Ev, alpha, dT, e, nu),
              "kNm/m", "Fascicule 74 art. 4.2.3 (rc_design.yaml thermal, DEMO)")  # fmt: skip
    return rec(
        f"{pid}.Mser_T",
        sec,
        f"{what}: ELS moment with temperature",
        "Ms = M + M_T",
        {"M": ms, "M_T": m_t},
        lambda M, M_T: M + M_T,
        "kNm/m",
    )


def _wall(
    rec: Recorder, cx: _Ctx, geom: Geometry, loads: LoadsResult
) -> tuple[list[ElementDesign], list[dict[str, Any]], float]:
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
        need = {"As_u": as_u, "As_ser": as_ser, "As_min": as_min}
        if band.T_E_kn_per_m > 0:  # review C6: seismic situation, accidental ELU (G + E)
            need["As_E"] = rec(
                f"{pid}.As_E",
                sec,
                f"Hoop steel band {band.band}, seismic situation",
                "As_E = (T + N_E) / fsu_acc",
                {"T": t, "N_E": band.T_E_kn_per_m, "fsu_acc": cx.fsu_acc},
                lambda T, N_E, fsu_acc: (T + N_E) / fsu_acc,
                "m2/m",
                "BAEL 91 A.4.3 (accidental) / EC8-4 A.2",
            )
        as_req = rec(
            f"{pid}.As_req",
            sec,
            f"Hoop steel required band {band.band}",
            f"As_req = max({', '.join(need)})",
            dict(need),
            lambda **v: max(v.values()),
            "m2/m",
        )
        crack = _crack_hoop_as(rec, cx, pid, sec, band, e, as_req)
        if crack is not None:
            as_req = crack
        bars = choose_bars(as_req, 2, cx.rc)
        as_prov = rec(
            f"{pid}.As_prov",
            sec,
            f"Hoop steel provided band {band.band} ({bars.label})",
            "As_prov = layers * n * pi * phi^2 / 4",
            {"layers": bars.layers, "n": int(bars.count), "phi": bars.bar_mm / 1000},
            lambda layers, n, phi: layers * n * PI * phi**2 / 4,
            "m2/m",
            note=f"bars from rc_design.yaml bars_mm, spacing {cx.rc['spacing']['min_m']}-"
            f"{cx.rc['spacing']['max_m']} m" + ("" if bars.fits else " (does not fit)"),
        )
        ok_as = rec.check(
            f"{pid}.check_As",
            sec,
            f"Hoop steel provided band {band.band}",
            "As_prov >= As_req",
            as_prov,
            as_req,
            "m2/m",
            "As_prov",
            "As_req",
            sense=">=",
        )
        s_s = rec(
            f"{pid}.sigma_s",
            sec,
            f"Hoop steel stress band {band.band}, ELS",
            "sigma_s = T / As_prov",
            {"T": t, "As_prov": as_prov},
            lambda T, As_prov: T / As_prov,
            "kPa",
        )
        ok_as &= rec.check(
            f"{pid}.check_sigma_s",
            sec,
            f"Hoop steel stress band {band.band}, ELS ({cx.cracking})",
            "sigma_s <= sigma_s_lim",
            s_s,
            cx.sigma_s_w,
            "kPa",
            "sigma_s",
            "sigma_s_lim",
            reference="BAEL 91 A.4.5,34",
        )
        sb = rec(
            f"{pid}.sigma_b",
            sec,
            f"Concrete tension band {band.band} (watertightness)",
            "sigma_b = T / (e * 1 + n * As)",
            {"T": t, "e": e, "n": cx.n, "As": as_prov},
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
        ok &= ok_as
        kg = bars.As_prov_m2 * (band.z_top_m - band.z_bottom_m) * PI * d_mean * cx.rho_s
        rows.append(
            {
                "band": band.band,
                "T_kn_per_m": t,
                "As_req_m2": as_req,
                "bars": bars.label,
                "As_prov_m2": bars.As_prov_m2,
                "sigma_b_kpa": sb,
                "ok": bool(ok and bars.fits),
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
                part="wall",
                step=f"M5.{pid}",
            )
        )
    # 9.3.2 vertical bending at the base
    hw = geom.Hw_m
    method = cx.rc["wall_base_moment"]["method"]
    ratio = rec(
        "WALL.base.h2de",
        "9.3.2",
        "Shell parameter",
        "x = Hw^2 / (D * e)",
        {"Hw": hw, "D": geom.D_m, "e": e},
        lambda Hw, D, e: Hw**2 / (D * e),
        "-",
    )
    if method == "table":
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
    ms = _thermal(rec, cx, "WALL.base", "9.3.2", "Wall base", ms, e, "dT_wall_k")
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
        "wall",
    )
    # base radial shear (fixed base): bottom ring tension and wall shear check
    coef_v = rec(
        "WALL.base.coefV",
        "9.3.2",
        "Base shear coefficient",
        "k_V = shear_table(x)",
        {"x": ratio},
        lambda x: wall_base_coefficient(x, cx.rc, "shear_table"),
        "-",
        "rc_design.yaml wall_base_moment.shear_table (DEMO)",
    )
    v0 = rec(
        "WALL.base.V0",
        "9.3.2",
        "Wall base radial shear, ELS",
        "V0 = k_V * gamma_w * Hw^2",
        {"k_V": coef_v, "gamma_w": cx.gw, "Hw": hw},
        lambda k_V, gamma_w, Hw: k_V * gamma_w * Hw**2,
        "kN/m",
        note="cylindrical shell, fixed base, triangular load (TO CONFIRM)",
    )
    v0u = rec(
        "WALL.base.Vu",
        "9.3.2",
        "Wall base radial shear, ELU",
        "Vu = k_Wa * V0",
        {"k_Wa": cx.kWa, "V0": v0},
        lambda k_Wa, V0: k_Wa * V0,
        "kN/m",
    )
    ok_t = _tau(rec, cx, "WALL.base", "9.3.2", "wall base", v0u, e - cx.rc["cover"]["water_m"],
                "slab")  # fmt: skip
    designs.append(d.model_copy(update={"checks_ok": d.checks_ok and ok_t}))
    return designs, rows, v0


def _bottom(
    rec: Recorder, cx: _Ctx, geom: Geometry
) -> tuple[list[ElementDesign], PlateDesignForces, float]:
    """Bottom slab = circular plate radius a = R_int on the shaft (ring support at the
    shaft mean radius b), uniform water + self weight, free edge carrying the wall,
    ring beams and roof (line load q at r = a). Returns (designs, forces, q_u)."""
    sec = "9.4"
    t = geom.element("bottom_slab").dims["t"]
    a = geom.R_int_m
    if geom.support_type == "columns":  # spec_M12 §1.1: slab on the ring beam under the tank
        b = rec("SLAB.b", sec, "Rayon d'appui du radier de cuve (ceinture sous cuve, sur poteaux)",
                "b = min(r_t, R_int)", {"r_t": geom.r_top_m, "R_int": a},  # type: ignore[attr-defined]
                lambda r_t, R_int: min(r_t, R_int), "m",
                note="supported on its edge by the ring beam under the tank; radial beams "
                "ignored for the slab (conservative)")  # fmt: skip
    else:
        b = rec(
            "SLAB.b",
            sec,
            "Ring support radius (shaft mean radius)",
            "b = (Ds_ext + Ds_int) / 4",
            {"Ds_ext": geom.shaft_d_ext_m, "Ds_int": geom.shaft_d_int_m},
            lambda Ds_ext, Ds_int: (Ds_ext + Ds_int) / 4,
            "m",
        )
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
    vols = {
        n: geom.element(n).volume_m3 for n in ("wall", "top_ring_beam", "bottom_ring_beam", "roof")
    }
    g_edge = rec(
        "SLAB.G_edge",
        sec,
        "Weight carried by the slab edge (wall + ring beams + roof)",
        "G = gamma_c * (V_wall + V_rt + V_rb + V_roof)",
        {
            "gamma_c": cx.gc,
            "V_wall": vols["wall"],
            "V_rt": vols["top_ring_beam"],
            "V_rb": vols["bottom_ring_beam"],
            "V_roof": vols["roof"],
        },
        lambda gamma_c, V_wall, V_rt, V_rb, V_roof: gamma_c * (V_wall + V_rt + V_rb + V_roof),
        "kN",
    )
    r_roof = geom.R_int_m + max(geom.e_wall_m, geom.element("top_ring_beam").dims["b"])
    q_edge = rec(
        "SLAB.Q_edge",
        sec,
        "Roof live load carried by the slab edge",
        "Q = q_roof * pi * r_roof^2",
        {"q_roof": cx.loads_cfg["roof_live_kn_m2"], "r_roof": r_roof},
        lambda q_roof, r_roof: q_roof * PI * r_roof**2,
        "kN",
    )
    q_s = rec(
        "SLAB.q_ser",
        sec,
        "Edge line load, ELS",
        "q = (G + Q) / (2 * pi * a)",
        {"G": g_edge, "Q": q_edge, "a": a},
        lambda G, Q, a: (G + Q) / (2 * PI * a),
        "kN/m",
        note="v1: applied at the slab edge r = R_int",
    )
    q_u = rec(
        "SLAB.q_u",
        sec,
        "Edge line load, ELU",
        "qu = (k_G * G + k_Q * Q) / (2 * pi * a)",
        {"k_G": cx.kG, "G": g_edge, "k_Q": cx.kQ, "Q": q_edge, "a": a},
        lambda k_G, G, k_Q, Q, a: (k_G * G + k_Q * Q) / (2 * PI * a),
        "kN/m",
    )
    mode = cx.rc["plate"]["bottom_slab_edge"]
    f = plate_on_ring(
        rec, cx, "SLAB", sec, "bottom slab", (p_u, p_u, q_u), (p_ser, p_ser, q_s), a, b, mode
    )
    area = PI * a**2
    c = cx.rc["cover"]["water_m"]
    out = [
        _rect_element(
            rec,
            cx,
            "bottom slab (bottom face)",
            "SLAB.span",
            sec,
            f.M_span_u,
            f.M_span_s,
            t,
            c,
            cx.sigma_s_w,
            area,
            2,
            f"Mu = {f.M_span_u:.1f} kNm/m",
            "bottom_slab",
        ),
        _rect_element(
            rec,
            cx,
            "bottom slab (top face)",
            "SLAB.sup",
            sec,
            f.M_sup_u,
            f.M_sup_s,
            t,
            c,
            cx.sigma_s_w,
            area,
            2,
            f"Mu = {f.M_sup_u:.1f} kNm/m",
            "bottom_slab",
        ),
    ]
    ok = _tau(rec, cx, "SLAB", sec, "bottom slab at the shaft", f.V_u, t - c, "slab")
    # the shear check is that of the whole slab: both faces are not OK if it fails
    out = [e.model_copy(update={"checks_ok": e.checks_ok and ok}) for e in out]
    return out, f, q_u


# --------------------------------------------------------------------------- #
# Shaft: annular section, ELU numerical integration (§7)
# --------------------------------------------------------------------------- #


class _Annulus:
    """Annular section (shaft, 2 steel layers) or solid circle (column: r_i = 0, layers = 1:
    one ring of bars at r_e - c)."""

    def __init__(
        self, r_e: float, r_i: float, c: float, sc: Mapping[str, Any], layers: int = 2
    ) -> None:
        nt, nr = sc["n_theta"], sc["n_r"]
        th = (np.arange(nt) + 0.5) * 2 * PI / nt
        rr = np.linspace(r_i, r_e, nr + 1)
        r_mid = (rr[:-1] + rr[1:]) / 2
        self.yc = (r_mid[:, None] * np.cos(th)[None, :]).ravel()
        self.ac = ((rr[1:] ** 2 - rr[:-1] ** 2)[:, None] / 2 * (2 * PI / nt) * np.ones(nt)).ravel()
        r_out, r_in = r_e - c, r_i + c
        rings = [r_out, r_in] if layers == 2 else [r_out]
        self.ys = np.concatenate([r * np.cos(th) for r in rings])
        self.r_e = r_e
        self.d_s = r_e + r_out  # depth of the most tensile steel from the compressed fibre
        self.h = 2 * r_e
        self.ns = len(rings) * nt
        self.eps_cu, self.eps_c2, self.eps_su = sc["eps_cu"], sc["eps_c2"], sc["eps_su"]
        self.k_c, self.n_par = sc["pivot_c_ratio"], sc["parabola_exponent"]

    def forces(
        self, x: Any, As: float, fbu: float, fsu: float, es: float
    ) -> tuple[np.ndarray, np.ndarray]:
        """(N, M) for neutral axis depth(s) x (array), compression > 0, about the centre.
        Pivots BAEL: A (steel eps_su), B (concrete eps_cu), C (eps_c2 at k_c h, k_c = 3/7)."""
        x = np.atleast_1d(np.asarray(x, dtype=float))
        x_ab = self.eps_cu / (self.eps_cu + self.eps_su) * self.d_s
        k = np.where(
            x <= x_ab,
            self.eps_su / np.maximum(self.d_s - x, 1e-12),
            np.where(
                x <= self.h, self.eps_cu / x, self.eps_c2 / np.maximum(x - self.k_c * self.h, 1e-12)
            ),
        )
        eps_c = k[:, None] * (x[:, None] - (self.r_e - self.yc[None, :]))
        e = np.minimum(np.clip(eps_c, 0, None) / self.eps_c2, 1.0)
        sc = fbu * (1 - (1 - e) ** self.n_par) * (eps_c > 0)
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

    def strengths(r: Any) -> tuple[float, float]:
        return (cx.fbu_acc, cx.fsu_acc) if r.type == "ACC" else (cx.fbu, cx.fsu)

    def utilisation(r: Any) -> float:
        m_r = ann.m_rd(r.N_kn, max(as_req, as_min), *strengths(r), cx.es)
        return r.M_knm / m_r if m_r > 0 else math.inf

    # governing = highest M_Ed / M_Rd (max M alone mis-picks ties: lower N governs)
    gov = max(design, key=utilisation)
    fb, fs = strengths(gov)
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
    # shear: tau = k V / A (thin annulus, k = 2)
    tau_c = cx.rc["tau_u"]
    worst_tau = []
    for r in design:
        gb = cx.mat["gamma_b"]["accidental" if r.type == "ACC" else "durable"]
        lim = min(tau_c["k_fc"] * cx.fc28 / gb, tau_c["max_mpa"]) * KPA
        worst_tau.append((sc["tau_k"] * r.V_kn / area / lim, r, lim))
    ratio, r_t, lim = max(worst_tau, key=lambda x: x[0])
    tau = rec(
        "SHAFT.tau",
        sec,
        f"Shear stress ({r_t.combination} {r_t.case})",
        "tau = k * V / A",
        {"k": sc["tau_k"], "V": r_t.V_kn, "A": area},
        lambda k, V, A: k * V / A,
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
        part="shaft",
        step="M5.SHAFT",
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
    roof, t_ser, t_u, v_roof = _roof(rec, cx, geom)
    elements = list(roof)
    wall, bands, v0 = _wall(rec, cx, geom, loads)
    slab, plate, q_u = _bottom(rec, cx, geom)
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
            v_u=v_roof,
        )
    )
    rb = geom.element("bottom_ring_beam").dims
    r_w = geom.R_int_m
    t_b_ser = rec(
        "RING.bottom.T",
        "9.2",
        "Bottom ring tension from the wall base shear (ELS)",
        "T = V0 * R",
        {"V0": v0, "R": r_w},
        lambda V0, R: V0 * R,
        "kN",
        note="flat bottom slab: no membrane thrust from the bottom element",
    )
    t_b_u = rec(
        "RING.bottom.Tu",
        "9.2",
        "Bottom ring tension (ELU)",
        "Tu = k_Wa * T",
        {"k_Wa": cx.kWa, "T": t_b_ser},
        lambda k_Wa, T: k_Wa * T,
        "kN",
    )
    m_b = {}
    for tag, mt in (("ser", plate.Mt_edge_s), ("u", plate.Mt_edge_u)):
        m_b[tag] = rec(
            f"RING.bottom.M_{tag}",
            "9.2",
            f"Bottom ring hoop bending from the slab on the shaft ({tag})",
            "M = |Mt(a)| * b_rb",
            {"Mt_a": mt, "b_rb": rb["b"]},
            lambda Mt_a, b_rb: Mt_a * b_rb,
            "kNm",
            note="slab edge tangential moment over the ring width (support bending)",
        )
    elements.append(
        _ring(
            rec,
            cx,
            "bottom ring beam",
            "RING.bottom",
            t_b_ser,
            t_b_u,
            rb["b"],
            rb["h"],
            geom.R_int_m + rb["b"] / 2,
            m_ser=m_b["ser"],
            m_u=m_b["u"],
            v_u=q_u,
        )
    )
    elements += wall
    elements += slab
    if geom.support_type == "columns":  # spec_M12 §1.1: columns and beams of the staging
        from hydra_etudes.m12_reservoir import columns_design

        staging, as_shaft = columns_design.design(rec, cx, geom, structure)  # type: ignore[arg-type]
        elements += staging
    else:
        shaft, as_shaft = _shaft(rec, cx, geom, structure)
        elements.append(shaft)
    kgs = {f"W{i + 1}": e.steel_kg for i, e in enumerate(elements)}
    total = rec(
        "STEEL.total",
        "9.5.5",
        "Total steel weight (tank + shaft)",
        "W = " + " + ".join(kgs),
        kgs,
        lambda **w: sum(w.values()),
        "kg",
        note="; ".join(f"{k} = {e.element}" for k, e in zip(kgs, elements, strict=True)),
    )
    return RCResult(
        elements=elements,
        steel_total_kg=total,
        wall_bands=bands,
        shaft_As_total_m2=as_shaft,
        all_ok=all(e.checks_ok for e in elements),
    ), rec.steps
