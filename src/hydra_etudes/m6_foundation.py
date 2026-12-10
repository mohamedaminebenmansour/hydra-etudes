"""M6 — Circular raft foundation and global stability (spec_M6).

`run(geom, loads, q_adm_kpa) -> (FoundationResult, list[CalcStep])`. Note sections:
10.1 iterations on the raft diameter, 10.2 soil pressures, 10.3 overturning,
10.4 sliding, 9.6 raft reinforcement and punching.

Forces come from the M3 combination table at the shaft base (N, V, M); the raft and
the backfill over it are added here (factor G of each combination), and
M_raft = M_shaft_base + V * t_raft, so the raft diameter can change freely.
spec_M6 v1: sigma 3/4 <= q_adm, e <= Dr/8 and sigma_min >= 0 for every combination
(uplift -> enlarge the raft). foundation.yaml may accept partial uplift for a
combination type: the soil check then uses the EC7 effective area of a circle,
A' = 2 (R^2 acos(e/R) - e sqrt(R^2 - e^2)).
Every Dr iteration and every combination of the final table is a CalcStep.
Raft steel: circular plate on the shaft (ring support, m5_rc_design.plate_on_ring),
loaded upward by the net soil pressure; radial and tangential moments.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import Geometry
from hydra_etudes.m3_loads import CombinationRow, LoadsResult
from hydra_etudes.m5_rc_design import _Ctx, _rect_element, _tau, plate_on_ring
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
KPA = 1000.0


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
    m_stab_knm: float | None  # N Dr / 2 about the raft edge, when overturning is checked
    fs_overturning: float | None
    fs_sliding: float | None
    ok_pressure: bool
    ok_eccentricity: bool
    ok_overturning: bool
    ok_sliding: bool

    @property
    def ok(self) -> bool:
        return self.ok_pressure and self.ok_eccentricity and self.ok_overturning and self.ok_sliding

    def failed(self) -> list[str]:
        names = ("pressure", "eccentricity", "overturning", "sliding")
        flags = (self.ok_pressure, self.ok_eccentricity, self.ok_overturning, self.ok_sliding)
        return [n for n, f in zip(names, flags, strict=True) if not f]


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


def _weights(dr: float, geom: Geometry, t_r: float, gc: float, gs: float) -> tuple[float, float]:
    a = PI * dr**2 / 4
    w_raft = gc * a * t_r
    w_soil = gs * max(a - PI * geom.shaft_d_ext_m**2 / 4, 0.0) * (geom.raft_depth_m - t_r)
    return w_raft, w_soil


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
    w_raft, w_soil = _weights(dr, geom, t_r, gc, gs)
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
        uplift_ok = fc["uplift_allowed"][c.type]
        if smin < 0 and uplift_ok:
            a_eff = effective_area_circle(dr / 2, e)
            s_ref = n / a_eff if a_eff > 0 else math.inf
        elif fc["pressure_check"] == "sigma_34":
            s_ref = s34
        else:
            s_ref, q = smax, fc["sigma_max_factor"] * q
        ok_p = s_ref <= q and (smin >= 0 or uplift_ok)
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
                m_stab_knm=n * dr / 2 if fs_o is not None else None,
                fs_overturning=fs_o,
                fs_sliding=fs_s,
                ok_pressure=ok_p,
                ok_eccentricity=ok_e,
                ok_overturning=fs_o is None or fs_o >= fc["fs_overturning"],
                ok_sliding=fs_s is None or fs_s >= fc["fs_sliding"],
            )
        )
    return out, w_raft, w_soil


def _record_row(
    rec: Recorder,
    c: CombinationRow,
    r: SoilRow,
    fg: float,
    w_raft: float,
    w_soil: float,
    dr: float,
    t_r: float,
    q_adm: float,
    fc: Mapping[str, Any],
) -> None:
    """Table row of spec_M6 'Outputs' as CalcSteps: N, M, e, s_max, s_min, s_34, checks."""
    pid, tag = f"SOIL.{c.name}.{c.case}", f"{c.name} {c.case}"
    n = rec(
        f"{pid}.N",
        "10.2",
        f"Vertical load on the soil ({tag})",
        "N = N_sb + f_G * (W_r + W_s)",
        {"N_sb": c.N_shaft_base_kn, "f_G": fg, "W_r": w_raft, "W_s": w_soil},
        lambda N_sb, f_G, W_r, W_s: N_sb + f_G * (W_r + W_s),
        "kN",
    )
    m = rec(
        f"{pid}.M",
        "10.2",
        f"Moment at the raft underside ({tag})",
        "M = M_sb + V * t_r",
        {"M_sb": c.M_shaft_base_knm, "V": c.V_shaft_base_kn, "t_r": t_r},
        lambda M_sb, V, t_r: M_sb + V * t_r,
        "kNm",
    )
    e = rec(
        f"{pid}.e",
        "10.2",
        f"Eccentricity ({tag})",
        "e = M / N",
        {"M": m, "N": n},
        lambda M, N: M / N if N > 0 else math.inf,
        "m",
    )
    v = {"N": n, "Dr": dr, "M": m}
    smax = rec(
        f"{pid}.s_max",
        "10.2",
        f"Max soil pressure ({tag})",
        "s_max = N / (pi * Dr^2 / 4) + M / (pi * Dr^3 / 32)",
        v,
        lambda N, Dr, M: N / (PI * Dr**2 / 4) + M / (PI * Dr**3 / 32),
        "kPa",
    )
    smin = rec(
        f"{pid}.s_min",
        "10.2",
        f"Min soil pressure ({tag})",
        "s_min = N / (pi * Dr^2 / 4) - M / (pi * Dr^3 / 32)",
        v,
        lambda N, Dr, M: N / (PI * Dr**2 / 4) - M / (PI * Dr**3 / 32),
        "kPa",
    )
    rec(
        f"{pid}.s_34",
        "10.2",
        f"Soil pressure at 3/4 ({tag})",
        "s_34 = (3 * s_max + s_min) / 4",
        {"s_max": smax, "s_min": smin},
        lambda s_max, s_min: (3 * s_max + s_min) / 4,
        "kPa",
        "common French practice (spec_M6)",
    )
    uplift_ok = fc["uplift_allowed"][c.type]
    if r.sigma_min_kpa < 0 and uplift_ok:
        note = "partial uplift accepted: s_ref = N / A' (EC7 Annex D effective area)"
    elif fc["pressure_check"] == "sigma_34":
        note = "s_ref = s_34"
    else:
        note = f"s_ref = s_max, q x {fc['sigma_max_factor']}"
    rec.check(
        f"{pid}.check_pressure",
        "10.2",
        f"Soil pressure ({tag})",
        "s_ref <= q",
        r.sigma_ref_kpa,
        r.q_allowed_kpa,
        "kPa",
        "s_ref",
        "q",
        note=f"{note}; q = {fc['q_factor'][c.type]} x q_adm = "
        f"{fc['q_factor'][c.type] * q_adm:.0f} kPa",
    )
    if not uplift_ok:
        rec.check(
            f"{pid}.check_uplift",
            "10.2",
            f"No uplift ({tag})",
            "s_min >= 0",
            smin,
            0.0,
            "kPa",
            "s_min",
            "0",
            sense=">=",
            note="spec_M6 v1: s_min < 0 -> enlarge the raft",
        )
    rec.check(
        f"{pid}.check_e",
        "10.2",
        f"Eccentricity ({tag})",
        "e <= k * Dr",
        e,
        fc["core_ratio"][c.type] * dr,
        "m",
        "e",
        "k * Dr",
        note=f"k = {fc['core_ratio'][c.type]} (circle core = Dr/8)",
    )
    if r.fs_overturning is not None:
        sid = f"STAB.{c.name}.{c.case}"
        rec(
            f"{sid}.M_stab",
            "10.3",
            f"Stabilising moment about the raft edge ({tag})",
            "M_stab = N * Dr / 2",
            {"N": n, "Dr": dr},
            lambda N, Dr: N * Dr / 2,
            "kNm",
            note="numerator of FS, to be compared with M",
        )
        fs_o = rec(
            f"{sid}.FS_o",
            "10.3",
            f"Overturning safety factor ({tag})",
            "FS = N * Dr / 2 / M",
            {"N": n, "Dr": dr, "M": m},
            lambda N, Dr, M: N * Dr / 2 / M,
            "-",
            note="EMPTY + wind is usually critical" if c.case == "EMPTY" else "",
        )
        rec.check(
            f"{sid}.check_FS_o",
            "10.3",
            f"Overturning ({tag})",
            "FS >= FS_min",
            fs_o,
            fc["fs_overturning"],
            "-",
            "FS",
            "FS_min",
            sense=">=",
        )
    if r.fs_sliding is not None:
        sid = f"STAB.{c.name}.{c.case}"
        fs_s = rec(
            f"{sid}.FS_s",
            "10.4",
            f"Sliding safety factor ({tag})",
            "FS = mu * N / V",
            {"mu": fc["friction_mu"], "N": n, "V": c.V_shaft_base_kn},
            lambda mu, N, V: mu * N / V,
            "-",
        )
        rec.check(
            f"{sid}.check_FS_s",
            "10.4",
            f"Sliding ({tag})",
            "FS >= FS_min",
            fs_s,
            fc["fs_sliding"],
            "-",
            "FS",
            "FS_min",
            sense=">=",
        )


def soil_checks(
    rec: Recorder,
    geom: Geometry,
    loads: LoadsResult,
    q_adm_kpa: float,
    fc: Mapping[str, Any],
    factors: Mapping[str, float],
    gc: float,
    gs: float,
) -> tuple[float, list[SoilRow], list[dict[str, Any]], bool, float, float]:
    """Raft diameter iterations, soil pressure per combination, overturning and sliding (10.1-10.4).
    Returns (Dr, rows, iterations, converged, W_raft, W_soil). Also used by the ground tank
    (m12_reservoir.ground_foundation, spec_M12 §1.2)."""
    t_r = geom.raft_thickness_m
    # 10.1 Iterations on the raft diameter (one step per iteration) ----------------
    dr0 = round(geom.raft_d_m, 6)
    dr = dr0
    iterations: list[dict[str, Any]] = []
    converged = False
    for k in range(fc["max_dr_iterations"] + 1):
        rows, w_raft, w_soil = _evaluate(
            dr, loads.combinations, factors, geom, t_r, gc, gs, q_adm_kpa, fc
        )
        bad = [r for r in rows if not r.ok]
        failing = [f"{r.combination} {r.case}" for r in bad]
        iterations.append({"iteration": k, "Dr_m": dr, "failing": failing})
        why = "; ".join(f"{r.combination} {r.case}: {', '.join(r.failed())}" for r in bad)
        rec(
            f"ITER.{k:02d}",
            "10.1",
            f"Raft diameter, iteration {k}",
            "Dr_k = Dr_0 + k * step",
            {"Dr_0": dr0, "k": k, "step": fc["dr_step_m"]},
            lambda Dr_0, k, step: round(Dr_0 + k * step, 6),
            "m",
            note=f"fails: {why}" if bad else "all combinations OK",
        )
        if not failing:
            converged = True
            break
        if k < fc["max_dr_iterations"]:
            dr = round(dr + fc["dr_step_m"], 6)
    rec(
        "ITER.Dr",
        "10.1",
        "Raft diameter adopted after iterations",
        "Dr = Dr_0 + k * step",
        {"Dr_0": dr0, "k": len(iterations) - 1, "step": fc["dr_step_m"]},
        lambda Dr_0, k, step: round(Dr_0 + k * step, 6),
        "m",
        note=("converged" if converged else "NOT converged")
        + f" after {len(iterations)} evaluation(s)",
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

    # 10.2-10.4 Table per combination + governing values -----------------------------
    for c, r in zip(loads.combinations, rows, strict=True):
        _record_row(rec, c, r, factors[c.name], w_raft, w_soil, dr, t_r, q_adm_kpa, fc)
    gp = max(rows, key=lambda r: r.sigma_ref_kpa / r.q_allowed_kpa)
    rec.check(
        "SOIL.check_pressure",
        "10.2",
        f"Soil pressure, governing ({gp.combination} {gp.case})",
        "s_ref <= q",
        gp.sigma_ref_kpa,
        gp.q_allowed_kpa,
        "kPa",
        "s_ref",
        "q",
        note=f"from step SOIL.{gp.combination}.{gp.case}.check_pressure",
    )
    ge = max(rows, key=lambda r: r.e_m / (fc["core_ratio"][r.type] * dr))
    rec.check(
        "SOIL.check_e",
        "10.2",
        f"Eccentricity, governing ({ge.combination} {ge.case})",
        "e <= k * Dr",
        ge.e_m,
        fc["core_ratio"][ge.type] * dr,
        "m",
        "e",
        "k * Dr",
        note=f"from step SOIL.{ge.combination}.{ge.case}.check_e",
    )
    ov = [r for r in rows if r.fs_overturning is not None]
    if ov:
        g = min(ov, key=lambda r: r.fs_overturning)
        rec.check(
            "STAB.overturning",
            "10.3",
            f"Overturning, governing ({g.combination} {g.case})",
            "FS >= FS_min",
            g.fs_overturning,
            fc["fs_overturning"],
            "-",
            "FS",
            "FS_min",
            sense=">=",
            note=f"from step STAB.{g.combination}.{g.case}.FS_o",
        )
    sl = [r for r in rows if r.fs_sliding is not None]
    if sl:
        g = min(sl, key=lambda r: r.fs_sliding)
        rec.check(
            "STAB.sliding",
            "10.4",
            f"Sliding, governing ({g.combination} {g.case})",
            "FS >= FS_min",
            g.fs_sliding,
            fc["fs_sliding"],
            "-",
            "FS",
            "FS_min",
            sense=">=",
            note=f"from step STAB.{g.combination}.{g.case}.FS_s",
        )

    return dr, rows, iterations, converged, w_raft, w_soil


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

    dr, rows, iterations, converged, w_raft, w_soil = soil_checks(
        rec, geom, loads, q_adm_kpa, fc, factors, gc, gs
    )

    # 9.6 Raft reinforcement: plate on the shaft (ring support) ------------------------
    cx = _Ctx(cfgs)
    sec = "9.6"
    h_soil = geom.raft_depth_m - t_r
    elu = [r for r in rows if r.type == "ELU"]
    els = [r for r in rows if r.type == "ELS"]
    gu = max(elu, key=lambda r: r.sigma_34_kpa)
    gs_ = max(els, key=lambda r: r.sigma_34_kpa)
    b = rec(
        "RAFT.b",
        sec,
        "Ring support radius (shaft mean radius)",
        "b = (Ds_ext + Ds_int) / 4",
        {"Ds_ext": geom.shaft_d_ext_m, "Ds_int": geom.shaft_d_int_m},
        lambda Ds_ext, Ds_int: (Ds_ext + Ds_int) / 4,
        "m",
    )
    acc = [r for r in rows if r.type == "ACC"]  # review C7: seismic situation on the raft
    cases = [("u", gu, cx.kG), ("ser", gs_, 1.0)]
    if acc:
        cases.append(("acc", max(acc, key=lambda r: r.sigma_34_kpa), 1.0))
    loads_by_tag = {}
    for tag, row, k_g in cases:
        lbl = {"u": "ELU", "ser": "ELS", "acc": "ACC"}[tag]
        p_in = rec(
            f"RAFT.p_in_{tag}",
            sec,
            f"Net upward pressure inside the shaft, {lbl} ({row.combination} {row.case})",
            "p_in = s_34 - k_G * gamma_c * t_r",
            {"s_34": row.sigma_34_kpa, "k_G": k_g, "gamma_c": gc, "t_r": t_r},
            lambda s_34, k_G, gamma_c, t_r: s_34 - k_G * gamma_c * t_r,
            "kPa",
            note="uniform s_34 (conservative); no backfill inside the hollow shaft",
        )
        p_out = rec(
            f"RAFT.p_out_{tag}",
            sec,
            f"Net upward pressure outside the shaft, {lbl}",
            "p_out = s_34 - k_G * (gamma_c * t_r + gamma_s * h_s)",
            {
                "s_34": row.sigma_34_kpa,
                "k_G": k_g,
                "gamma_c": gc,
                "t_r": t_r,
                "gamma_s": gs,
                "h_s": h_soil,
            },
            lambda s_34, k_G, gamma_c, t_r, gamma_s, h_s: (
                s_34 - k_G * (gamma_c * t_r + gamma_s * h_s)
            ),
            "kPa",
        )
        loads_by_tag[tag] = (max(p_in, 0.0), max(p_out, 0.0), 0.0)
    f = plate_on_ring(
        rec,
        cx,
        "RAFT",
        sec,
        "raft",
        loads_by_tag["u"],
        loads_by_tag["ser"],
        dr / 2,
        b,
        cx.rc["plate"]["raft_support"],
    )
    m_sup_u, m_span_u = f.M_sup_u, f.M_span_u
    if "acc" in loads_by_tag:
        fa = plate_on_ring(rec, cx, "RAFT.ACC", sec, "raft, seismic situation",
                           loads_by_tag["acc"], loads_by_tag["ser"], dr / 2, b,
                           cx.rc["plate"]["raft_support"])  # fmt: skip
        ratio = {"fsu": cx.fsu, "fsu_acc": cx.fsu_acc}
        m_sup_u = rec("RAFT.Mu_sup", sec, "Raft design moment, load face (ELU or seismic)",
                      "Mu = max(Mu_ELU, Mu_ACC * fsu / fsu_acc)",
                      {"Mu_ELU": f.M_sup_u, "Mu_ACC": fa.M_sup_u, **ratio},
                      lambda Mu_ELU, Mu_ACC, fsu, fsu_acc: max(Mu_ELU, Mu_ACC * fsu / fsu_acc),
                      "kNm/m", "BAEL 91 A.4.3 (accidental steel stress), review C7")  # fmt: skip
        m_span_u = rec("RAFT.Mu_span", sec, "Raft design moment, far face (ELU or seismic)",
                       "Mu = max(Mu_ELU, Mu_ACC * fsu / fsu_acc)",
                       {"Mu_ELU": f.M_span_u, "Mu_ACC": fa.M_span_u, **ratio},
                       lambda Mu_ELU, Mu_ACC, fsu, fsu_acc: max(Mu_ELU, Mu_ACC * fsu / fsu_acc),
                       "kNm/m", "BAEL 91 A.4.3 (accidental steel stress), review C7")  # fmt: skip
    c_f = cx.rc["cover"]["foundation_m"]
    area = PI * dr**2 / 4
    # upward load: far face = top face (positive M), load face = bottom face (hogging)
    steel = [
        _rect_element(
            rec,
            cx,
            "raft (bottom face)",
            "RAFT.bot",
            sec,
            m_sup_u,
            f.M_sup_s,
            t_r,
            c_f,
            cx.sigma_s_fp,
            area,
            2,
            f"Mu = {m_sup_u:.1f} kNm/m",
            "raft",
        ),
        _rect_element(
            rec,
            cx,
            "raft (top face)",
            "RAFT.top",
            sec,
            m_span_u,
            f.M_span_s,
            t_r,
            c_f,
            cx.sigma_s_fp,
            area,
            2,
            f"Mu = {m_span_u:.1f} kNm/m",
            "raft",
        ),
    ]
    tau_ok = _tau(rec, cx, "RAFT", sec, "raft at the shaft", f.V_u, t_r - c_f, "slab")
    # the shear check is that of the whole raft: both faces are not OK if it fails
    steel = [s.model_copy(update={"checks_ok": s.checks_ok and tau_ok}) for s in steel]

    # Punching under the shaft wall (BAEL A.5.2,42), shaft force only, two contours
    elu_c = [c for c in loads.combinations if c.type == "ELU"]
    cn = max(elu_c, key=lambda c: c.N_shaft_base_kn)
    rn = next(r for r in rows if r.combination == cn.name and r.case == cn.case)
    nu = rec(
        "PUNCH.Nu",
        sec,
        f"Shaft axial force on the raft, ELU ({cn.name} {cn.case})",
        "Nu = N_shaft_base",
        {"N_shaft_base": cn.N_shaft_base_kn},
        lambda N_shaft_base: N_shaft_base,
        "kN",
        note="raft and backfill weights are not punching loads",
    )
    dv = {"Ds_ext": geom.shaft_d_ext_m, "Ds_int": geom.shaft_d_int_m, "h": t_r}
    uc = rec(
        "PUNCH.uc",
        sec,
        "Punching perimeter at mid-depth (outer + inner contour of the annular wall)",
        "uc = pi * (Ds_ext + h) + pi * max(Ds_int - h, 0)",
        dv,
        lambda Ds_ext, Ds_int, h: PI * (Ds_ext + h) + PI * max(Ds_int - h, 0.0),
        "m",
    )
    a_c = rec(
        "PUNCH.A_c",
        sec,
        "Area inside the punching contours (diffusion at 45 deg to mid-depth)",
        "A_c = pi / 4 * ((Ds_ext + h)^2 - max(Ds_int - h, 0)^2)",
        dv,
        lambda Ds_ext, Ds_int, h: PI / 4 * ((Ds_ext + h) ** 2 - max(Ds_int - h, 0.0) ** 2),
        "m2",
    )
    p_net = rec(
        "PUNCH.p_net",
        sec,
        "Mean net soil pressure under the contour, ELU",
        "p = N / (pi * Dr^2 / 4) - k_G * gamma_c * t_r",
        {"N": rn.N_kn, "Dr": dr, "k_G": cx.kG, "gamma_c": gc, "t_r": t_r},
        lambda N, Dr, k_G, gamma_c, t_r: N / (PI * Dr**2 / 4) - k_G * gamma_c * t_r,
        "kPa",
    )
    q_u = rec(
        "PUNCH.Qu",
        sec,
        "Punching load",
        "Qu = Nu - p * A_c",
        {"Nu": nu, "p": p_net, "A_c": a_c},
        lambda Nu, p, A_c: max(Nu - p * A_c, 0.0),
        "kN",
    )
    gb = mat["gamma_b"]["durable"]
    q_lim = rec(
        "PUNCH.Q_lim",
        sec,
        "Punching resistance",
        "Q_lim = k * uc * h * fc28 / gamma_b",
        {"k": fc["punching_k"], "uc": uc, "h": t_r, "fc28": cx.fc28 * KPA, "gamma_b": gb},
        lambda k, uc, h, fc28, gamma_b: k * uc * h * fc28 / gamma_b,
        "kN",
        "BAEL 91 A.5.2,42",
    )
    punch_ok = rec.check(
        "PUNCH.check",
        sec,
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
    all_ok = converged and punch_ok and tau_ok and all(s.checks_ok for s in steel)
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
