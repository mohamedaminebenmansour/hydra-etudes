"""Bâche de reprise: storage between an inflow (borehole, main) and the pumps of a rising main.

Sizing (section 2 of the note):
- daily volumes in / pumped; the pumping must be fed: V_in,day >= V_p,day; when the inflow is
  larger, the float valve throttles it: q_in,eff = q_in * min(1, V_p,day / V_in,day);
- hourly balance over the day, C_h = sum_{k<=h} (q_in,k - q_p,k) * 1 h with C_-1 = 0;
  regulation volume V_reg = max(0, C_h) - min(0, C_h); safety reserve V_s = Q_p * t_s;
  adopted volume = smallest standard size >= V_reg + V_s (catalogue.yaml standard_volumes_m3);
- suction bell mouth: DN for the suction velocity, then the minimum submergence against vortices
  S = D (1 + 2.3 Fr) (ANSI/HI 9.8), clearance c = 0.5 D; dead depth = max(c + S, minimum);
- useful depth h_u = Hw - h_dead; plan S = V / h_u, B = sqrt(S / r), L = S / B (rounded up).
Structure (section 3 onwards): the rectangular tank engine of M12 (m12_reservoir/rect/tank.py).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from hydra_etudes.catalogue.base import ReservoirType, Row, TypeResult, register_type
from hydra_etudes.catalogue.common import ceil_step, choose_dn, window
from hydra_etudes.config import load_config
from hydra_etudes.trace import Recorder

REF = "catalogue.yaml bache_reprise (DEMO)"
HI = "ANSI/HI 9.8 (pump intake design), minimum submergence S = D (1 + 2.3 Fr)"


def hourly(q_m3_h: float, start: int, hours: int) -> list[float]:
    return [q_m3_h if window(h, start, hours) else 0.0 for h in range(24)]


def cumulative(inflow: list[float], pumped: list[float]) -> list[float]:
    c, out = 0.0, []
    for a, b in zip(inflow, pumped, strict=True):
        c += a - b
        out.append(c)
    return out


def size_hydraulics(
    x: Mapping[str, Any], r: Mapping[str, Any], dn_list: list[dict[str, float]], rec: Recorder
) -> dict[str, Any]:
    """Pure hydraulic sizing; returns the plan and depths, records every step in `rec`."""
    S1, S2 = "2.1", "2.2"
    v_in = rec(
        "BR.V_in",
        S1,
        "Volume arrivé par jour",
        "V_in = Q_in * 3.6 * h_in",
        {"Q_in": x["Q_in_l_s"], "h_in": x["in_hours"]},
        lambda Q_in, h_in: Q_in * 3.6 * h_in,
        "m3",
    )
    v_p = rec(
        "BR.V_p",
        S1,
        "Volume pompé par jour",
        "V_p = Q_p * 3.6 * h_p",
        {"Q_p": x["Q_p_l_s"], "h_p": x["p_hours"]},
        lambda Q_p, h_p: Q_p * 3.6 * h_p,
        "m3",
    )
    rec.check(
        "BR.FEED",
        S1,
        "L'arrivée alimente le pompage",
        "V_in >= V_p",
        v_in,
        v_p,
        "m3",
        "V_in",
        "V_p",
        sense=">=",
        reference=REF,
    )
    k = rec(
        "BR.k_in",
        S1,
        "Réduction de l'arrivée par le robinet à flotteur",
        "k = min(1, V_p / V_in)",
        {"V_p": v_p, "V_in": v_in},
        lambda V_p, V_in: min(1.0, V_p / V_in),
        "-",
    )
    q_in = hourly(x["Q_in_l_s"] * 3.6 * k, x["in_start_h"], x["in_hours"])
    q_p = hourly(x["Q_p_l_s"] * 3.6, x["p_start_h"], x["p_hours"])
    c = cumulative(q_in, q_p)
    win = {
        "Q_in": x["Q_in_l_s"],
        "k": k,
        "t_in": x["in_start_h"],
        "h_in": x["in_hours"],
        "Q_p": x["Q_p_l_s"],
        "t_p": x["p_start_h"],
        "h_p": x["p_hours"],
    }
    c_max = rec(
        "BR.C_max",
        S1,
        "Cumul horaire maximal (arrivée - pompage)",
        "C_max = max(0, max_h sum_{k<=h} (k * Q_in,k - Q_p,k) * 3.6)",
        win,
        lambda **_: max(0.0, max(c)),
        "m3",
    )
    c_min = rec(
        "BR.C_min",
        S1,
        "Cumul horaire minimal (arrivée - pompage)",
        "C_min = min(0, min_h sum_{k<=h} (k * Q_in,k - Q_p,k) * 3.6)",
        win,
        lambda **_: min(0.0, min(c)),
        "m3",
    )
    v_reg = rec(
        "BR.V_reg",
        S1,
        "Volume de régulation",
        "V_reg = C_max - C_min",
        {"C_max": c_max, "C_min": c_min},
        lambda C_max, C_min: C_max - C_min,
        "m3",
    )
    v_s = rec(
        "BR.V_s",
        S1,
        "Réserve de sécurité",
        "V_s = Q_p * 0.06 * t_s",
        {"Q_p": x["Q_p_l_s"], "t_s": x["t_secu_min"]},
        lambda Q_p, t_s: Q_p * 0.06 * t_s,
        "m3",
        REF,
    )
    v_req = rec(
        "BR.V_req",
        S1,
        "Volume nécessaire",
        "V_req = V_reg + V_s",
        {"V_reg": v_reg, "V_s": v_s},
        lambda V_reg, V_s: V_reg + V_s,
        "m3",
    )
    std = [float(v) for v in r["standard_volumes_m3"]]
    v = rec(
        "BR.V",
        S1,
        "Volume utile retenu (taille standard)",
        "V = plus petite taille standard >= V_req",
        {"V_req": v_req},
        lambda V_req: next((s for s in std if s >= V_req - 1e-9), ceil_step(V_req, 50.0)),
        "m3",
        REF,
    )

    # Suction and dead depth ----------------------------------------------------------------
    d_req = rec(
        "BR.D_req",
        S2,
        "Diamètre d'aspiration nécessaire",
        "D_req = sqrt(4 * Q_p / (pi * v_s))",
        {"Q_p": x["Q_p_l_s"] / 1000, "v_s": r["v_suction_m_s"]},
        lambda Q_p, v_s: math.sqrt(4 * Q_p / (math.pi * v_s)),
        "m",
        REF,
    )
    dn, d = choose_dn(dn_list, d_req)
    d_int = rec(
        "BR.D",
        S2,
        f"Diamètre intérieur adopté (DN {dn})",
        "D = plus petit d_int >= D_req",
        {"D_req": d_req},
        lambda D_req: d,
        "m",
        "hydraulics.yaml materials",
    )
    vel = rec(
        "BR.v",
        S2,
        "Vitesse à l'entrée de l'aspiration",
        "v = 4 * Q_p / (pi * D^2)",
        {"Q_p": x["Q_p_l_s"] / 1000, "D": d_int},
        lambda Q_p, D: 4 * Q_p / (math.pi * D**2),
        "m/s",
    )
    fr = rec(
        "BR.Fr",
        S2,
        "Nombre de Froude à l'entrée",
        "Fr = v / sqrt(g * D)",
        {"v": vel, "g": r["g_m_s2"], "D": d_int},
        lambda v, g, D: v / math.sqrt(g * D),
        "-",
    )
    sub = rec(
        "BR.S_sub",
        S2,
        "Submergence minimale contre les vortex",
        "S = D * (1 + k_s * Fr)",
        {"D": d_int, "k_s": r["submergence_k"], "Fr": fr},
        lambda D, k_s, Fr: D * (1 + k_s * Fr),
        "m",
        HI,
    )
    clear = rec(
        "BR.c",
        S2,
        "Garde sous la crépine",
        "c = k_c * D",
        {"k_c": r["floor_clearance_d"], "D": d_int},
        lambda k_c, D: k_c * D,
        "m",
        REF,
    )
    h_dead = rec(
        "BR.h_dead",
        S2,
        "Tranche morte (sous le niveau d'arrêt des pompes)",
        "h_m = max(h_min, c + S)",
        {"h_min": r["dead_depth_min_m"], "c": clear, "S": sub},
        lambda h_min, c, S: max(h_min, c + S),
        "m",
        REF,
    )
    h_u = rec(
        "BR.h_u",
        S2,
        "Hauteur utile",
        "h_u = Hw - h_m",
        {"Hw": x["Hw_m"], "h_m": h_dead},
        lambda Hw, h_m: Hw - h_m,
        "m",
    )
    rec.check(
        "BR.HU",
        S2,
        "Hauteur utile positive",
        "h_u > 0",
        h_u,
        0.0,
        "m",
        "",
        "",
        sense=">",
        reference=REF,
    )

    # Plan --------------------------------------------------------------------------------
    step = r["side_step_m"]
    s_req = rec(
        "BR.S",
        S2,
        "Surface en plan nécessaire",
        "S_p = V / h_u",
        {"V": v, "h_u": h_u},
        lambda V, h_u: V / max(h_u, 1e-9),
        "m2",
    )
    b = rec(
        "BR.B",
        S2,
        "Largeur intérieure",
        "B = arrondi_sup(sqrt(S_p / r), pas)",
        {"S_p": s_req, "r": x["ratio_LB"], "pas": step},
        lambda S_p, r, pas: ceil_step(math.sqrt(S_p / r), pas),
        "m",
    )
    l_net = rec(
        "BR.L_net",
        S2,
        "Longueur d'eau (hors cloison)",
        "L_e = arrondi_sup(S_p / B, pas)",
        {"S_p": s_req, "B": b, "pas": step},
        lambda S_p, B, pas: ceil_step(S_p / B, pas),
        "m",
    )
    e_p = load_config("rect_tank")["defaults"]["e_partition_m"]
    length = rec(
        "BR.L",
        S2,
        "Longueur intérieure (cloison comprise)",
        "L = L_e + (n - 1) * e_p",
        {"L_e": l_net, "n": x["n_cells"], "e_p": e_p},
        lambda L_e, n, e_p: L_e + (n - 1) * e_p,
        "m",
        "rect_tank.yaml defaults",
    )
    v_u = rec(
        "BR.V_u",
        S2,
        "Volume utile obtenu",
        "V_u = L_e * B * h_u",
        {"L_e": l_net, "B": b, "h_u": h_u},
        lambda L_e, B, h_u: L_e * B * h_u,
        "m3",
    )
    rec.check(
        "BR.VOL",
        S2,
        "Volume utile obtenu >= volume retenu",
        "V_u >= V",
        v_u,
        v,
        "m3",
        "V_u",
        "V",
        sense=">=",
        reference=REF,
    )
    rec(
        "BR.V_tot",
        S2,
        "Volume total (tranche morte comprise)",
        "V_t = L_e * B * Hw",
        {"L_e": l_net, "B": b, "Hw": x["Hw_m"]},
        lambda L_e, B, Hw: L_e * B * Hw,
        "m3",
    )
    return {
        "V": v,
        "V_reg": v_reg,
        "L": length,
        "B": b,
        "dn": dn,
        "h_dead": h_dead,
        "h_u": h_u,
        "hours": list(range(24)),
        "q_in": q_in,
        "q_p": q_p,
        "c": c,
    }


@register_type
class BacheReprise(ReservoirType):
    key = "bache_reprise"

    def run(self, x: Mapping[str, Any], rules: Mapping[str, Any]) -> TypeResult:
        rec = Recorder("CAT", REF)
        hyd = load_config("hydraulics")
        dn_list = hyd["materials"][rules["pipe_material"]]["dn_list"]
        h = size_hydraulics(x, rules, dn_list, rec)
        steps = list(rec.steps)
        rows = [
            Row("Volume de régulation", h["V_reg"], "m3", "CAT.BR.V_reg"),
            Row("Volume utile retenu", h["V"], "m3", "CAT.BR.V"),
            Row("Dimensions intérieures L × B", f"{h['L']:.2f} × {h['B']:.2f}", "m", "CAT.BR.L"),
            Row(
                "Hauteur d'eau / tranche morte",
                f"{x['Hw_m']:.2f} / {h['h_dead']:.2f}",
                "m",
                "CAT.BR.h_dead",
            ),
            Row("Aspiration", f"DN {h['dn']}", "", "CAT.BR.D"),
        ]
        table = [
            [f"{k:02d}-{k + 1:02d} h", round(a, 2), round(b, 2), round(c, 2)]
            for k, a, b, c in zip(h["hours"], h["q_in"], h["q_p"], h["c"], strict=True)
        ]
        tables = {"Bilan horaire (m3)": (["Heure", "Arrivée", "Pompage", "Cumul"], table)}
        notes = []
        if x["calcul_structure"]:
            from hydra_etudes.catalogue.engine_types import rect_with_slabs
            from hydra_etudes.m12_reservoir.rect.tank import RectTankInput

            st, srows, _ = rect_with_slabs(
                RectTankInput(
                    L_m=h["L"],
                    B_m=h["B"],
                    Hw_m=x["Hw_m"],
                    n_cells=x["n_cells"],
                    buried_depth_m=x["buried_depth_m"],
                )
            )
            steps += st
            rows += [r for r in srows if r.label != "Volume utile"]
        else:
            notes.append("Structure non calculée (option désactivée) : à faire avant le dossier.")
        return TypeResult(steps=steps, rows=rows, tables=tables, notes=notes)
