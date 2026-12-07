"""M5 of a ground / semi-buried circular tank (spec_M12 §1.2). PROTOTYPE, not for construction.

Called by the design loop in place of m5_rc_design.run (no shaft, no bottom slab: the raft is the
floor, designed in ground_foundation). Steps under M5. Reuses the M5 pieces:
- roof and top ring beam: `m5._roof`, `m5._ring` (as for the elevated tank);
- wall: `m5._wall` (hoop bands T = gamma_w h R from M3, base moment and shear from the shell
  tables of rc_design.yaml), the tables scaled by the factors of the base fixity
  (ground_tank.yaml fixity_factors: fixed 1, pinned, sliding 0);
- backfill on the outside, tank EMPTY (semi-buried): earth at rest K0 (+ groundwater), taken as a
  triangular load gamma_eq = p_base / H_e on the backfill height H_e, base moment and shear with
  the same shell tables (x = H_e^2 / (D e)), hoop compression N = p_base R_ext <= sigma_bc;
- partition wall (2 cells): cantilever on the raft, one cell full, the other empty,
  M = gamma_w Hw^3 / 6, V = gamma_w Hw^2 / 2;
- sections: `_rect_element` (1 m strip, BAEL), `_tau`.
When full, the backfill is not deducted from the hoop tension (conservative).
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from typing import Any

from hydra_etudes import m3_loads as m3
from hydra_etudes import m5_rc_design as m5
from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import GroundGeometry
from hydra_etudes.m3_loads import LoadsResult
from hydra_etudes.m5_rc_design import ElementDesign, RCResult, _Ctx, _rect_element, _tau
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
SEC_EARTH, SEC_PART = "9.3.3", "9.3.4"


def hoop_base(
    gamma_w: float, hw: float, r_int: float, sigma_s_mpa: float
) -> tuple[dict[str, float], list[CalcStep]]:
    """Hoop tension at the wall base (M3 hoop bands, lower edge of band 1: T = gamma_w Hw R) and
    its ELS steel As = T / sigma_s (m5 hoop_steel). ref_08 ground_tank_hoop."""
    rec = Recorder("M12", "spec_M12 §1.2")
    band_h = load_config("loads")["hoop_band_height_m"]
    hoop = m3.hoop_bands(gamma_w, hw, r_int, band_h, "bottom_edge", rec)
    t = hoop.bands[0].T_kn_per_m
    a_s = rec("GRD.As_hoop", "9.3.1", "Acier de cerce en pied de voile, ELS",
              "As = T / sigma_s", {"T": t, "sigma_s": sigma_s_mpa},
              lambda T, sigma_s: m5.hoop_steel(T, sigma_s) * 1e4, "cm2/m",
              "BAEL 91 A.4.5 / Fascicule 74 (m5 hoop_steel)")  # fmt: skip
    return {"T_base_kN_per_m": t, "As_cm2_per_m": a_s}, rec.steps


def fixity_rc(rc: Mapping[str, Any], factors: Mapping[str, float]) -> dict[str, Any]:
    """rc_design.yaml with the wall base shell tables scaled by the fixity factors."""
    out = copy.deepcopy(dict(rc))
    wb = out["wall_base_moment"]
    wb["table"] = [{**r, "coef": r["coef"] * factors["moment"]} for r in wb["table"]]
    wb["shear_table"] = [{**r, "coef": r["coef"] * factors["shear"]} for r in wb["shear_table"]]
    wb["simplified_k"] = wb["simplified_k"] * factors["moment"]
    return out


def design(
    geom: GroundGeometry,
    loads: LoadsResult,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[RCResult, list[CalcStep]]:
    cfgs = cfgs or {}

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    gcfg, fcfg = cfg("ground_tank"), cfg("foundation")
    cx = _Ctx(cfgs)
    fix = gcfg["fixity_factors"][geom.base_fixity]
    cx_w = _Ctx({**cfgs, "rc_design": fixity_rc(cx.rc, fix)})
    rec = Recorder("M5", "spec_M5 / spec_M12 §1.2")
    roof, t_ser, t_u, v_roof = m5._roof(rec, cx, geom)
    elements: list[ElementDesign] = list(roof)
    rt = geom.element("top_ring_beam").dims
    elements.append(
        m5._ring(rec, cx, "top ring beam", "RING.top", t_ser, t_u, rt["b"], rt["h"],
                 geom.R_int_m + rt["b"] / 2,
                 "flat roof: no thrust (minimum steel)" if geom.roof_type == "flat" else "dome thrust",
                 v_u=v_roof)  # fmt: skip
    )
    rec.info("WALL.fixity", "9.3.2", "Liaison voile-radier (coefficients de coque)",
             f"{geom.base_fixity}: moment x {fix['moment']}, effort tranchant x {fix['shear']} "
             "(tables de rc_design.yaml wall_base_moment, encastrement)",
             "ground_tank.yaml fixity_factors")  # fmt: skip
    wall, bands, _v0 = m5._wall(rec, cx_w, geom, loads)
    elements += wall
    elements += _backfill(rec, cx_w, geom, gcfg, fcfg)
    if geom.n_cells == 2:
        elements += _partition(rec, cx, geom)
    kgs = {f"W{i + 1}": e.steel_kg for i, e in enumerate(elements)}
    total = rec("STEEL.total", "9.5.5", "Poids total d'acier (réservoir au sol, hors radier)",
                "W = " + " + ".join(kgs), kgs, lambda **w: sum(w.values()), "kg",
                note="; ".join(f"{k} = {e.element}" for k, e in zip(kgs, elements, strict=True)))  # fmt: skip
    return RCResult(
        elements=elements,
        steel_total_kg=total,
        wall_bands=bands,
        shaft_As_total_m2=0.0,
        all_ok=all(e.checks_ok for e in elements),
    ), rec.steps


def _backfill(
    rec: Recorder,
    cx: _Ctx,
    geom: GroundGeometry,
    gcfg: Mapping[str, Any],
    fcfg: Mapping[str, Any],
) -> list[ElementDesign]:
    """Earth at rest (+ groundwater) on the outer face, tank EMPTY (note 9.3.3)."""
    sec, pid = SEC_EARTH, "WALL.EARTH"
    h_e = geom.buried_depth_m
    if h_e <= 0:
        rec.info(f"{pid}.none", sec, "Poussée des terres sur le voile",
                 "réservoir posé au sol: pas de remblai contre le voile")  # fmt: skip
        return []
    ref = "spec_M12 §1.2 (terres au repos, K0 de ground_tank.yaml)"
    h_w = rec(f"{pid}.h_w", sec, "Hauteur de nappe contre le voile (au-dessus du radier)",
              "h_w = min(max(H_e - d_w, 0), H_e)", {"H_e": h_e, "d_w": geom.groundwater_depth_m},
              lambda H_e, d_w: min(max(H_e - d_w, 0.0), H_e), "m")  # fmt: skip
    p_b = rec(f"{pid}.p_base", sec, "Pression des terres et de la nappe en pied de voile (réservoir vide)",
              "p = K0 * (gamma_s * (H_e - h_w) + (gamma_sat - gamma_w) * h_w) + gamma_w * h_w",
              {"K0": gcfg["K0"], "gamma_s": fcfg["soil_unit_weight_kn_m3"], "H_e": h_e, "h_w": h_w,
               "gamma_sat": gcfg["soil_saturated_unit_weight_kn_m3"], "gamma_w": cx.gw},
              lambda K0, gamma_s, H_e, h_w, gamma_sat, gamma_w: (
                  K0 * (gamma_s * (H_e - h_w) + (gamma_sat - gamma_w) * h_w) + gamma_w * h_w),
              "kPa", ref)  # fmt: skip
    g_eq = rec(f"{pid}.gamma_eq", sec, "Poids volumique équivalent (charge triangulaire)",
               "gamma_eq = p / H_e", {"p": p_b, "H_e": h_e}, lambda p, H_e: p / H_e, "kN/m3",
               note="same base pressure as a triangular load over H_e")  # fmt: skip
    e = geom.e_wall_m
    x = rec(f"{pid}.h2de", sec, "Paramètre de coque (hauteur de remblai)", "x = H_e^2 / (D * e)",
            {"H_e": h_e, "D": geom.D_m, "e": e}, lambda H_e, D, e: H_e**2 / (D * e), "-")  # fmt: skip
    k_m = rec(f"{pid}.coef", sec, "Coefficient de moment en pied (tables de coque x fixité)",
              "k = table(x)", {"x": x}, lambda x: m5.wall_base_coefficient(x, cx.rc), "-",
              "rc_design.yaml wall_base_moment.table x ground_tank.yaml fixity_factors (DEMO)")  # fmt: skip
    m_s = rec(f"{pid}.Mser", sec, "Moment en pied de voile dû au remblai, ELS",
              "M = k * gamma_eq * H_e^3", {"k": k_m, "gamma_eq": g_eq, "H_e": h_e},
              lambda k, gamma_eq, H_e: k * gamma_eq * H_e**3, "kNm/m",
              note="tension on the outer face (opposite to the water case)")  # fmt: skip
    m_u = rec(f"{pid}.Mu", sec, "Moment en pied de voile dû au remblai, ELU",
              "Mu = k_G * M", {"k_G": cx.kG, "M": m_s}, lambda k_G, M: k_G * M, "kNm/m",
              note="earth pressure = permanent action (factor G of the ELU combination)")  # fmt: skip
    d_mean = geom.D_m + e
    des = _rect_element(rec, cx, "wall vertical (base, backfill side)", pid, sec, m_u, m_s, e,
                        cx.rc["cover"]["water_m"], cx.sigma_s_w, PI * d_mean * h_e, 1,
                        f"Mu = {m_u:.1f} kNm/m", "wall")  # fmt: skip
    k_v = rec(f"{pid}.coefV", sec, "Coefficient d'effort tranchant en pied (tables x fixité)",
              "k_V = shear_table(x)", {"x": x},
              lambda x: m5.wall_base_coefficient(x, cx.rc, "shear_table"), "-",
              "rc_design.yaml wall_base_moment.shear_table x fixity (DEMO)")  # fmt: skip
    v_s = rec(f"{pid}.V0", sec, "Effort tranchant en pied dû au remblai, ELS",
              "V0 = k_V * gamma_eq * H_e^2", {"k_V": k_v, "gamma_eq": g_eq, "H_e": h_e},
              lambda k_V, gamma_eq, H_e: k_V * gamma_eq * H_e**2, "kN/m")  # fmt: skip
    v_u = rec(f"{pid}.Vu", sec, "Effort tranchant en pied dû au remblai, ELU",
              "Vu = k_G * V0", {"k_G": cx.kG, "V0": v_s}, lambda k_G, V0: k_G * V0, "kN/m")  # fmt: skip
    ok_t = _tau(rec, cx, pid, sec, "wall base (backfill)", v_u, e - cx.rc["cover"]["water_m"],
                "slab")  # fmt: skip
    n_c = rec(f"{pid}.N_hoop", sec, "Compression annulaire due au remblai (réservoir vide), ELS",
              "N = p * R_ext", {"p": p_b, "R_ext": geom.D_ext_m / 2}, lambda p, R_ext: p * R_ext,
              "kN/m")  # fmt: skip
    s_c = rec(f"{pid}.sigma_hoop", sec, "Contrainte de compression annulaire du voile",
              "sigma = N / e", {"N": n_c, "e": e}, lambda N, e: N / e, "kPa")  # fmt: skip
    ok_c = rec.check(f"{pid}.check_hoop", sec, "Compression annulaire du voile (remblai), ELS",
                     "sigma <= sigma_bc_lim", s_c, cx.sigma_bc, "kPa", "sigma", "sigma_bc_lim",
                     reference="BAEL 91 A.4.5,2")  # fmt: skip
    return [des.model_copy(update={"checks_ok": des.checks_ok and ok_t and ok_c})]


def _partition(rec: Recorder, cx: _Ctx, geom: GroundGeometry) -> list[ElementDesign]:
    """Partition wall between 2 cells: cantilever on the raft, one cell full (note 9.3.4)."""
    sec, pid = SEC_PART, "PART"
    hw, e = geom.Hw_m, geom.element("partition").dims["e"]
    m_s = rec(f"{pid}.Mser", sec, "Moment en pied du voile de séparation (une cuve pleine), ELS",
              "M = gamma_w * Hw^3 / 6", {"gamma_w": cx.gw, "Hw": hw},
              lambda gamma_w, Hw: gamma_w * Hw**3 / 6, "kNm/m",
              note="cantilever fixed in the raft, triangular water load, other cell empty")  # fmt: skip
    m_u = rec(f"{pid}.Mu", sec, "Moment en pied du voile de séparation, ELU", "Mu = k_Wa * M",
              {"k_Wa": cx.kWa, "M": m_s}, lambda k_Wa, M: k_Wa * M, "kNm/m")  # fmt: skip
    area = geom.element("partition").dims["L"] * geom.Hp_m
    des = _rect_element(rec, cx, "partition wall (base)", pid, sec, m_u, m_s, e,
                        cx.rc["cover"]["water_m"], cx.sigma_s_w, area, 2,
                        f"Mu = {m_u:.1f} kNm/m", "partition")  # fmt: skip
    v_u = rec(f"{pid}.Vu", sec, "Effort tranchant en pied du voile de séparation, ELU",
              "Vu = k_Wa * gamma_w * Hw^2 / 2", {"k_Wa": cx.kWa, "gamma_w": cx.gw, "Hw": hw},
              lambda k_Wa, gamma_w, Hw: k_Wa * gamma_w * Hw**2 / 2, "kN/m")  # fmt: skip
    ok_t = _tau(rec, cx, pid, sec, "partition wall base", v_u, e - cx.rc["cover"]["water_m"],
                "slab")  # fmt: skip
    return [des.model_copy(update={"checks_ok": des.checks_ok and ok_t})]
