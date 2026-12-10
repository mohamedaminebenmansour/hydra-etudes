"""Leak test sheet (épreuve d'étanchéité), any tank. PROTOTYPE, not for construction.

Fascicule 74, class A (watertight by the concrete alone): mean loss <= q_adm per m2 of wetted
surface per day, evaporation and temperature excluded. The sheet turns it into what the site
reads: allowed loss in L/day and allowed level drop in mm/day (loss / water surface).
Values in valve_chamber.yaml `leak_test` (durations to confirm in F74 2021 ch. 11).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, Recorder

SEC = "11.11"
PI = math.pi


def wetted_area_rect(l_m: float, b_m: float, hw_m: float, n_cells: int, e_p_m: float) -> float:
    """Floor + walls of every cell up to Hw (the partition counts on both faces)."""
    a = (l_m - (n_cells - 1) * e_p_m) / n_cells
    return n_cells * (a * b_m + 2 * (a + b_m) * hw_m)


def wetted_area_circ(r_m: float, hw_m: float) -> float:
    """Floor + cylindrical wall up to Hw (no partition)."""
    return PI * r_m**2 + 2 * PI * r_m * hw_m


class LeakTestResult(BaseModel):
    tank_class: str
    A_wet_m2: float
    S_m2: float
    loss_allowed_l_day: float
    drop_allowed_mm_day: float
    soak_hours: float
    test_hours: float
    drop_allowed_test_mm: float
    readable: bool
    procedure: list[str]


def run(
    a_wet_m2: float,
    s_m2: float,
    hw_m: float,
    *,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[LeakTestResult, list[CalcStep]]:
    lt = (cfgs or {}).get("valve_chamber", load_config("valve_chamber"))["leak_test"]
    cls = lt["class"]
    rec = Recorder("M12", "Fascicule 74 (class A: Techniques de l'Ingénieur C3671)")
    q = lt["allowed_loss_m3_per_m2_day"][cls]
    loss = rec(
        "LEAK.loss",
        SEC,
        f"Perte admissible (classe {cls})",
        "Q = q_adm * A_mouillee",
        {"q_adm": q, "A_mouillee": a_wet_m2},
        lambda q_adm, A_mouillee: q_adm * A_mouillee,
        "m3/day",
        "valve_chamber.yaml leak_test (F74 classe A: 500 cm3/m2/j)",
    )
    drop = rec(
        "LEAK.drop",
        SEC,
        "Baisse de niveau admissible",
        "dz = Q / S",
        {"Q": loss, "S": s_m2},
        lambda Q, S: Q / S,
        "m/day",
    )
    drop_t = rec(
        "LEAK.drop_test",
        SEC,
        "Baisse admissible sur la durée de l'essai",
        "dz_t = dz * t / 24",
        {"dz": drop, "t": lt["test_hours"]},
        lambda dz, t: dz * t / 24,
        "m",
    )
    readable = rec.check(
        "LEAK.readable",
        SEC,
        "Baisse mesurable avec la lecture de niveau",
        "dz_t >= r",
        drop_t,
        lt["level_reading_mm"] / 1000,
        "m",
        "dz_t",
        "r",
        sense=">=",
        reference="valve_chamber.yaml leak_test.level_reading_mm",
    )
    n = lt["fill_stages"]
    proc = [
        f"Remplir en {n} paliers de {hw_m / n:.2f} m, inspecter les parements à chaque palier.",
        f"Attendre {lt['soak_hours']:g} h d'imbibition au niveau Hw = {hw_m:.2f} m.",
        f"Mesurer le niveau pendant {lt['test_hours']:g} h avec un bac d'évaporation témoin.",
        f"Accepter si la perte corrigée <= {loss * 1000:.0f} L/j "
        f"(baisse <= {drop * 1000:.2f} mm/j, {drop_t * 1000:.2f} mm sur l'essai).",
        "Sinon: repérer et traiter les fuites, puis refaire l'essai.",
    ]
    rec.info(
        "LEAK.procedure",
        SEC,
        "Procédure de l'épreuve d'étanchéité",
        " | ".join(proc),
        "Fascicule 74 ch. 11 (durées DEMO à confirmer)",
    )
    return LeakTestResult(
        tank_class=cls,
        A_wet_m2=a_wet_m2,
        S_m2=s_m2,
        loss_allowed_l_day=loss * 1000,
        drop_allowed_mm_day=drop * 1000,
        soak_hours=lt["soak_hours"],
        test_hours=lt["test_hours"],
        drop_allowed_test_mm=drop_t * 1000,
        readable=readable,
        procedure=proc,
    ), rec.steps
