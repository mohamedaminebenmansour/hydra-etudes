"""Rectangular tank on a slope or on rock (reservoir plan R8). PROTOTYPE, not for construction.

The ground rises at beta along one axis (`slope_axis`, towards +x or +y); the buried depth d of
the raft top is given at the tank centre. With L_s the outer length along the slope:
  dz = L_s * tan(beta),  h_up = d + dz / 2,  g_down = d - dz / 2  (signed, from the raft top)
- walls: designed for the uphill wall (`uphill_input`: buried h_up, K0 of the sloping ground
  K0 (1 + sin beta), EN 1997-1 Annex C, beta <= phi), so every wall is on the safe side;
- sliding of the empty tank: H = P_up - k_d P_down (earth at rest + surcharge, per outer width),
  FS = mu W / H >= FS_min, mu = tan(k phi) on soil, rock friction on rock (lower when mixed);
- cut / fill: where the natural ground is below the raft underside (downhill edge), the raft
  stands on lean concrete (gros béton), never on fill: wedge volume 0.5 f^2 / tan(beta) * W;
- rock at depth r below the natural ground: excavation depth e varies linearly from the downhill
  to the uphill edge; the share of the raft on rock, the rock excavation volume, the pressure on
  rock and, on mixed founding, the tilt s / L_s of a rigid raft (rock settlement ~ 0);
- drain and gravel behind the uphill wall (slope > 0 or groundwater).
All coefficients: rect_tank.yaml `site` (DEMO).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, Recorder

from .tank import RectTankInput, RectTankResult, k0_jaky

SEC = "9.7"
REF = "reservoir plan R8 (rect_tank.yaml site, DEMO)"


class SiteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slope_deg: float = Field(default=0.0, ge=0, lt=45, description="Ground slope beta.")
    slope_axis: Literal["x", "y"] = "y"
    rock_depth_m: float | None = Field(
        default=None, ge=0, description="Rock below the natural ground at the tank centre."
    )


class SiteGeometry(BaseModel):
    L_s_m: float
    W_m: float
    dz_m: float
    h_up_m: float
    g_down_m: float


class SiteResult(BaseModel):
    site: SiteInput
    geometry: SiteGeometry
    founding: Literal["soil", "rock", "mixed"]
    rock_share: float
    fs_sliding: float | None
    lean_concrete_m3: float
    rock_excavation_m3: float
    excavation_m3: float
    drain_m: float
    drain_gravel_m3: float
    all_ok: bool


def outer(x: RectTankInput, axis: str) -> tuple[float, float]:
    """(outer length along the slope, outer width across it) of the walls."""
    lx, ly = x.L_m + 2 * x.e_wall_m, x.B_m + 2 * x.e_wall_m
    return (lx, ly) if axis == "x" else (ly, lx)


def geometry(x: RectTankInput, site: SiteInput) -> SiteGeometry:
    ls, w = outer(x, site.slope_axis)
    dz = ls * math.tan(math.radians(site.slope_deg))
    d = x.buried_depth_m or 0.0
    return SiteGeometry(L_s_m=ls, W_m=w, dz_m=dz, h_up_m=d + dz / 2, g_down_m=d - dz / 2)


def uphill_input(inp: RectTankInput, site: SiteInput, defaults: Mapping[str, Any]) -> RectTankInput:
    """Tank input whose walls are designed for the uphill wall (buried h_up, sloping K0)."""
    x = inp.resolved(defaults)
    if site.slope_deg <= 0:
        return x
    g = geometry(x, site)
    return x.model_copy(update={"buried_depth_m": g.h_up_m, "ground_slope_deg": site.slope_deg})


def rock_share(e_down: float, e_up: float, r: float) -> tuple[float, float]:
    """(share of the raft on rock, mean depth dug in rock) for an excavation depth varying
    linearly from e_down to e_up across the raft and rock at depth r."""
    if e_up <= r:
        return 0.0, 0.0
    if e_down >= r:
        return 1.0, (e_up + e_down) / 2 - r
    span = e_up - e_down
    return (e_up - r) / span, (e_up - r) ** 2 / (2 * span)


def run(
    tank: RectTankResult,
    site: SiteInput,
    centre_depth_m: float,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[SiteResult, list[CalcStep]]:
    """Site checks of a tank designed with `uphill_input`. `centre_depth_m` = buried depth of
    the raft top at the tank centre (the user's input, before `uphill_input`)."""
    cfgs = cfgs or {}
    rc = cfgs.get("rect_tank") or load_config("rect_tank")
    mat = cfgs.get("materials") or load_config("materials")
    sc, soil = rc["site"], rc["soil"]
    gc, gw = mat["concrete"]["unit_weight_kn_m3"], mat["water"]["unit_weight_kn_m3"]
    x = tank.inp
    rec = Recorder("M12", REF)
    beta, phi, gs, q = site.slope_deg, x.phi_deg, soil["unit_weight_kn_m3"], x.surcharge_kpa
    ls, w = outer(x, site.slope_axis)
    ok = True

    ls = rec("SITE.L_s", SEC, "Longueur extérieure de la cuve dans le sens de la pente",
             "L_s = L_ext (axe de la pente)", {"L_ext": ls}, lambda L_ext: L_ext, "m",
             note=f"pente selon {site.slope_axis}")  # fmt: skip
    dz = rec("SITE.dz", SEC, "Dénivelée du terrain naturel sur la longueur de la cuve",
             "dz = L_s * tan(beta)", {"L_s": ls, "beta": beta},
             lambda L_s, beta: L_s * math.tan(math.radians(beta)), "m")  # fmt: skip
    h_up = rec("SITE.h_up", SEC, "Hauteur de terre contre le voile amont (depuis le radier)",
               "h_up = d + dz / 2", {"d": centre_depth_m, "dz": dz}, lambda d, dz: d + dz / 2,
               "m")  # fmt: skip
    g_dn = rec("SITE.g_down", SEC, "Terrain naturel au voile aval (depuis le dessus du radier)",
               "g_down = d - dz / 2", {"d": centre_depth_m, "dz": dz}, lambda d, dz: d - dz / 2,
               "m", note="négatif = terrain sous le dessus du radier")  # fmt: skip
    h_dn = max(g_dn, 0.0)
    if beta > 0:
        ok &= rec.check("SITE.check_beta", SEC, "Pente du terrain sous l'angle de frottement",
                        "beta <= phi", beta, phi, "deg", "beta", "phi",
                        reference="EN 1997-1 Annex C (K0 for beta <= phi)")  # fmt: skip
        ok &= rec.check("SITE.check_h_up", SEC, "Terre amont sous le haut des voiles",
                        "h_up <= H", h_up, tank.H_m, "m", "h_up", "H")  # fmt: skip

    # Sliding of the empty tank ----------------------------------------------------------
    k_up = k0_jaky(phi) * (1 + math.sin(math.radians(beta)))
    p_up = rec("SITE.P_up", SEC, "Poussée au repos sur le voile amont (terre + surcharge)",
               "P_up = (K0b * gamma_s * h_up^2 / 2 + K0b * q * h_up) * W",
               {"K0b": k_up, "gamma_s": gs, "h_up": h_up, "q": q, "W": w},
               lambda K0b, gamma_s, h_up, q, W: (K0b * gamma_s * h_up**2 / 2 + K0b * q * h_up) * W,
               "kN", "EN 1997-1 Annex C; K0b = (1 - sin phi)(1 + sin beta)")  # fmt: skip
    k_dn = k0_jaky(phi)
    p_dn = rec("SITE.P_down", SEC, "Butée au repos du terrain aval (sans surcharge)",
               "P_down = K0 * gamma_s * h_down^2 / 2 * W",
               {"K0": k_dn, "gamma_s": gs, "h_down": h_dn, "W": w},
               lambda K0, gamma_s, h_down, W: K0 * gamma_s * h_down**2 / 2 * W, "kN")  # fmt: skip
    h_net = rec("SITE.H", SEC, "Effort horizontal net sur la cuve vide",
                "H = P_up - k_d * P_down", {"P_up": p_up, "k_d": sc["downhill_resistance"],
                                            "P_down": p_dn},
                lambda P_up, k_d, P_down: max(P_up - k_d * P_down, 0.0), "kN",
                "rect_tank.yaml site.downhill_resistance (DEMO)")  # fmt: skip
    w_t = rec("SITE.W", SEC, "Poids de la cuve vide", "W = gamma_c * Vc",
              {"gamma_c": gc, "Vc": tank.concrete_m3}, lambda gamma_c, Vc: gamma_c * Vc,
              "kN", note="M12.RECT.Vc")  # fmt: skip

    # Rock under the raft ----------------------------------------------------------------
    t_r = x.raft_thickness_m
    share, mean_rock = 0.0, 0.0
    ov = rc["defaults"].get("raft_overhang_m", 0.0)
    a_r = (ls + 2 * ov) * (w + 2 * ov)
    e_c = centre_depth_m + t_r
    v_exc = rec("SITE.V_exc", SEC, "Volume de fouille sous l'emprise du radier",
                "V = A_r * (d + t_r)", {"A_r": a_r, "d": centre_depth_m, "t_r": t_r},
                lambda A_r, d, t_r: A_r * max(d + t_r, 0.0), "m3",
                note="profondeur moyenne au centre (pente linéaire)")  # fmt: skip
    v_rock = 0.0
    if site.rock_depth_m is not None:
        e_up, e_dn = e_c + dz / 2, e_c - dz / 2
        share, mean_rock = rock_share(e_dn, e_up, site.rock_depth_m)
        share = rec("SITE.rock_share", SEC, "Part du radier fondée sur le rocher",
                    "f = clamp((e_up - r) / (e_up - e_down), 0, 1)",
                    {"e_up": e_up, "e_down": e_dn, "r": site.rock_depth_m},
                    lambda e_up, e_down, r: rock_share(e_down, e_up, r)[0], "-")  # fmt: skip
        v_rock = rec("SITE.V_rock", SEC, "Volume de fouille dans le rocher",
                     "V_rock = A_r * mean(max(e - r, 0))", {"A_r": a_r, "e_mean_rock": mean_rock},
                     lambda A_r, e_mean_rock: A_r * e_mean_rock, "m3")  # fmt: skip
    founding = "rock" if share >= 1 else "soil" if share <= 0 else "mixed"
    mu_soil = math.tan(math.radians(sc["delta_ratio_soil"] * phi))
    mus = {"soil": mu_soil, "rock": sc["rock_friction"], "mixed": min(mu_soil, sc["rock_friction"])}
    mu = rec("SITE.mu", SEC, f"Coefficient de frottement sous le radier ({founding})",
             "mu = tan(k * phi) (sol) | mu_rock (rocher) | min (mixte)",
             {"k": sc["delta_ratio_soil"], "phi": phi, "mu_rock": sc["rock_friction"]},
             lambda k, phi, mu_rock: mus[founding], "-",
             "EN 1997-1 6.5.3; rect_tank.yaml site (DEMO)")  # fmt: skip
    fs = None
    if h_net > 0:
        fs = rec("SITE.FS_slide", SEC, "Coefficient de sécurité au glissement, cuve vide",
                 "FS = mu * W / H", {"mu": mu, "W": w_t, "H": h_net},
                 lambda mu, W, H: mu * W / H, "-")  # fmt: skip
        ok &= rec.check("SITE.check_slide", SEC, "Glissement de la cuve vide", "FS >= FS_min",
                        fs, sc["fs_sliding_min"], "-", "FS", "FS_min", sense=">=",
                        reference="rect_tank.yaml site.fs_sliding_min (DEMO)")  # fmt: skip
    if share > 0:
        q_full = rec("SITE.q", SEC, "Pression sous le radier, cuve pleine (ELS)",
                     "q = (gamma_c * Vc + gamma_w * V) / A_r",
                     {"gamma_c": gc, "Vc": tank.concrete_m3, "gamma_w": gw, "V": tank.volume_m3,
                      "A_r": a_r},
                     lambda gamma_c, Vc, gamma_w, V, A_r: (gamma_c * Vc + gamma_w * V) / A_r,
                     "kPa")  # fmt: skip
        ok &= rec.check("SITE.check_rock_q", SEC, "Pression admissible sur le rocher",
                        "q <= q_rock", q_full, sc["rock"]["q_allow_kpa"], "kPa", "q", "q_rock",
                        reference="rect_tank.yaml site.rock (DEMO, soil report)")  # fmt: skip
    if founding == "mixed":
        tilt = rec("SITE.tilt", SEC, "Basculement du radier rigide (sol / rocher)",
                   "tilt = s / L_s", {"s": tank.settlement_m, "L_s": ls}, lambda s, L_s: s / L_s,
                   "-", note="rocher sans tassement; s = M12.RECT.SETTLE.s")  # fmt: skip
        ok &= rec.check("SITE.check_tilt", SEC, "Basculement admissible (fondation mixte)",
                        "tilt <= tilt_lim", tilt, sc["tilt_limit"], "-", "tilt", "tilt_lim",
                        reference="rect_tank.yaml site.tilt_limit (DEMO)")  # fmt: skip

    # Cut / fill under the raft ----------------------------------------------------------
    v_lean = 0.0
    fill = rec("SITE.fill", SEC, "Vide sous le radier au bord aval (terrain sous la sous-face)",
               "f = max(-(g_down + t_r), 0)", {"g_down": g_dn, "t_r": t_r},
               lambda g_down, t_r: max(-(g_down + t_r), 0.0), "m")  # fmt: skip
    if fill > 0:
        v_lean = rec("SITE.V_lean", SEC, f"Volume de {sc['lean_concrete']} sous le radier (aval)",
                     "V = f^2 / (2 * tan(beta)) * W", {"f": fill, "beta": beta, "W": w + 2 * ov},
                     lambda f, beta, W: f**2 / (2 * math.tan(math.radians(beta))) * W, "m3",
                     note="le radier ne repose jamais sur du remblai")  # fmt: skip
    else:
        rec.info(
            "SITE.cut",
            SEC,
            "Radier entièrement en déblai (terrain naturel)",
            "aucun remblai ni gros béton sous le radier",
        )

    # Drain behind the uphill wall --------------------------------------------------------
    d_len, d_gravel = 0.0, 0.0
    if beta > 0 or x.groundwater_depth_m is not None:
        d_len = rec("SITE.drain_L", SEC, "Drain au pied du voile amont (avec retours)",
                    "L = W + 2 * r", {"W": w, "r": sc["drain"]["return_m"]},
                    lambda W, r: W + 2 * r, "m")  # fmt: skip
        d_gravel = rec("SITE.drain_V", SEC, "Volume de gravier drainant derrière le voile amont",
                       "V = b * h_up * L", {"b": sc["drain"]["gravel_width_m"], "h_up": h_up,
                                            "L": d_len},
                       lambda b, h_up, L: b * h_up * L, "m3")  # fmt: skip

    g = SiteGeometry(L_s_m=ls, W_m=w, dz_m=dz, h_up_m=h_up, g_down_m=g_dn)
    return SiteResult(
        site=site, geometry=g, founding=founding, rock_share=share, fs_sliding=fs,
        lean_concrete_m3=v_lean, rock_excavation_m3=v_rock, excavation_m3=v_exc,
        drain_m=d_len, drain_gravel_m3=d_gravel, all_ok=bool(ok),
    ), rec.steps  # fmt: skip
