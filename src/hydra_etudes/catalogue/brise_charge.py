"""Brise-charge: a small chamber open to the air that breaks the head of a gravity main.

Sizing (section 2 of the note):
- volume V = Q * t_r (residence time); plan S = V / Hw; square side a = max(a_min, sqrt(S));
- head broken dH = H_up - (z_r + Hw) > 0; static head downstream H_down = z_r + Hw;
- inlet (float valve) and outlet: smallest DN with v = 4 Q / (pi D^2) <= v_max;
- overflow bell mouth: smallest DN >= inlet DN with Q_o = C_w * pi * D * h^1.5 >= Q (Francis);
- concrete of raft, walls and roof (quantities, section 3).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from hydra_etudes.catalogue.base import ReservoirType, Row, TypeResult, register_type
from hydra_etudes.catalogue.common import ceil_step, choose_dn
from hydra_etudes.config import load_config
from hydra_etudes.trace import Recorder

REF = "catalogue.yaml brise_charge (DEMO)"


def weir_q(c_w: float, d: float, h: float) -> float:
    """Francis weir on the perimeter of a bell mouth, SI (m3/s)."""
    return c_w * math.pi * d * h**1.5


@register_type
class BriseCharge(ReservoirType):
    key = "brise_charge"

    def run(self, x: Mapping[str, Any], r: Mapping[str, Any]) -> TypeResult:
        rec = Recorder("CAT", REF)
        dn_list = load_config("hydraulics")["materials"][r["pipe_material"]]["dn_list"]
        S1, S2, S3 = "2.1", "2.2", "3.1"
        q = x["Q_l_s"] / 1000
        v = rec(
            "BC.V",
            S1,
            "Volume de la chambre",
            "V = Q * t_r",
            {"Q": q, "t_r": x["t_r_s"]},
            lambda Q, t_r: Q * t_r,
            "m3",
        )
        s = rec(
            "BC.S",
            S1,
            "Surface en plan nécessaire",
            "S = V / Hw",
            {"V": v, "Hw": x["Hw_m"]},
            lambda V, Hw: V / Hw,
            "m2",
        )
        a = rec(
            "BC.a",
            S1,
            "Côté intérieur (carré)",
            "a = max(a_min, arrondi_sup(sqrt(S), pas))",
            {"a_min": r["side_min_m"], "S": s, "pas": r["side_step_m"]},
            lambda a_min, S, pas: max(a_min, ceil_step(math.sqrt(S), pas)),
            "m",
            REF,
        )
        rec(
            "BC.V_a",
            S1,
            "Volume d'eau obtenu",
            "V_a = a^2 * Hw",
            {"a": a, "Hw": x["Hw_m"]},
            lambda a, Hw: a**2 * Hw,
            "m3",
        )
        h_down = rec(
            "BC.H_down",
            S1,
            "Charge statique à l'aval (plan d'eau)",
            "H_av = z_r + Hw",
            {"z_r": x["z_radier_m"], "Hw": x["Hw_m"]},
            lambda z_r, Hw: z_r + Hw,
            "m",
        )
        dh = rec(
            "BC.dH",
            S1,
            "Charge brisée",
            "dH = H_am - H_av",
            {"H_am": x["H_up_m"], "H_av": h_down},
            lambda H_am, H_av: H_am - H_av,
            "m",
        )
        rec.check(
            "BC.DH",
            S1,
            "La charge amont dépasse le plan d'eau",
            "dH > 0",
            dh,
            0.0,
            "m",
            "",
            "",
            sense=">",
            reference=REF,
        )

        # Pipes ----------------------------------------------------------------------------
        d_req = rec(
            "BC.D_req",
            S2,
            "Diamètre nécessaire (arrivée à flotteur, départ)",
            "D_req = sqrt(4 * Q / (pi * v_max))",
            {"Q": q, "v_max": r["v_max_m_s"]},
            lambda Q, v_max: math.sqrt(4 * Q / (math.pi * v_max)),
            "m",
            "project_criteria.yaml velocity.tank_pipework",
        )
        dn, d = choose_dn(dn_list, d_req)
        d_in = rec(
            "BC.D",
            S2,
            f"Diamètre adopté arrivée / départ (DN {dn})",
            "D = plus petit d_int >= D_req",
            {"D_req": d_req},
            lambda D_req: d,
            "m",
            "hydraulics.yaml materials",
        )
        vel = rec(
            "BC.v",
            S2,
            "Vitesse dans l'arrivée",
            "v = 4 * Q / (pi * D^2)",
            {"Q": q, "D": d_in},
            lambda Q, D: 4 * Q / (math.pi * D**2),
            "m/s",
        )
        rec.check(
            "BC.VMAX",
            S2,
            "Vitesse admissible",
            "v <= v_max",
            vel,
            r["v_max_m_s"],
            "m/s",
            "v",
            "v_max",
            reference="project_criteria.yaml velocity.tank_pipework",
        )
        bigger = [row for row in dn_list if row["d_int_m"] >= d - 1e-12]
        need = q
        dn_o, d_o = next(
            (
                (int(row["dn_mm"]), float(row["d_int_m"]))
                for row in sorted(bigger, key=lambda row: row["d_int_m"])
                if weir_q(r["weir_c"], row["d_int_m"], r["weir_head_m"]) >= need
            ),
            (int(bigger[-1]["dn_mm"]), float(bigger[-1]["d_int_m"])),
        )
        q_o = rec(
            "BC.Q_o",
            S2,
            f"Débit du trop-plein (DN {dn_o}, déversoir)",
            "Q_o = C_w * pi * D_o * h^1.5",
            {"C_w": r["weir_c"], "D_o": d_o, "h": r["weir_head_m"]},
            lambda C_w, D_o, h: weir_q(C_w, D_o, h),
            "m3/s",
            "durability.yaml overflow.weir_c (Francis)",
        )
        rec.check(
            "BC.OVER",
            S2,
            "Le trop-plein évacue le débit d'arrivée",
            "Q_o >= Q",
            q_o,
            q,
            "m3/s",
            "Q_o",
            "Q",
            sense=">=",
            reference=REF,
        )

        # Quantities -----------------------------------------------------------------------
        hgt = rec(
            "BC.H",
            S3,
            "Hauteur des voiles",
            "H = Hw + f",
            {"Hw": x["Hw_m"], "f": r["freeboard_m"]},
            lambda Hw, f: Hw + f,
            "m",
        )
        out = {"a": a, "e": r["e_wall_m"]}
        conc = rec(
            "BC.CONC",
            S3,
            "Béton (radier, voiles, dalle)",
            "B = (a + 2 e)^2 * (e_r + e_d) + 4 * (a + e) * e * H",
            {**out, "e_r": r["e_raft_m"], "e_d": r["e_roof_m"], "H": hgt},
            lambda a, e, e_r, e_d, H: (a + 2 * e) ** 2 * (e_r + e_d) + 4 * (a + e) * e * H,
            "m3",
            REF,
        )
        rows = [
            Row("Côté intérieur", a, "m", "CAT.BC.a"),
            Row("Charge brisée", dh, "m", "CAT.BC.dH"),
            Row("Arrivée / départ", f"DN {dn}", "", "CAT.BC.D"),
            Row("Trop-plein", f"DN {dn_o}", "", "CAT.BC.Q_o"),
            Row("Béton", conc, "m3", "CAT.BC.CONC"),
        ]
        notes = ["Ferraillage : voiles et radier minces, armatures minimales (à justifier en EXE)."]
        return TypeResult(steps=rec.steps, rows=rows, notes=notes)
