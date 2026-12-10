"""Roof slab and raft of the rectangular tank (plan phase 3b). PROTOTYPE, not for construction.

`design_slabs(res, cover_m)` -> (SlabResult, steps M12.RSLAB.*), after `tank.design`.
- Roof: one cell panel a = L_cell x B, plate FEM with the edges of rect_tank.yaml `edges.roof`,
  loads G = gamma_c t_c + gamma_s h_c (earth cover) and Q = roof live load, or the cover
  surcharge when the roof is covered; bottom steel in both directions (ELU k_G G + k_Q Q).
- Raft: same panel under the upward soil pressure of the empty tank,
  p = (W_walls + W_roof + W_cover) / A_r (rigid raft; the water of a full tank goes straight to
  the soil and does not bend the raft); top steel in span, bottom steel at the walls.
- Bearing: q = (W_concrete + W_cover + W_water) / A_r <= q_adm (tank full, ELS).
- Uplift (empty tank, groundwater above the raft underside): FS = (W_concrete + W_cover) / U,
  U = gamma_w A_r h_sub >= fs_uplift.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m5_rc_design import ElementDesign, _Ctx, _rect_bending, choose_bars
from hydra_etudes.trace import CalcStep, Recorder

from .plates import PlateProblem, get_solver
from .tank import RectTankResult

SEC = "9.7"
REF = "reservoir plan phase 3b (rect_tank.yaml slabs, DEMO)"


class SlabResult(BaseModel):
    cover_m: float
    roof_g_kpa: float
    roof_q_kpa: float
    raft_p_kpa: float
    q_bearing_kpa: float
    fs_uplift: float | None
    elements: list[ElementDesign]
    steel_kg: float
    all_ok: bool


def design_slabs(
    res: RectTankResult,
    cover_m: float = 0.0,
    *,
    raft_depth_m: float | None = None,
    groundwater_depth_m: float | None = None,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[SlabResult, list[CalcStep]]:
    """`raft_depth_m` / `groundwater_depth_m`: below the natural ground (default: the tank input;
    a buried tank gives them from the ground, its walls from their top)."""
    cfgs = cfgs or {}
    rc_cfg = cfgs.get("rect_tank") or load_config("rect_tank")
    sc, soil = rc_cfg["slabs"], rc_cfg["soil"]
    x = res.inp
    cx = _Ctx(cfgs)
    rec = Recorder("M12", REF)
    solver = get_solver(rc_cfg["solver"], rc_cfg)
    n = x.n_cells
    a = (x.L_m - (n - 1) * x.e_partition_m) / n
    b = x.B_m
    common = {
        "E_kpa": cx.m.Eij_mpa * 1000.0,
        "nu": rc_cfg["plate_nu"],
        "mesh_size_m": rc_cfg["mesh"]["size_m"],
        "min_divisions": rc_cfg["mesh"]["min_divisions"],
        "max_divisions": rc_cfg["mesh"]["max_divisions"],
    }

    def unit_plate(edge: str, t: float):  # moments of the panel under 1 kPa (linear plate)
        e = {"base": edge, "right": edge, "top": edge, "left": edge}
        return solver.solve(
            PlateProblem(a_m=a, b_m=b, t_m=t, pressure=((0.0, 1.0), (b, 1.0)), **e, **common)
        )

    # Loads ---------------------------------------------------------------------------------
    g_roof = rec(
        "RSLAB.ROOF.g",
        SEC,
        "Charge permanente de la couverture",
        "g = gamma_c * t_c + gamma_s * h_c",
        {
            "gamma_c": cx.gc,
            "t_c": x.roof_thickness_m,
            "gamma_s": soil["unit_weight_kn_m3"],
            "h_c": cover_m,
        },
        lambda gamma_c, t_c, gamma_s, h_c: gamma_c * t_c + gamma_s * h_c,
        "kPa",
    )
    q_roof = rec(
        "RSLAB.ROOF.q",
        SEC,
        "Charge d'exploitation de la couverture",
        "q = q_terre si h_c > 0, sinon q_toit",
        {"h_c": cover_m, "q_terre": sc["cover_surcharge_kpa"], "q_toit": sc["roof_live_kpa"]},
        lambda h_c, q_terre, q_toit: q_terre if h_c > 0 else q_toit,
        "kPa",
        REF,
    )

    lx, ly = x.L_m + 2 * x.e_wall_m, x.B_m + 2 * x.e_wall_m
    ov = rc_cfg["defaults"].get("raft_overhang_m", 0.0)
    a_r = rec(
        "RSLAB.A_r",
        SEC,
        "Surface du radier",
        "A_r = (Lx + 2 ov) * (Ly + 2 ov)",
        {"Lx": lx, "Ly": ly, "ov": ov},
        lambda Lx, Ly, ov: (Lx + 2 * ov) * (Ly + 2 * ov),
        "m2",
    )
    w_walls = rec(
        "RSLAB.W_walls",
        SEC,
        "Poids des voiles et de la cloison",
        "W_v = gamma_c * (2 * (Lx + B) * e + (n - 1) * B * e_p) * H",
        {
            "gamma_c": cx.gc,
            "Lx": lx,
            "B": x.B_m,
            "e": x.e_wall_m,
            "n": n,
            "e_p": x.e_partition_m,
            "H": res.H_m,
        },
        lambda gamma_c, Lx, B, e, n, e_p, H: gamma_c * (2 * (Lx + B) * e + (n - 1) * B * e_p) * H,
        "kN",
    )
    w_roof = rec(
        "RSLAB.W_roof",
        SEC,
        "Poids de la couverture et des terres",
        "W_c = g * Lx * Ly",
        {"g": g_roof, "Lx": lx, "Ly": ly},
        lambda g, Lx, Ly: g * Lx * Ly,
        "kN",
    )
    w_raft = rec(
        "RSLAB.W_raft",
        SEC,
        "Poids du radier",
        "W_r = gamma_c * A_r * t_r",
        {"gamma_c": cx.gc, "A_r": a_r, "t_r": x.raft_thickness_m},
        lambda gamma_c, A_r, t_r: gamma_c * A_r * t_r,
        "kN",
    )
    p_raft = rec(
        "RSLAB.RAFT.p",
        SEC,
        "Réaction du sol qui fléchit le radier (réservoir vide)",
        "p = (W_v + W_c) / A_r",
        {"W_v": w_walls, "W_c": w_roof, "A_r": a_r},
        lambda W_v, W_c, A_r: (W_v + W_c) / A_r,
        "kPa",
    )

    # Plates and steel ------------------------------------------------------------------------
    edges = rc_cfg["edges"]
    cover_w, cover_f = cx.rc["cover"]["water_m"], cx.rc["cover"]["foundation_m"]
    elements: list[ElementDesign] = []
    slabs = [
        (
            "ROOF",
            "roof",
            edges["roof"],
            x.roof_thickness_m,
            g_roof,
            q_roof,
            (("span", "bottom", cover_w),)
            + ((("edge", "top", cover_w),) if edges["roof"] == "fixed" else ()),
        ),
        (
            "RAFT",
            "raft",
            edges["raft"],
            x.raft_thickness_m,
            p_raft,
            0.0,
            (("span", "top", cover_w),)
            + ((("edge", "bottom", cover_f),) if edges["raft"] == "fixed" else ()),
        ),
    ]
    for sid, part, edge, t, g, q, places in slabs:
        r = unit_plate(edge, t)
        for where, face, c in places:
            for d, key in (("x", "Mx"), ("y", "My")):
                k = (
                    f"{key}_span"
                    if where == "span"
                    else (f"{key}_edge" if key == "Mx" else "My_base")
                )
                m1 = abs(getattr(r, k))
                pid = f"RSLAB.{sid}.{where}_{d}"
                rec(
                    f"{pid}.m1",
                    SEC,
                    f"{part} : moment pour 1 kPa ({where}, direction {d})",
                    f"m1 = FEM plaque(a, b, t, appuis {edge}) sous p = 1 kPa",
                    {"a": a, "b": b, "t": t},
                    lambda m1=m1, **_: m1,
                    "kNm/m per kPa",
                    f"{r.solver} solver, {r.n_elements} éléments",
                )
                m_s = rec(
                    f"{pid}.Mser",
                    SEC,
                    f"{part} : moment ELS ({where}, {d})",
                    "Ms = m1 * (g + q)",
                    {"m1": m1, "g": g, "q": q},
                    lambda m1, g, q: m1 * (g + q),
                    "kNm/m",
                )
                m_u = rec(
                    f"{pid}.Mu",
                    SEC,
                    f"{part} : moment ELU ({where}, {d})",
                    "Mu = m1 * (k_G * g + k_Q * q)",
                    {"m1": m1, "k_G": cx.kG, "g": g, "k_Q": cx.kQ, "q": q},
                    lambda m1, k_G, g, k_Q, q: m1 * (k_G * g + k_Q * q),
                    "kNm/m",
                )
                as_req, as_min, ok = _rect_bending(rec, cx, pid, SEC, m_u, m_s, t, c, cx.sigma_s_w)
                bars = choose_bars(as_req, 1, cx.rc)
                area = (lx * ly) if part == "roof" else a_r
                elements.append(
                    ElementDesign(
                        element=f"rect {part} {where} {d} {face} face",
                        force=f"Mu = {m_u:.1f} kNm/m",
                        As_req_m2=as_req,
                        As_min_m2=as_min,
                        bars=bars,
                        checks_ok=ok and bars.fits,
                        steel_kg=bars.As_prov_m2
                        * area
                        * cx.rho_s
                        * (1.0 if where == "span" else sc["support_bar_share"]),
                        part=part,
                        step=f"M12.{pid}",
                    )
                )
    steel = rec(
        "RSLAB.steel",
        SEC,
        "Acier de la couverture et du radier",
        "W = somme (As * surface * rho_s), part de surface pour les chapeaux",
        {f"W{i + 1}": e.steel_kg for i, e in enumerate(elements)},
        lambda **w: sum(w.values()),
        "kg",
        REF,
    )

    # Bearing and uplift ----------------------------------------------------------------------
    w_water = rec(
        "RSLAB.W_water",
        SEC,
        "Poids de l'eau (réservoir plein)",
        "W_e = gamma_w * V",
        {"gamma_w": cx.gw, "V": res.volume_m3},
        lambda gamma_w, V: gamma_w * V,
        "kN",
    )
    q_b = rec(
        "RSLAB.q_full",
        SEC,
        "Contrainte sous le radier, réservoir plein (ELS)",
        "q = (W_v + W_c + W_r + W_e) / A_r",
        {"W_v": w_walls, "W_c": w_roof, "W_r": w_raft, "W_e": w_water, "A_r": a_r},
        lambda W_v, W_c, W_r, W_e, A_r: (W_v + W_c + W_r + W_e) / A_r,
        "kPa",
    )
    ok_b = rec.check(
        "RSLAB.BEARING",
        SEC,
        "Contrainte admissible du sol",
        "q <= q_adm",
        q_b,
        sc["q_adm_kpa"],
        "kPa",
        "q",
        "q_adm",
        reference="foundation.yaml (DEMO)",
    )
    fs = None
    ok_u = True
    d_r = x.buried_depth_m if raft_depth_m is None else raft_depth_m
    d_w = x.groundwater_depth_m if groundwater_depth_m is None else groundwater_depth_m
    if d_w is not None:
        h_sub = rec(
            "RSLAB.h_sub",
            SEC,
            "Hauteur immergée sous la nappe (sous-face du radier)",
            "h_sub = max(0, d_r + t_r - d_w)",
            {"d_r": d_r, "t_r": x.raft_thickness_m, "d_w": d_w},
            lambda d_r, t_r, d_w: max(0.0, d_r + t_r - d_w),
            "m",
        )
        if h_sub > 0:
            u = rec(
                "RSLAB.U",
                SEC,
                "Sous-pression",
                "U = gamma_w * A_r * h_sub",
                {"gamma_w": cx.gw, "A_r": a_r, "h_sub": h_sub},
                lambda gamma_w, A_r, h_sub: gamma_w * A_r * h_sub,
                "kN",
            )
            fs = rec(
                "RSLAB.FS_up",
                SEC,
                "Coefficient de sécurité au soulèvement (réservoir vide)",
                "FS = (W_v + W_c + W_r) / U",
                {"W_v": w_walls, "W_c": w_roof, "W_r": w_raft, "U": u},
                lambda W_v, W_c, W_r, U: (W_v + W_c + W_r) / U,
                "-",
            )
            ok_u = rec.check(
                "RSLAB.UPLIFT",
                SEC,
                "Stabilité au soulèvement",
                "FS >= FS_min",
                fs,
                sc["fs_uplift"],
                "-",
                "FS",
                "FS_min",
                sense=">=",
                reference="ground_tank.yaml fs_uplift (spec_M12 §1.2)",
            )
    all_ok = ok_b and ok_u and all(e.checks_ok for e in elements)
    return SlabResult(
        cover_m=cover_m,
        roof_g_kpa=g_roof,
        roof_q_kpa=q_roof,
        raft_p_kpa=p_raft,
        q_bearing_kpa=q_b,
        fs_uplift=fs,
        elements=elements,
        steel_kg=steel,
        all_ok=all_ok,
    ), rec.steps
