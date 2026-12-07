"""M6 of a ground / semi-buried circular tank (spec_M12 §1.2). PROTOTYPE, not for construction.

Called by the design loop in place of m6_foundation.run. Steps under M6.
- Soil: `m6_foundation.soil_checks` as it is (raft diameter iterations, sigma 3/4 or sigma max,
  eccentricity, overturning, sliding). The wall is the "support" of the tank on the raft
  (GroundGeometry: shaft_d_ext = D_ext), so the backfill over the raft overhang is counted.
- Raft = floor of the tank, rigid on the soil: uniform soil pressure s_34 of the governing
  combination, net upward load p_in = s_34 - k_G gamma_c t_r - k_Wa gamma_w Hw (FULL) inside the
  wall, p_out = s_34 - k_G (gamma_c t_r + gamma_s d_b) on the overhang; circular plate on a ring
  support at the wall mean radius (`m5.plate_on_ring`, same model as the M6 raft on the shaft),
  water-retaining steel stress on both faces, shear at the wall (`_tau`). The line load of a
  partition wall (2 cells) is not in the plate model (its weight is in N).
- Uplift (flotation), tank EMPTY with groundwater: U = gamma_w A h_sub,
  FS = G / U >= fs_uplift (ground_tank.yaml), G = tank + raft (+ backfill on the overhang).
- Settlement indication (no check): s = k q Dr (1 - nu^2) / E (rigid circular plate).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m2_geometry import GroundGeometry
from hydra_etudes.m3_loads import LoadsResult
from hydra_etudes.m5_rc_design import _Ctx, _rect_element, _tau, plate_on_ring
from hydra_etudes.m6_foundation import FoundationResult, soil_checks
from hydra_etudes.trace import CalcStep, Recorder

PI = math.pi
SEC_RAFT, SEC_UPLIFT = "9.6", "10.5"


class GroundFoundationResult(FoundationResult):
    """FoundationResult of a ground tank (punching: not applicable, line support of the wall)."""

    h_sub_m: float  # groundwater above the raft underside
    uplift_kn: float
    G_stab_kn: float
    uplift_fs: float | None  # None = no groundwater above the raft underside
    uplift_ok: bool
    settlement_m: float


def uplift_force(gamma_w: float, raft_radius_m: float, submerged_depth_m: float) -> float:
    """Uplift (flotation) force on the raft: U = gamma_w pi r^2 h_sub [kN]."""
    return gamma_w * PI * raft_radius_m**2 * max(submerged_depth_m, 0.0)


def uplift_ok(g_kn: float, u_kn: float, fs_min: float) -> tuple[float, bool]:
    """FS = G / U and FS >= fs_min (spec_M12 §1.2). No uplift (U = 0): (inf, True)."""
    if u_kn <= 0:
        return math.inf, True
    fs = g_kn / u_kn
    return fs, fs >= fs_min


def run(
    geom: GroundGeometry,
    loads: LoadsResult,
    q_adm_kpa: float,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[GroundFoundationResult, list[CalcStep]]:
    cfgs = cfgs or {}

    def cfg(name: str) -> Mapping[str, Any]:
        return cfgs.get(name) or load_config(name)

    fc, mat, gcfg = cfg("foundation"), cfg("materials"), cfg("ground_tank")
    factors = {c["name"]: c["G"] for c in cfg("combinations")["combinations"]}
    gc, gs = mat["concrete"]["unit_weight_kn_m3"], fc["soil_unit_weight_kn_m3"]
    t_r = geom.raft_thickness_m
    rec = Recorder("M6", "spec_M6 / spec_M12 §1.2")
    dr, rows, iterations, converged, w_raft, w_soil = soil_checks(
        rec, geom, loads, q_adm_kpa, fc, factors, gc, gs
    )

    # 9.6 Raft = floor of the tank, plate on the wall (ring support) -------------------
    cx = _Ctx(cfgs)
    sec = SEC_RAFT
    h_soil = geom.raft_depth_m - t_r
    gu = max((r for r in rows if r.type == "ELU"), key=lambda r: r.sigma_34_kpa)
    gs_ = max((r for r in rows if r.type == "ELS"), key=lambda r: r.sigma_34_kpa)
    b = rec("RAFT.b", sec, "Rayon d'appui du radier (rayon moyen du voile)",
            "b = (D_ext + D) / 4", {"D_ext": geom.D_ext_m, "D": geom.D_m},
            lambda D_ext, D: (D_ext + D) / 4, "m")  # fmt: skip
    loads_by_tag = {}
    for tag, row, k_g, k_w in (("u", gu, cx.kG, cx.kWa), ("ser", gs_, 1.0, 1.0)):
        lbl = "ELU" if tag == "u" else "ELS"
        hw = geom.Hw_m if row.case == "FULL" else 0.0
        p_in = rec(f"RAFT.p_in_{tag}", sec,
                   f"Pression nette vers le haut sous la cuve, {lbl} ({row.combination} {row.case})",
                   "p_in = s_34 - k_G * gamma_c * t_r - k_W * gamma_w * h_w",
                   {"s_34": row.sigma_34_kpa, "k_G": k_g, "gamma_c": gc, "t_r": t_r, "k_W": k_w,
                    "gamma_w": cx.gw, "h_w": hw},
                   lambda s_34, k_G, gamma_c, t_r, k_W, gamma_w, h_w: (
                       s_34 - k_G * gamma_c * t_r - k_W * gamma_w * h_w),
                   "kPa", note="rigid raft, uniform s_34; the water stands on the raft")  # fmt: skip
        p_out = rec(f"RAFT.p_out_{tag}", sec,
                    f"Pression nette vers le haut sur le débord, {lbl}",
                    "p_out = s_34 - k_G * (gamma_c * t_r + gamma_s * h_s)",
                    {"s_34": row.sigma_34_kpa, "k_G": k_g, "gamma_c": gc, "t_r": t_r,
                     "gamma_s": gs, "h_s": h_soil},
                    lambda s_34, k_G, gamma_c, t_r, gamma_s, h_s: (
                        s_34 - k_G * (gamma_c * t_r + gamma_s * h_s)),
                    "kPa")  # fmt: skip
        loads_by_tag[tag] = (p_in, p_out, 0.0)
    f = plate_on_ring(rec, cx, "RAFT", sec, "radier", loads_by_tag["u"], loads_by_tag["ser"],
                      dr / 2, b, cx.rc["plate"]["raft_support"])  # fmt: skip
    c_f = cx.rc["cover"]["foundation_m"]
    area = PI * dr**2 / 4
    # upward load: far face = top face (positive M), load face = bottom face (hogging);
    # the top face holds the water: steel stress of the water-retaining elements on both faces
    steel = [
        _rect_element(rec, cx, "raft (bottom face)", "RAFT.bot", sec, f.M_sup_u, f.M_sup_s, t_r,
                      c_f, cx.sigma_s_w, area, 2, f"Mu = {f.M_sup_u:.1f} kNm/m", "raft"),
        _rect_element(rec, cx, "raft (top face)", "RAFT.top", sec, f.M_span_u, f.M_span_s, t_r,
                      c_f, cx.sigma_s_w, area, 2, f"Mu = {f.M_span_u:.1f} kNm/m", "raft"),
    ]  # fmt: skip
    tau_ok = _tau(rec, cx, "RAFT", sec, "radier au droit du voile", f.V_u, t_r - c_f, "slab")
    steel = [s.model_copy(update={"checks_ok": s.checks_ok and tau_ok}) for s in steel]
    rec.info("PUNCH.none", sec, "Poinçonnement",
             "sans objet: le voile est un appui linéaire continu (cisaillement vérifié au droit du voile)")  # fmt: skip

    # 10.5 Uplift (flotation), tank empty ------------------------------------------------
    src = "ground_tank.yaml"
    h_sub = rec("UPLIFT.h_sub", SEC_UPLIFT, "Hauteur immergée du radier (nappe au-dessus de la sous-face)",
                "h_sub = max(d_f - d_w, 0)",
                {"d_f": geom.raft_depth_m, "d_w": geom.groundwater_depth_m},
                lambda d_f, d_w: max(d_f - d_w, 0.0), "m",
                f"{src} groundwater_depth_m")  # fmt: skip
    w_s_up = w_soil if gcfg["uplift_count_backfill"] else 0.0
    g_stab = rec("UPLIFT.G", SEC_UPLIFT, "Poids stabilisant, réservoir vide",
                 "G = G_c + W_r + W_s", {"G_c": loads.takedown.G_container_kn, "W_r": w_raft,
                                         "W_s": w_s_up},
                 lambda G_c, W_r, W_s: G_c + W_r + W_s, "kN",
                 note=f"W_s = remblai sur le débord ({src} uplift_count_backfill = "
                 f"{gcfg['uplift_count_backfill']})")  # fmt: skip
    fs_min = gcfg["fs_uplift"]
    if h_sub <= 0:
        rec.info("UPLIFT.none", SEC_UPLIFT, "Soulèvement (flottaison)",
                 "nappe sous la sous-face du radier: pas de sous-pression")  # fmt: skip
        u, fs, up_ok = 0.0, None, True
    else:
        u = rec("UPLIFT.U", SEC_UPLIFT, "Sous-pression sur le radier (flottaison)",
                "U = gamma_w * pi * Dr^2 / 4 * h_sub", {"gamma_w": cx.gw, "Dr": dr, "h_sub": h_sub},
                lambda gamma_w, Dr, h_sub: uplift_force(gamma_w, Dr / 2, h_sub), "kN",
                "spec_M12 §1.2")  # fmt: skip
        fs = rec("UPLIFT.FS", SEC_UPLIFT, "Coefficient de sécurité au soulèvement",
                 "FS = G / U", {"G": g_stab, "U": u}, lambda G, U: uplift_ok(G, U, fs_min)[0],
                 "-", "spec_M12 §1.2")  # fmt: skip
        up_ok = rec.check("UPLIFT.check", SEC_UPLIFT, "Soulèvement (flottaison), réservoir vide",
                          "FS >= FS_min", fs, fs_min, "-", "FS", "FS_min", sense=">=",
                          reference=f"spec_M12 §1.2, {src} fs_uplift")  # fmt: skip

    # Settlement indication (no check) ------------------------------------------------
    st = gcfg["settlement"]
    q_m = rec("SETTLE.q", "10.6", f"Pression moyenne sous le radier, ELS ({gs_.combination} {gs_.case})",
              "q = N / (pi * Dr^2 / 4)", {"N": gs_.N_kn, "Dr": dr},
              lambda N, Dr: N / (PI * Dr**2 / 4), "kPa")  # fmt: skip
    s_m = rec("SETTLE.s", "10.6", "Tassement indicatif (plaque circulaire rigide, sol élastique)",
              "s = k * q * Dr * (1 - nu^2) / E", {"k": st["k_rigid"], "q": q_m, "Dr": dr,
                                                   "nu": st["nu_soil"], "E": st["E_soil_kpa"]},
              lambda k, q, Dr, nu, E: k * q * Dr * (1 - nu**2) / E, "m",
              f"{src} settlement (DEMO)",
              note="indication only, no check: modulus to confirm by a soil investigation")  # fmt: skip
    kg = sum(s.steel_kg for s in steel)
    all_ok = converged and tau_ok and up_ok and all(s.checks_ok for s in steel)
    return GroundFoundationResult(
        raft_d_m=dr,
        raft_thickness_m=t_r,
        iterations=iterations,
        converged=converged,
        rows=rows,
        W_raft_kn=w_raft,
        W_soil_kn=w_soil,
        steel=steel,
        punching_ok=True,
        steel_kg=kg,
        all_ok=all_ok,
        h_sub_m=h_sub,
        uplift_kn=u,
        G_stab_kn=g_stab,
        uplift_fs=fs,
        uplift_ok=up_ok,
        settlement_m=s_m,
    ), rec.steps
