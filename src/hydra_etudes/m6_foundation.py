"""M6 — Circular raft foundation and global stability (spec_M6).

`run(geom, loads, q_adm_kpa) -> (FoundationResult, list[CalcStep])`. Note sections:
10.1 iterations on the raft diameter, 10.2 soil pressures, 10.3 overturning,
10.4 sliding, 9.6 raft reinforcement and punching.

Forces come from the M3 combination table at the shaft base (N, V, M); the raft and
the backfill over it are added here (factor G of each combination), and
M_raft = M_shaft_base + V * t_raft, so the raft diameter can change freely.
Accidental combinations may accept partial uplift (foundation.yaml): the soil
check then uses the EC7 effective area of a circle, A' = 2 (R^2 acos(e/R) - e sqrt(R^2 - e^2)).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import Geometry
from hydra_etudes.m3_loads import CombinationRow, LoadsResult
from hydra_etudes.m5_rc_design import _Ctx, _rect_element, circular_plate_moments
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi


class SoilRow(BaseModel):
    combination: str
    type: str
    case: str
    N_kn: float
    V_kn: float
    M_knm: float
    e_m: float
    sigma_max_kpa: float
    sigma_min_kpa: float
    sigma_34_kpa: float
    sigma_ref_kpa: float  # value compared with q (sigma_34, sigma_max or N / A')
    q_allowed_kpa: float
    fs_overturning: float | None
    fs_sliding: float | None
    ok_pressure: bool
    ok_eccentricity: bool
    ok_overturning: bool
    ok_sliding: bool

    @property
    def ok(self) -> bool:
        return self.ok_pressure and self.ok_eccentricity and self.ok_overturning and self.ok_sliding


class FoundationResult(BaseModel):
    raft_d_m: float
    raft_thickness_m: float
    iterations: list[dict[str, Any]]  # Dr, failing combinations
    converged: bool
    rows: list[SoilRow]
    W_raft_kn: float
    W_soil_kn: float
    steel: list[Any]  # ElementDesign of the raft (top / bottom)
    punching_ok: bool
    steel_kg: float
    all_ok: bool


def effective_area_circle(r: float, e: float) -> float:
    """EC7 Annex D effective area of a circle of radius r with load eccentricity e."""
    if e >= r:
        return 0.0
    return 2 * (r**2 * math.acos(e / r) - e * math.sqrt(r**2 - e**2))


def _evaluate(
    dr: float,
    rows: list[CombinationRow],
    factors: Mapping[str, float],
    geom: Geometry,
    t_r: float,
    gc: float,
    gs: float,
    q_adm: float,
    fc: Mapping[str, Any],
) -> tuple[list[SoilRow], float, float]:
    a = PI * dr**2 / 4
    w_mod = PI * dr**3 / 32
    w_raft = gc * a * t_r
    h_soil = geom.raft_depth_m - t_r
    w_soil = gs * max(a - PI * geom.shaft_d_ext_m**2 / 4, 0.0) * h_soil
    out = []
    for c in rows:
        fg = factors[c.name]
        n = c.N_shaft_base_kn + fg * (w_raft + w_soil)
        v = c.V_shaft_base_kn
        m = c.M_shaft_base_knm + v * t_r
        e = m / n if n > 0 else math.inf
        smax, smin = n / a + m / w_mod, n / a - m / w_mod
        s34 = (3 * smax + smin) / 4
        q = fc["q_factor"][c.type] * q_adm
        if smin < 0 and fc["uplift_allowed"][c.type]:
            a_eff = effective_area_circle(dr / 2, e)
            s_ref = n / a_eff if a_eff > 0 else math.inf
        elif fc["pressure_check"] == "sigma_34":
            s_ref = s34
        else:
            s_ref, q = smax, 1.33 * q
        ok_p = s_ref <= q and (smin >= 0 or fc["uplift_allowed"][c.type])
        ok_e = e <= fc["core_ratio"][c.type] * dr
        stab = c.type in fc["stability_types"]
        fs_o = n * dr / 2 / m if (stab and m > 1e-9) else None
        fs_s = fc["friction_mu"] * n / v if (stab and v > 1e-9) else None
        out.append(
            SoilRow(
                combination=c.name,
                type=c.type,
                case=c.case,
                N_kn=n,
                V_kn=v,
                M_knm=m,
                e_m=e,
                sigma_max_kpa=smax,
                sigma_min_kpa=smin,
                sigma_34_kpa=s34,
                sigma_ref_kpa=s_ref,
                q_allowed_kpa=q,
                fs_overturning=fs_o,
                fs_sliding=fs_s,
                ok_pressure=ok_p,
                ok_eccentricity=ok_e,
                ok_overturning=fs_o is None or fs_o >= fc["fs_overturning"],
                ok_sliding=fs_s is None or fs_s >= fc["fs_sliding"],
            )
        )
    return out, w_raft, w_soil


def run(
    geom: Geometry,
    loads: LoadsResult,
    q_adm_kpa: float,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[FoundationResult, list[CalcStep]]:
    cfgs = cfgs or {}

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    fc, mat = cfg("foundation"), cfg("materials")
    factors = {c["name"]: c["G"] for c in cfg("combinations")["combinations"]}
    gc, gs = mat["concrete"]["unit_weight_kn_m3"], fc["soil_unit_weight_kn_m3"]
    t_r = geom.raft_thickness_m
    rec = Recorder("M6", "spec_M6")

    # 10.1 Iterations on the raft diameter ----------------------------------------
    dr = round(geom.raft_d_m, 6)
    iterations: list[dict[str, Any]] = []
    converged = False
    for k in range(fc["max_dr_iterations"] + 1):
        rows, w_raft, w_soil = _evaluate(
            dr, loads.combinations, factors, geom, t_r, gc, gs, q_adm_kpa, fc
        )
        failing = [f"{r.combination} {r.case}" for r in rows if not r.ok]
        iterations.append({"iteration": k, "Dr_m": dr, "failing": failing})
        if not failing:
            converged = True
            break
        if k < fc["max_dr_iterations"]:
            dr = round(dr + fc["dr_step_m"], 6)
    summary = "; ".join(
        f"Dr = {it['Dr_m']:.2f} m: "
        f"{'OK' if not it['failing'] else 'fails ' + ', '.join(it['failing'][:3])}"
        for it in iterations
    )
    rec(
        "ITER.Dr",
        "10.1",
        "Raft diameter adopted after iterations",
        "Dr = Dr_0 + k * step",
        {"Dr_0": geom.raft_d_m, "k": len(iterations) - 1, "step": fc["dr_step_m"]},
        lambda Dr_0, k, step: dr,
        "m",
        note=(summary if len(summary) < 600 else summary[:300] + " … " + summary[-280:]),
    )
    rec(
        "RAFT.W",
        "10.1",
        "Raft weight",
        "W_r = gamma_c * pi * Dr^2 / 4 * t_r",
        {"gamma_c": gc, "Dr": dr, "t_r": t_r},
        lambda gamma_c, Dr, t_r: gamma_c * PI * Dr**2 / 4 * t_r,
        "kN",
    )
    rec(
        "RAFT.W_soil",
        "10.1",
        "Backfill over the raft",
        "W_s = gamma_s * pi * (Dr^2 - Ds^2) / 4 * (d_f - t_r)",
        {"gamma_s": gs, "Dr": dr, "Ds": geom.shaft_d_ext_m, "d_f": geom.raft_depth_m, "t_r": t_r},
        lambda gamma_s, Dr, Ds, d_f, t_r: gamma_s * PI * (Dr**2 - Ds**2) / 4 * (d_f - t_r),
        "kN",
    )

    # 10.2-10.4 Governing values --------------------------------------------------
    a, w_mod = PI * dr**2 / 4, PI * dr**3 / 32
    gp = max(rows, key=lambda r: r.sigma_ref_kpa / r.q_allowed_kpa)
    rec(
        "SOIL.sigma_max",
        "10.2",
        f"Max soil pressure ({gp.combination} {gp.case})",
        "s_max = N / A + M / W",
        {"N": gp.N_kn, "A": a, "M": gp.M_knm, "W": w_mod},
        lambda N, A, M, W: N / A + M / W,
        "kPa",
    )
    rec(
        "SOIL.sigma_min",
        "10.2",
        f"Min soil pressure ({gp.combination} {gp.case})",
        "s_min = N / A - M / W",
        {"N": gp.N_kn, "A": a, "M": gp.M_knm, "W": w_mod},
        lambda N, A, M, W: N / A - M / W,
        "kPa",
    )
    rec.check(
        "SOIL.check_pressure",
        "10.2",
        f"Soil pressure ({gp.combination} {gp.case})",
        "s_ref <= q",
        gp.sigma_ref_kpa,
        gp.q_allowed_kpa,
        "kPa",
        "s_ref",
        "q",
        note=(
            "EC7 effective area (partial uplift accepted)"
            if gp.sigma_min_kpa < 0
            else f"s_ref = sigma 3/4 = (3 s_max + s_min) / 4; q = {fc['q_factor'][gp.type]} x q_adm"
        ),
    )
    ge = max(rows, key=lambda r: r.e_m / (fc["core_ratio"][r.type] * dr))
    rec.check(
        "SOIL.check_e",
        "10.2",
        f"Eccentricity ({ge.combination} {ge.case})",
        "e <= k * Dr",
        ge.e_m,
        fc["core_ratio"][ge.type] * dr,
        "m",
        "e",
        "k * Dr",
        note="k = 1/8 (no uplift) for ELS/ELU" if ge.type != "ACC" else "accidental limit",
    )
    ov = [r for r in rows if r.fs_overturning is not None]
    if ov:
        g = min(ov, key=lambda r: r.fs_overturning)
        rec.check(
            "STAB.overturning",
            "10.3",
            f"Overturning, FS = N * Dr / 2 / M ({g.combination} {g.case})",
            "FS >= FS_min",
            g.fs_overturning,
            fc["fs_overturning"],
            "-",
            "FS",
            "FS_min",
            sense=">=",
        )
    sl = [r for r in rows if r.fs_sliding is not None]
    if sl:
        g = min(sl, key=lambda r: r.fs_sliding)
        rec.check(
            "STAB.sliding",
            "10.4",
            f"Sliding, FS = mu * N / V ({g.combination} {g.case})",
            "FS >= FS_min",
            g.fs_sliding,
            fc["fs_sliding"],
            "-",
            "FS",
            "FS_min",
            sense=">=",
        )

    # 9.6 Raft reinforcement ---------------------------------------------------------
    cx = _Ctx(cfgs)
    elu = [r for r in rows if r.type == "ELU"]
    els = [r for r in rows if r.type == "ELS"]
    h_soil = geom.raft_depth_m - t_r
    g_self = gc * t_r + gs * h_soil  # downward, on the soil
    pu = max(r.sigma_34_kpa for r in elu) - cx.kG * g_self
    ps = max(r.sigma_34_kpa for r in els) - g_self
    p_u = rec(
        "RAFT.p_u",
        "9.6",
        "Net upward pressure on the raft, ELU",
        "pu = s34_max - kG * (gamma_c * t_r + gamma_s * h_s)",
        {
            "s34_max": pu + cx.kG * g_self,
            "kG": cx.kG,
            "gamma_c": gc,
            "t_r": t_r,
            "gamma_s": gs,
            "h_s": h_soil,
        },
        lambda **kw: max(pu, 0.0),
        "kPa",
    )
    p_s = max(ps, 0.0)
    rs = geom.shaft_d_ext_m / 2
    cant = (dr - geom.shaft_d_ext_m) / 2
    mu_out = rec(
        "RAFT.Mu_out",
        "9.6",
        "Overhang outside the shaft (bottom face), ELU",
        "Mu = pu * c^2 / 2",
        {"pu": p_u, "c": cant},
        lambda pu, c: pu * c**2 / 2,
        "kNm/m",
        note="cantilever strip from the shaft face",
    )
    pc = cx.rc["plate"]
    mu_in = rec(
        "RAFT.Mu_in",
        "9.6",
        "Plate inside the shaft (top face), ELU",
        "Mu = (k + nu) * pu * a^2 / 16",
        {"k": pc["ss_center_k"], "nu": pc["nu_elu"], "pu": p_u, "a": rs},
        lambda k, nu, pu, a: (k + nu) * pu * a**2 / 16,
        "kNm/m",
        "Timoshenko",
    )
    ms_out = p_s * cant**2 / 2
    ms_in = circular_plate_moments(p_s, rs, pc["nu_els"], pc)["ss_center"]
    c_f = cx.rc["cover"]["foundation_m"]
    area = PI * dr**2 / 4
    steel = [
        _rect_element(
            rec,
            cx,
            "raft (bottom face)",
            "RAFT.bot",
            "9.6",
            mu_out,
            ms_out,
            t_r,
            c_f,
            cx.sigma_s_fp,
            area,
            2,
            f"Mu = {mu_out:.1f} kNm/m",
        ),
        _rect_element(
            rec,
            cx,
            "raft (top face)",
            "RAFT.top",
            "9.6",
            mu_in,
            ms_in,
            t_r,
            c_f,
            cx.sigma_s_fp,
            PI * rs**2,
            2,
            f"Mu = {mu_in:.1f} kNm/m",
        ),
    ]
    # punching under the shaft wall (BAEL A.5.2,42)
    nu_max = max(r.N_kn for r in elu)
    s_mean = max(r.N_kn / a for r in elu)
    q_u = rec(
        "PUNCH.Qu",
        "9.6",
        "Punching load under the shaft",
        "Qu = Nu - s_mean * pi * (Ds + h)^2 / 4",
        {"Nu": nu_max, "s_mean": s_mean, "Ds": geom.shaft_d_ext_m, "h": t_r},
        lambda Nu, s_mean, Ds, h: max(Nu - s_mean * PI * (Ds + h) ** 2 / 4, 0.0),
        "kN",
    )
    gb = mat["gamma_b"]["durable"]
    fc28 = bael91.materials(mat=mat)[0].fc28_mpa * 1000
    q_lim = rec(
        "PUNCH.Q_lim",
        "9.6",
        "Punching resistance",
        "Q_lim = k * uc * h * fc28 / gamma_b",
        {
            "k": fc["punching_k"],
            "uc": PI * (geom.shaft_d_ext_m + t_r),
            "h": t_r,
            "fc28": fc28,
            "gamma_b": gb,
        },
        lambda k, uc, h, fc28, gamma_b: k * uc * h * fc28 / gamma_b,
        "kN",
        "BAEL 91 A.5.2,42",
    )
    punch_ok = rec.check(
        "PUNCH.check",
        "9.6",
        "Punching under the shaft",
        "Qu <= Q_lim",
        q_u,
        q_lim,
        "kN",
        "Qu",
        "Q_lim",
        reference="BAEL 91 A.5.2,42",
    )
    kg = sum(s.steel_kg for s in steel)
    all_ok = converged and punch_ok and all(s.checks_ok for s in steel)
    return FoundationResult(
        raft_d_m=dr,
        raft_thickness_m=t_r,
        iterations=iterations,
        converged=converged,
        rows=rows,
        W_raft_kn=w_raft,
        W_soil_kn=w_soil,
        steel=steel,
        punching_ok=punch_ok,
        steel_kg=kg,
        all_ok=all_ok,
    ), rec.steps
