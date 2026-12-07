"""M6 of a columns support (spec_M12 §1.1): footings + tie beams, or one ring raft.

Forces: base reactions of every column of the M4 frame (per combination, case and direction;
seismic SRSS as in M4) for the footings; M3 combination rows at the foundation underside for
the ring raft and for the global stability. Same rules as M6 (foundation.yaml): q = q_factor
q_adm, sigma_34 or sigma_max, partial uplift accepted for the types of `uplift_allowed` (then the
effective area), overturning and sliding on `stability_types`. Size B (footing side / ring width)
increased by `step_m` (columns.yaml) until every combination passes.

Footing (square B x B, thickness t): N_s = N + f_G (W_f + W_s), moments at the underside
M' = M + H t, e_x = |M_z'| / N_s, e_z = |M_x'| / N_s,
sigma = N_s / B^2 (1 +/- 6 e_x / B +/- 6 e_z / B); core e_x / B + e_z / B <= k (1/6 = no uplift);
partial uplift: A' = (B - 2 e_x)(B - 2 e_z) (Meyerhof). Steel by the BAEL strut method
(bielles): As = N' (B - b) / (8 d fsu), N' = N (1 + 3 e / B), rigid if d >= (B - b) / 4.
Tie beams: F = max(N_max / alpha, F_min) in tension, As = F / fsu (RPA 99 practice, DEMO).
Ring raft (radius r_b, width w): annulus A = 2 pi r_b w, W = I / r_o; longitudinal bending of a
ring on n supports, M_sup = q R^2 (1 - phi cot phi), M_span = q R^2 (phi / sin phi - 1),
phi = pi / n (Roark, circular ring on equally spaced supports); transverse cantilever p a^2 / 2.
Uplift of the windward column (EMPTY + wind / seismic): f_G (W_f + W_s) >= fs |N| when N < 0.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import ColumnsGeometry
from hydra_etudes.m3_loads import LoadsResult
from hydra_etudes.m5_rc_design import (
    ElementDesign,
    _Ctx,
    _rect_bending,
    _rect_element,
    choose_bars,
    choose_ring_bars,
    ring_tension_steel,
)
from hydra_etudes.m6_foundation import FoundationResult
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
KPA = 1000.0


class FootRow(BaseModel):
    combination: str
    type: str
    case: str
    direction: int
    column: int
    N_kn: float  # on the soil
    ex_m: float
    ez_m: float
    sigma_max_kpa: float
    sigma_min_kpa: float
    sigma_ref_kpa: float
    q_allowed_kpa: float
    ok_pressure: bool
    ok_eccentricity: bool

    @property
    def ok(self) -> bool:
        return self.ok_pressure and self.ok_eccentricity


class ColumnsFoundationResult(FoundationResult):
    """FoundationResult of a columns support: raft_d_m = footing side B (or ring width w)."""

    foundation_type: str
    governing_rows: list[FootRow]  # per combination and case
    W_soil_each_kn: float
    uplift_N_kn: float  # smallest column base force, EMPTY + wind / seismic (< 0 = tension)
    uplift_ok: bool
    uplift_text: str
    tie_force_kn: float | None


def _footing_rows(st: Any, b: float, t: float, w_f: float, w_s: float, factors: Mapping[str, float],
                  q_adm: float, fc: Mapping[str, Any], core: Mapping[str, float]) -> list[FootRow]:  # fmt: skip
    out = []
    for r in st.base_rows:
        fg = factors[r.combination]
        n = r.N_kn + fg * (w_f + w_s)
        mx, mz = r.Mx_knm + r.Hz_kn * t, r.Mz_knm - r.Hx_kn * t
        ex = abs(mz) / n if n > 0 else math.inf
        ez = abs(mx) / n if n > 0 else math.inf
        a = b * b
        smax = n / a * (1 + 6 * ex / b + 6 * ez / b) if n > 0 else math.inf
        smin = n / a * (1 - 6 * ex / b - 6 * ez / b) if n > 0 else -math.inf
        s34 = (3 * smax + smin) / 4
        q = fc["q_factor"][r.type] * q_adm
        uplift_ok = fc["uplift_allowed"][r.type]
        if n <= 0:
            s_ref = math.inf
        elif smin < 0 and uplift_ok:
            a_eff = max(b - 2 * ex, 0.0) * max(b - 2 * ez, 0.0)
            s_ref = n / a_eff if a_eff > 0 else math.inf
        elif fc["pressure_check"] == "sigma_34":
            s_ref = s34
        else:
            s_ref, q = smax, fc["sigma_max_factor"] * q
        ok_p = s_ref <= q and (smin >= 0 or uplift_ok)
        ok_e = n > 0 and (ex + ez) / b <= core[r.type]
        out.append(FootRow(combination=r.combination, type=r.type, case=r.case,
                           direction=r.direction, column=r.column, N_kn=n, ex_m=ex, ez_m=ez,
                           sigma_max_kpa=smax, sigma_min_kpa=smin, sigma_ref_kpa=s_ref,
                           q_allowed_kpa=q, ok_pressure=ok_p, ok_eccentricity=ok_e))  # fmt: skip
    return out


def run(
    geom: ColumnsGeometry,
    loads: LoadsResult,
    st: Any,
    q_adm_kpa: float,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[ColumnsFoundationResult, list[CalcStep]]:
    cfgs = cfgs or {}

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    fc, mat, cc = cfg("foundation"), cfg("materials"), cfg("columns")
    cf = cc["foundation"]
    combos = cfg("combinations")["combinations"]
    factors = {c["name"]: c["G"] for c in combos}
    gc, gs = mat["concrete"]["unit_weight_kn_m3"], fc["soil_unit_weight_kn_m3"]
    t, depth, n = geom.raft_thickness_m, geom.raft_depth_m, geom.n_columns
    dcol = geom.column_d_m
    rec = Recorder("M6", "spec_M12 §1.1 / spec_M6")
    cx = _Ctx(cfgs)
    ring = geom.column_foundation == "ring_raft"
    if ring:
        return _ring_raft(rec, cx, geom, loads, st, q_adm_kpa, fc, cf, factors, gc, gs)

    # 10.1 Iterations on the footing side B ------------------------------------------
    b0 = round(geom.raft_d_m, 6)
    b = b0
    iterations: list[dict[str, Any]] = []
    converged = False
    for k in range(cf["max_iterations"] + 1):
        w_f = gc * b * b * t
        w_s = gs * max(b * b - PI * dcol**2 / 4, 0.0) * (depth - t)
        rows = _footing_rows(st, b, t, w_f, w_s, factors, q_adm_kpa, fc, cf["core_ratio"])
        bad = [r for r in rows if not r.ok]
        failing = sorted({f"{r.combination} {r.case}" for r in bad})
        iterations.append({"iteration": k, "Dr_m": b, "failing": failing})
        rec(f"FOOT.ITER.{k:02d}", "10.1", f"Côté des semelles, itération {k}",
            "B_k = B_0 + k * step", {"B_0": b0, "k": k, "step": cf["step_m"]},
            lambda B_0, k, step: round(B_0 + k * step, 6), "m",
            note=f"fails: {', '.join(failing)}" if bad else "all combinations OK")  # fmt: skip
        if not bad:
            converged = True
            break
        if k < cf["max_iterations"]:
            b = round(b + cf["step_m"], 6)
    rec("FOOT.B", "10.1", "Côté des semelles adopté", "B = B_0 + k * step",
        {"B_0": b0, "k": len(iterations) - 1, "step": cf["step_m"]},
        lambda B_0, k, step: round(B_0 + k * step, 6), "m",
        note=("converged" if converged else "NOT converged") + f" after {len(iterations)} evaluation(s)")  # fmt: skip
    w_f = rec("FOOT.W", "10.1", "Poids d'une semelle", "W_f = gamma_c * B^2 * t",
              {"gamma_c": gc, "B": b, "t": t}, lambda gamma_c, B, t: gamma_c * B**2 * t, "kN")  # fmt: skip
    w_s = rec("FOOT.W_soil", "10.1", "Remblai sur une semelle",
              "W_s = gamma_s * (B^2 - pi * D^2 / 4) * (d_f - t)",
              {"gamma_s": gs, "B": b, "D": dcol, "d_f": depth, "t": t},
              lambda gamma_s, B, D, d_f, t: gamma_s * max(B**2 - PI * D**2 / 4, 0.0) * (d_f - t),
              "kN")  # fmt: skip

    # 10.2 governing row of every combination and case -------------------------------
    governing: list[FootRow] = []
    for c in combos:
        for case in ("EMPTY", "FULL"):
            sel = [r for r in rows if r.combination == c["name"] and r.case == case]
            if not sel:
                continue
            g = max(sel, key=lambda r: (not r.ok, r.sigma_ref_kpa / r.q_allowed_kpa))
            governing.append(g)
            _record_foot(rec, g, st, b, t, w_f, w_s, factors[g.combination], q_adm_kpa, fc,
                         cf["core_ratio"])  # fmt: skip
    gp = max(governing, key=lambda r: r.sigma_ref_kpa / r.q_allowed_kpa)
    rec.check("SOIL.check_pressure", "10.2",
              f"Contrainte sous semelle, cas déterminant ({gp.combination} {gp.case}, poteau {gp.column})",
              "s_ref <= q", gp.sigma_ref_kpa, gp.q_allowed_kpa, "kPa", "s_ref", "q",
              note=f"from step FOOT.{gp.combination}.{gp.case}.check_pressure")  # fmt: skip

    # uplift of the windward column ----------------------------------------------------
    up_ok, up_n, up_text = _uplift(rec, st, factors, w_f + w_s, cf["fs_uplift"], "semelle")

    # global stability (M3 rows at the foundation underside) ------------------------
    w_soil_tot = n * w_s
    _stability(rec, loads, factors, w_soil_tot, geom.r_base_m + b / 2, fc)

    # 9.6 footing steel (BAEL bielles) -------------------------------------------------
    sec = "9.6"
    c_f = cx.rc["cover"]["foundation_m"]
    elu = [r for r in rows if r.type == "ELU"]
    gu = max(elu, key=lambda r: r.N_kn * (1 + 3 * max(r.ex_m, r.ez_m) / b))
    d = rec("FOOT.d", sec, "Hauteur utile des semelles", "d = t - c", {"t": t, "c": c_f},
            lambda t, c: t - c, "m")  # fmt: skip
    ok_rigid = rec.check("FOOT.check_rigid", sec, "Semelle rigide (méthode des bielles)",
                         "d >= (B - b) / 4", d, (b - dcol) * cf["rigid_ratio"], "m", "d",
                         "(B - b) / 4", sense=">=", reference="BAEL / DTU 13.12 bielles",
                         note="b = column diameter")  # fmt: skip
    nu_ = rec("FOOT.N_u", sec, f"Effort de calcul des bielles ({gu.combination} {gu.case}, poteau {gu.column})",
              "N' = N * (1 + 3 * e / B)", {"N": gu.N_kn, "e": max(gu.ex_m, gu.ez_m), "B": b},
              lambda N, e, B: N * (1 + 3 * e / B), "kN", "BAEL bielles (e <= B / 6)")  # fmt: skip
    as_dir = rec("FOOT.As", sec, "Acier inférieur d'une semelle, par direction",
                 "As = N' * (B - b) / (k * d * fsu)",
                 {"N'": nu_, "B": b, "b": dcol, "k": cf["bielles_k"], "d": d, "fsu": cx.fsu},
                 lambda **v: v["N'"] * (v["B"] - v["b"]) / (v["k"] * v["d"] * v["fsu"]), "m2",
                 "BAEL bielles")  # fmt: skip
    as_min = rec("FOOT.bot.As_min", sec, "Acier minimal des semelles (non-fragilité)",
                 "As_min = k * b * d * ft28 / fe",
                 {"k": cx.rc["min_steel"]["bending_k"], "b": 1.0, "d": d, "ft28": cx.ft28, "fe": cx.fe},
                 lambda k, b, d, ft28, fe: k * b * d * ft28 / fe, "m2/m", "BAEL 91 A.4.2,1")  # fmt: skip
    per_m = max(as_dir / b, as_min)
    bars = choose_bars(per_m, 1, cx.rc)
    a_prov = rec("FOOT.bot.As_prov", sec, f"Acier prévu des semelles ({bars.label})",
                 "As_prov = n * pi * phi^2 / 4", {"n": int(bars.count), "phi": bars.bar_mm / 1000},
                 lambda n, phi: n * PI * phi**2 / 4, "m2/m", note="per metre, each direction")  # fmt: skip
    ok_as = rec.check("FOOT.bot.check_As", sec, "Acier des semelles", "As_prov >= As_req",
                      a_prov, per_m, "m2/m", "As_prov", "As_req", sense=">=")  # fmt: skip
    kg_f = a_prov * b * b * 2 * n * cx.rho_s
    steel = [ElementDesign(element=f"semelles (x{n}, {b:.2f} x {b:.2f} m)", force=f"N' = {nu_:.0f} kN",
                           As_req_m2=per_m, As_min_m2=as_min, bars=bars,
                           checks_ok=ok_rigid and ok_as and bars.fits, steel_kg=kg_f,
                           part="footings", step="M6.FOOT.bot")]  # fmt: skip

    # tie beams --------------------------------------------------------------------------
    tie_f = None
    if any(e.name == "tie_beams" for e in geom.elements):
        tie, tie_f = _tie_beams(rec, cx, geom, st, cf)
        steel.append(tie)
    kg = sum(s.steel_kg for s in steel)
    all_ok = converged and up_ok and all(s.checks_ok for s in steel)
    return ColumnsFoundationResult(
        raft_d_m=b, raft_thickness_m=t, iterations=iterations, converged=converged, rows=[],
        W_raft_kn=n * w_f, W_soil_kn=w_soil_tot, steel=steel, punching_ok=ok_rigid,
        steel_kg=kg, all_ok=all_ok, foundation_type="footings", governing_rows=governing,
        W_soil_each_kn=w_s, uplift_N_kn=up_n, uplift_ok=up_ok, uplift_text=up_text,
        tie_force_kn=tie_f,
    ), rec.steps  # fmt: skip


def _record_foot(rec: Recorder, r: FootRow, st: Any, b: float, t: float, w_f: float, w_s: float,
                 fg: float, q_adm: float, fc: Mapping[str, Any], core: Mapping[str, float]) -> None:  # fmt: skip
    """Governing footing of one combination and case as CalcSteps (spec_M6 table)."""
    base = next(x for x in st.base_rows if x.combination == r.combination and x.case == r.case
                and x.direction == r.direction and x.column == r.column)  # fmt: skip
    pid = f"FOOT.{r.combination}.{r.case}"
    tag = f"{r.combination} {r.case}, poteau {r.column}, direction {r.direction}"
    nn = rec(f"{pid}.N", "10.2", f"Charge verticale sur le sol ({tag})", "N = N_c + f_G * (W_f + W_s)",
             {"N_c": base.N_kn, "f_G": fg, "W_f": w_f, "W_s": w_s},
             lambda N_c, f_G, W_f, W_s: N_c + f_G * (W_f + W_s), "kN")  # fmt: skip
    ex = rec(f"{pid}.e_x", "10.2", f"Excentricité selon x ({tag})", "e_x = |M_z - H_x * t| / N",
             {"M_z": base.Mz_knm, "H_x": base.Hx_kn, "t": t, "N": nn},
             lambda M_z, H_x, t, N: abs(M_z - H_x * t) / N if N > 0 else math.inf, "m")  # fmt: skip
    ez = rec(f"{pid}.e_z", "10.2", f"Excentricité selon z ({tag})", "e_z = |M_x + H_z * t| / N",
             {"M_x": base.Mx_knm, "H_z": base.Hz_kn, "t": t, "N": nn},
             lambda M_x, H_z, t, N: abs(M_x + H_z * t) / N if N > 0 else math.inf, "m")  # fmt: skip
    v = {"N": nn, "B": b, "e_x": ex, "e_z": ez}
    rec(f"{pid}.s_max", "10.2", f"Contrainte maximale ({tag})",
        "s_max = N / B^2 * (1 + 6 * e_x / B + 6 * e_z / B)", v,
        lambda N, B, e_x, e_z: N / B**2 * (1 + 6 * e_x / B + 6 * e_z / B), "kPa")  # fmt: skip
    rec(f"{pid}.s_min", "10.2", f"Contrainte minimale ({tag})",
        "s_min = N / B^2 * (1 - 6 * e_x / B - 6 * e_z / B)", v,
        lambda N, B, e_x, e_z: N / B**2 * (1 - 6 * e_x / B - 6 * e_z / B), "kPa")  # fmt: skip
    uplift_ok = fc["uplift_allowed"][r.type]
    if r.sigma_min_kpa < 0 and uplift_ok:
        note = "partial uplift accepted: s_ref = N / ((B - 2 e_x)(B - 2 e_z)) (Meyerhof)"
    elif fc["pressure_check"] == "sigma_34":
        note = "s_ref = (3 s_max + s_min) / 4"
    else:
        note = f"s_ref = s_max, q x {fc['sigma_max_factor']}"
    rec.check(f"{pid}.check_pressure", "10.2", f"Contrainte sous semelle ({tag})", "s_ref <= q",
              r.sigma_ref_kpa, r.q_allowed_kpa, "kPa", "s_ref", "q",
              note=f"{note}; q = {fc['q_factor'][r.type]} x q_adm = {fc['q_factor'][r.type] * q_adm:.0f} kPa")  # fmt: skip
    if not uplift_ok:
        rec.check(f"{pid}.check_uplift", "10.2", f"Pas de soulèvement de la semelle ({tag})",
                  "s_min >= 0", r.sigma_min_kpa, 0.0, "kPa", "s_min", "0", sense=">=")  # fmt: skip
    rec.check(f"{pid}.check_e", "10.2", f"Excentricité ({tag})", "(e_x + e_z) / B <= k",
              (r.ex_m + r.ez_m) / b, core[r.type], "-", "(e_x + e_z) / B", "k",
              note=f"k = {core[r.type]} (columns.yaml foundation.core_ratio; 1/6 = no uplift)")  # fmt: skip


def _uplift(rec: Recorder, st: Any, factors: Mapping[str, float], w_stab: float, fs: float,
            what: str) -> tuple[bool, float, str]:  # fmt: skip
    """Windward column, tank EMPTY + wind / seismic: f_G * W_stab >= fs * max(-N, 0)."""
    combos = {c["name"]: c for c in load_config("combinations")["combinations"]}
    rows = [r for r in st.base_rows if r.case == "EMPTY"
            and (combos[r.combination]["W"] or combos[r.combination]["E"])]  # fmt: skip
    g = min(rows, key=lambda r: r.N_kn + factors[r.combination] * w_stab)
    tag = f"{g.combination} EMPTY, poteau {g.column}, direction {g.direction}"
    n_c = rec("UPLIFT.N", "10.3", f"Effort normal du poteau au vent, cuve vide ({tag})",
              "N = N_col", {"N_col": g.N_kn}, lambda N_col: N_col, "kN",
              note="M4 base reaction; negative = tension (the column pulls its foundation)")  # fmt: skip
    stab = rec("UPLIFT.W_stab", "10.3", f"Poids stabilisant sous le poteau ({what} + remblai)",
               "W = f_G * W_stab", {"f_G": factors[g.combination], "W_stab": w_stab},
               lambda f_G, W_stab: f_G * W_stab, "kN")  # fmt: skip
    ok = rec.check("UPLIFT.check", "10.3", "Soulèvement du poteau au vent (cuve vide)",
                   "W >= fs * max(-N, 0)", stab, fs * max(-n_c, 0.0), "kN", "W", "fs * max(-N, 0)",
                   sense=">=", reference="columns.yaml foundation.fs_uplift",
                   note=f"fs = {fs}; " + ("the windward column is in tension" if n_c < 0
                                          else "no tension in the windward column"))  # fmt: skip
    if n_c < 0:
        text = (f"Poteau au vent tendu (N = {n_c:.1f} kN, {tag}) : "
                + ("repris par le poids de la fondation." if ok else "NON repris par la fondation."))
    else:
        text = f"Pas de traction dans le poteau au vent (N min = {n_c:.1f} kN, {tag})."
    return ok, n_c, text


def _stability(rec: Recorder, loads: LoadsResult, factors: Mapping[str, float], w_soil: float,
               lever: float, fc: Mapping[str, Any]) -> None:  # fmt: skip
    """Global overturning about the outer edge of the foundations and sliding (M3 rows)."""
    fs_o: list[tuple[float, str]] = []
    fs_s: list[tuple[float, str]] = []
    for c in loads.combinations:
        if c.type not in fc["stability_types"]:
            continue
        sid, tag = f"STAB.{c.name}.{c.case}", f"{c.name} {c.case}"
        nn = rec(f"{sid}.N", "10.3", f"Charge verticale totale sur le sol ({tag})",
                 "N = N_r + f_G * W_s", {"N_r": c.N_raft_kn, "f_G": factors[c.name], "W_s": w_soil},
                 lambda N_r, f_G, W_s: N_r + f_G * W_s, "kN",
                 note="N_r of M3 (structure + foundations), W_s = backfill over the foundations")  # fmt: skip
        if c.M_raft_knm > 1e-9:
            f = rec(f"{sid}.FS_o", "10.3", f"Coefficient de sécurité au renversement ({tag})",
                    "FS = N * r_e / M", {"N": nn, "r_e": lever, "M": c.M_raft_knm},
                    lambda N, r_e, M: N * r_e / M, "-",
                    note="r_e = radius of the outer edge of the foundations")  # fmt: skip
            fs_o.append((f, tag))
        if c.V_raft_kn > 1e-9:
            f = rec(f"{sid}.FS_s", "10.4", f"Coefficient de sécurité au glissement ({tag})",
                    "FS = mu * N / V", {"mu": fc["friction_mu"], "N": nn, "V": c.V_raft_kn},
                    lambda mu, N, V: mu * N / V, "-")  # fmt: skip
            fs_s.append((f, tag))
    if fs_o:
        f, tag = min(fs_o)
        rec.check("STAB.overturning", "10.3", f"Renversement, cas déterminant ({tag})",
                  "FS >= FS_min", f, fc["fs_overturning"], "-", "FS", "FS_min", sense=">=")  # fmt: skip
    if fs_s:
        f, tag = min(fs_s)
        rec.check("STAB.sliding", "10.4", f"Glissement, cas déterminant ({tag})",
                  "FS >= FS_min", f, fc["fs_sliding"], "-", "FS", "FS_min", sense=">=")  # fmt: skip


def _tie_beams(rec: Recorder, cx: _Ctx, geom: ColumnsGeometry, st: Any,
               cf: Mapping[str, Any]) -> tuple[ElementDesign, float]:  # fmt: skip
    sec = "9.6"
    tb = cf["tie_beam"]
    n_max = max(r.N_kn for r in st.base_rows if r.type in ("ELU", "ACC"))
    f = rec("TIE.F", sec, "Effort dans les longrines (traction ou compression)",
            "F = max(N_max / alpha, F_min)",
            {"N_max": n_max, "alpha": cf["tie_alpha"], "F_min": cf["tie_force_min_kn"]},
            lambda N_max, alpha, F_min: max(N_max / alpha, F_min), "kN",
            "RPA 99 10.1.1 practice (columns.yaml, DEMO)")  # fmt: skip
    a_u = rec("TIE.Au", sec, "Acier des longrines (traction)", "Au = F / fsu",
              {"F": f, "fe": cx.fe, "gamma_s": cx.fe * KPA / cx.fsu},
              lambda F, fe, gamma_s: ring_tension_steel(F, fe, gamma_s), "m2", "BAEL 91")  # fmt: skip
    a_min = rec("TIE.As_min", sec, "Acier minimal des longrines (non-fragilité)",
                "As_min = B * ft28 / fe", {"B": tb["b_m"] * tb["h_m"], "ft28": cx.ft28, "fe": cx.fe},
                lambda B, ft28, fe: B * ft28 / fe, "m2", "BAEL 91 A.4.2")  # fmt: skip
    a_req = max(a_u, a_min)
    bars = choose_ring_bars(a_req, cx.rc)
    a_prov = rec("TIE.As_prov", sec, f"Acier prévu des longrines ({bars.label})",
                 "As_prov = n * pi * phi^2 / 4", {"n": int(bars.count), "phi": bars.bar_mm / 1000},
                 lambda n, phi: n * PI * phi**2 / 4, "m2")  # fmt: skip
    ok = rec.check("TIE.check_As", sec, "Acier des longrines", "As_prov >= As_req", a_prov, a_req,
                   "m2", "As_prov", "As_req", sense=">=")  # fmt: skip
    length = geom.element("tie_beams").dims["L"]
    kg = a_prov * length * cx.rho_s
    return ElementDesign(element="longrines", force=f"F = {f:.0f} kN", As_req_m2=a_req,
                         As_min_m2=a_min, bars=bars, checks_ok=ok and bars.fits, steel_kg=kg,
                         part="tie_beams", step="M6.TIE"), f  # fmt: skip


# --------------------------------------------------------------------------- #
# Ring raft
# --------------------------------------------------------------------------- #


def _ring_raft(rec: Recorder, cx: _Ctx, geom: ColumnsGeometry, loads: LoadsResult, st: Any,
               q_adm: float, fc: Mapping[str, Any], cf: Mapping[str, Any],
               factors: Mapping[str, float], gc: float, gs: float,
               ) -> tuple[ColumnsFoundationResult, list[CalcStep]]:  # fmt: skip
    t, depth, n, r = geom.raft_thickness_m, geom.raft_depth_m, geom.n_columns, geom.r_base_m
    dcol = geom.column_d_m
    w0 = round(geom.raft_d_m, 6)
    w = w0
    iterations: list[dict[str, Any]] = []
    converged = False

    def evaluate(w: float) -> tuple[list[tuple[Any, float, float, float, float, bool]], float, float]:
        a = 2 * PI * r * w
        ro, ri = r + w / 2, max(r - w / 2, 0.0)
        wm = PI * (ro**4 - ri**4) / 4 / ro
        w_r = gc * a * t
        w_s = gs * max(a - n * PI * dcol**2 / 4, 0.0) * (depth - t)
        out = []
        for c in loads.combinations:
            fg = factors[c.name]
            nn = c.N_shaft_base_kn + fg * (w_r + w_s)
            mm = c.M_shaft_base_knm + c.V_shaft_base_kn * t
            smax, smin = nn / a + mm / wm, nn / a - mm / wm
            s34 = (3 * smax + smin) / 4
            q = fc["q_factor"][c.type] * q_adm
            allowed = fc["uplift_allowed"][c.type]
            s_ref = smax if (smin < 0 and allowed) else s34
            out.append((c, nn, mm, smax, smin, s_ref <= q and (smin >= 0 or allowed)))
        return out, w_r, w_s

    for k in range(cf["max_iterations"] + 1):
        rows, w_r, w_s = evaluate(w)
        failing = [f"{c.name} {c.case}" for c, *_, ok in rows if not ok]
        iterations.append({"iteration": k, "Dr_m": w, "failing": failing})
        rec(f"RING.ITER.{k:02d}", "10.1", f"Largeur du radier annulaire, itération {k}",
            "w_k = w_0 + k * step", {"w_0": w0, "k": k, "step": cf["step_m"]},
            lambda w_0, k, step: round(w_0 + k * step, 6), "m",
            note=f"fails: {', '.join(failing)}" if failing else "all combinations OK")  # fmt: skip
        if not failing:
            converged = True
            break
        if k < cf["max_iterations"]:
            w = round(w + cf["step_m"], 6)
    a = rec("RING.A", "10.1", "Surface du radier annulaire", "A = 2 * pi * r_b * w",
            {"r_b": r, "w": w}, lambda r_b, w: 2 * PI * r_b * w, "m2")  # fmt: skip
    wm = rec("RING.W", "10.1", "Module de flexion du radier annulaire",
             "W = pi * ((r_b + w / 2)^4 - (r_b - w / 2)^4) / (4 * (r_b + w / 2))", {"r_b": r, "w": w},
             lambda r_b, w: PI * ((r_b + w / 2) ** 4 - max(r_b - w / 2, 0) ** 4) / (4 * (r_b + w / 2)),
             "m3")  # fmt: skip
    w_r = rec("RING.W_raft", "10.1", "Poids du radier annulaire", "W_r = gamma_c * A * t",
              {"gamma_c": gc, "A": a, "t": t}, lambda gamma_c, A, t: gamma_c * A * t, "kN")  # fmt: skip
    w_s = rec("RING.W_soil", "10.1", "Remblai sur le radier annulaire",
              "W_s = gamma_s * (A - n * pi * D^2 / 4) * (d_f - t)",
              {"gamma_s": gs, "A": a, "n": n, "D": dcol, "d_f": depth, "t": t},
              lambda gamma_s, A, n, D, d_f, t: gamma_s * max(A - n * PI * D**2 / 4, 0) * (d_f - t),
              "kN")  # fmt: skip
    worst = None
    for c, nn, mm, smax, smin, ok in rows:
        pid, tag = f"RING.{c.name}.{c.case}", f"{c.name} {c.case}"
        v = {"N": nn, "A": a, "M": mm, "W": wm}
        rec(f"{pid}.N", "10.2", f"Charge verticale sur le sol ({tag})",
            "N = N_sb + f_G * (W_r + W_s)", {"N_sb": c.N_shaft_base_kn, "f_G": factors[c.name],
                                            "W_r": w_r, "W_s": w_s},
            lambda N_sb, f_G, W_r, W_s: N_sb + f_G * (W_r + W_s), "kN")  # fmt: skip
        s1 = rec(f"{pid}.s_max", "10.2", f"Contrainte maximale ({tag})", "s_max = N / A + M / W", v,
                 lambda N, A, M, W: N / A + M / W, "kPa", note="M = M_sb + V t (foundation underside)")  # fmt: skip
        s2 = rec(f"{pid}.s_min", "10.2", f"Contrainte minimale ({tag})", "s_min = N / A - M / W", v,
                 lambda N, A, M, W: N / A - M / W, "kPa")  # fmt: skip
        allowed = fc["uplift_allowed"][c.type]
        s_ref = s1 if (s2 < 0 and allowed) else (3 * s1 + s2) / 4
        q = fc["q_factor"][c.type] * q_adm
        rec.check(f"{pid}.check_pressure", "10.2", f"Contrainte sous le radier annulaire ({tag})",
                  "s_ref <= q", s_ref, q, "kPa", "s_ref", "q",
                  note="s_ref = s_max (partial uplift accepted)" if (s2 < 0 and allowed)
                  else "s_ref = (3 s_max + s_min) / 4")  # fmt: skip
        if not allowed:
            rec.check(f"{pid}.check_uplift", "10.2", f"Pas de soulèvement du radier ({tag})",
                      "s_min >= 0", s2, 0.0, "kPa", "s_min", "0", sense=">=")  # fmt: skip
        if c.type == "ELU" and (worst is None or s1 > worst[1]):
            worst = (c, s1, s2)
    up_ok, up_n, up_text = _uplift(rec, st, factors, (w_r + w_s) / n, cf["fs_uplift"],
                                   "part du radier")  # fmt: skip
    _stability(rec, loads, factors, w_s, r + w / 2, fc)
    # 9.6 steel: ring on n supports (longitudinal) + transverse cantilever ------------------
    sec = "9.6"
    c_f = cx.rc["cover"]["foundation_m"]
    assert worst is not None
    cw, s1, s2 = worst
    p_u = rec("RING.p_u", sec, f"Pression nette ascendante, ELU ({cw.name} {cw.case})",
              "p = (3 * s_max + s_min) / 4 - k_G * gamma_c * t - k_G * gamma_s * (d_f - t)",
              {"s_max": s1, "s_min": s2, "k_G": cx.kG, "gamma_c": gc, "t": t, "gamma_s": gs, "d_f": depth},
              lambda s_max, s_min, k_G, gamma_c, t, gamma_s, d_f:
                  max((3 * s_max + s_min) / 4 - k_G * (gamma_c * t + gamma_s * (d_f - t)), 0.0),
              "kPa")  # fmt: skip
    phi = PI / n
    m_sup = rec("RING.M_sup", sec, "Moment sur appui (poteau) du radier annulaire, ELU",
                "M = p * w * r^2 * (1 - phi * cot(phi))", {"p": p_u, "w": w, "r": r, "phi": phi},
                lambda p, w, r, phi: p * w * r**2 * (1 - phi / math.tan(phi)), "kNm",
                "Roark, circular ring on n equally spaced supports", note="phi = pi / n")  # fmt: skip
    m_span = rec("RING.M_span", sec, "Moment en travée du radier annulaire, ELU",
                 "M = p * w * r^2 * (phi / sin(phi) - 1)", {"p": p_u, "w": w, "r": r, "phi": phi},
                 lambda p, w, r, phi: p * w * r**2 * (phi / math.sin(phi) - 1), "kNm",
                 "Roark, circular ring on n equally spaced supports")  # fmt: skip
    m_ser = max(m_sup, m_span) / cx.kG  # ELS ~ ELU / k_G (one load family: soil pressure)
    as_l, as_lmin, ok_l = _rect_bending(rec, cx, "RING.long", sec, max(m_sup, m_span) / w,
                                        m_ser / w, t, c_f, cx.sigma_s_fp)  # fmt: skip
    a_over = max((w - dcol) / 2, 0.0)
    m_tr = rec("RING.M_trans", sec, "Moment transversal (console), ELU", "M = p * a^2 / 2",
               {"p": p_u, "a": a_over}, lambda p, a: p * a**2 / 2, "kNm/m",
               note="a = (w - D) / 2 overhang beside the column line")  # fmt: skip
    trans = _rect_element(rec, cx, "radier annulaire (transversal)", "RING.trans", sec, m_tr,
                          m_tr / cx.kG, t, c_f, cx.sigma_s_fp, a, 1, f"Mu = {m_tr:.1f} kNm/m",
                          "ring_raft")  # fmt: skip
    bars_l = choose_bars(as_l, 1, cx.rc)
    a_prov = rec("RING.long.As_prov", sec, f"Acier longitudinal du radier annulaire ({bars_l.label})",
                 "As_prov = n * pi * phi^2 / 4", {"n": int(bars_l.count), "phi": bars_l.bar_mm / 1000},
                 lambda n, phi: n * PI * phi**2 / 4, "m2/m", note="per metre of width, each face")  # fmt: skip
    long = ElementDesign(element="radier annulaire (longitudinal, 2 faces)",
                         force=f"Mu = {max(m_sup, m_span):.1f} kNm", As_req_m2=as_l,
                         As_min_m2=as_lmin, bars=bars_l, checks_ok=ok_l and bars_l.fits,
                         steel_kg=a_prov * w * 2 * PI * r * 2 * cx.rho_s, part="ring_raft",
                         step="M6.RING.long")  # fmt: skip
    steel = [long, trans]
    kg = sum(s.steel_kg for s in steel)
    all_ok = converged and up_ok and all(s.checks_ok for s in steel)
    return ColumnsFoundationResult(
        raft_d_m=w, raft_thickness_m=t, iterations=iterations, converged=converged, rows=[],
        W_raft_kn=w_r, W_soil_kn=w_s, steel=steel, punching_ok=True, steel_kg=kg, all_ok=all_ok,
        foundation_type="ring_raft", governing_rows=[], W_soil_each_kn=w_s / n,
        uplift_N_kn=up_n, uplift_ok=up_ok, uplift_text=up_text, tie_force_kn=None,
    ), rec.steps  # fmt: skip
