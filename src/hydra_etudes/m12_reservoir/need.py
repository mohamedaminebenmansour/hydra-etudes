"""Need and capacity of a new reservoir (spec_M12_nouveau_reservoir §0 step 2).
PROTOTYPE, not for construction.

No formula of its own for the need: M1 (`m1_hydraulics.run`) computes the population at the horizon,
the needs, the hourly balance, the regulation + fire volume and the levels; the answers of the
intake are its inputs (the start hour of the supply goes into a copy of config/hydraulics.yaml,
M1 reads it from there). M12 adds:
- the adopted useful volume: the volume imposed by the owner, else the smallest nominal class of
  config/reservoir_selection.yaml >= the M1 volume; M1 is then run with it (its check
  V_given >= V_total and the levels use it);
- the number of cells (owner's answer, else 2 from ground_tank.yaml cells.two_cells_from_m3);
- the behaviour of the adopted volume over 24 h: the M11 simulation (`reservoir_behaviour.simulate`,
  mode ETUDE = the M1 supply hours) with the M1 day (Qmax_j_tot, hourly % of the M1 class) and
  the tank full at the hour of the largest cumulative surplus; check that the fire reserve is never
  used (V_min >= V_fire).
Steps M12.NEED.* (section 12.2), plus the M1.* and M11.RES.<case>.* steps.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from hydra_etudes import m1_hydraulics as m1
from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep.reservoir_behaviour import CaseBehaviour, simulate
from hydra_etudes.m12_reservoir.intake import ReservoirProject
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "12.2"
REF = "spec_M12 §0 étape 2"


class NeedResult(BaseModel):
    hydraulics: m1.HydraulicsResult
    V_need_m3: float  # M1 V_total = V_reg + V_fire
    V_adopted_m3: float  # useful volume of the reservoir
    imposed: bool
    n_cells: int
    pump_hours: list[int]
    q_supply_m3_h: float
    v_init_m3: float
    behaviour: CaseBehaviour
    fire_kept: bool


def hydraulics_input(project: ReservoirProject, **overrides: Any) -> m1.HydraulicsInput:
    """The M1 inputs from the answers of the intake (no value is changed)."""
    v = project.value
    data: dict[str, Any] = {
        "P0": int(v("population")),
        "growth_rate": float(v("taux_croissance")),
        "horizon_years": int(v("horizon_annees")),
        "dotation_l_per_day": float(v("dotation_l_j")),
        "extra_needs_m3_day": {
            "cheptel": float(v("besoin_cheptel_m3_j") or 0.0),
            "equipements": float(v("besoin_equipements_m3_j") or 0.0),
        },
        "fire_reserve_m3": float(v("reserve_incendie_m3")),
        "pumping_hours": int(v("heures_alimentation")),
        "ground_level_tank_m": float(v("cote_tn_m")),
        "critical_ground_level_m": float(v("cote_point_critique_m")),
        "min_service_pressure_kpa": float(v("pression_min_kpa")),
        "head_loss_to_critical_m": float(v("pertes_point_critique_m")),
        "tank_volume_m3": v("volume_impose_m3"),
    }
    data.update(overrides)
    return m1.HydraulicsInput(**data)


def hydraulics_config(project: ReservoirProject) -> dict[str, Any]:
    """config/hydraulics.yaml with the start hour of the supply given by the intake."""
    c = load_config("hydraulics")
    c["pumping_start_hour"] = int(project.value("debut_alimentation_h"))
    return c


def volume_class(V: float, classes: list[float]) -> float:
    """Smallest nominal class >= V (V itself above the largest class)."""
    return float(next((c for c in sorted(classes) if c >= V - 1e-9), V))


def run(
    project: ReservoirProject, cfgs: Mapping[str, Mapping[str, Any]] | None = None
) -> tuple[NeedResult, list[CalcStep]]:
    """cfgs: optional loaded configs {reservoir_selection, ground_tank, etude_aep}."""
    cfgs = cfgs or {}
    sel = cfgs.get("reservoir_selection") or load_config("reservoir_selection")
    gt = cfgs.get("ground_tank") or load_config("ground_tank")
    aep = cfgs.get("etude_aep") or load_config("etude_aep")
    hyd_cfg = hydraulics_config(project)
    rec = Recorder("M12.NEED", REF)

    # M1 without a given volume: the need (its steps are those of the second run)
    first, _ = m1.run(hydraulics_input(project), cfg=hyd_cfg)
    imposed = project.value("volume_impose_m3")
    if imposed is not None:
        V_u = rec(
            "V_u", SECTION, "Volume utile adopté (imposé par le maître d'ouvrage)",
            "V_u = V_impose", {"V_impose": float(imposed)}, lambda V_impose: V_impose, "m3",
            "reservoir_project.yaml besoin.volume_impose_m3",
            note=f"volume nécessaire M1.CAP.V_total = {first.V_total_m3:.2f} m3",
        )  # fmt: skip
    else:
        classes = [float(c) for c in sel["volume_classes_m3"]]
        V_u = rec(
            "V_u", SECTION, "Volume utile adopté (classe nominale)",
            "V_u = classe_sup(V_total)", {"V_total": first.V_total_m3},
            lambda V_total: volume_class(V_total, classes), "m3",
            "reservoir_selection.volume_classes_m3 (DEMO)",
            note="classes : " + ", ".join(f"{c:g}" for c in classes) + " m3",
        )  # fmt: skip
    hyd, m1_steps = m1.run(hydraulics_input(project, tank_volume_m3=V_u), cfg=hyd_cfg)

    # cells
    choice = str(project.value("nombre_cuves"))
    if choice == "auto":
        V2 = float(gt["cells"]["two_cells_from_m3"])
        n_cells = rec(
            "n_cuves", SECTION, "Nombre de cuves (règle du volume)",
            "n_cuves = 2 si V_u >= V_2 sinon 1", {"V_u": V_u, "V_2": V2},
            lambda V_u, V_2: 2 if V_u >= V_2 else 1, "-",
            "ground_tank.cells.two_cells_from_m3 (DEMO)",
        )  # fmt: skip
    else:
        n_cells = rec(
            "n_cuves", SECTION, "Nombre de cuves (choix du maître d'ouvrage)", "n_cuves = n_choisi",
            {"n_choisi": int(choice)}, lambda n_choisi: n_choisi, "-",
            "reservoir_project.yaml besoin.nombre_cuves",
        )  # fmt: skip

    # behaviour of the adopted volume over 24 h (M11 simulation of the M1 day)
    rows = hyd.hourly_table
    pct = {h: r.consumption_pct for h, r in enumerate(rows)}
    on = [h for h, r in enumerate(rows) if r.supply_pct > 0]
    inlet = next(p for p in hyd.pipes if p.role == "inlet")
    q = rec(
        "Q_p", SECTION, "Débit d'alimentation du réservoir", "Q_p = Q_inlet * 3600",
        {"Q_inlet": inlet.Q_m3_s}, lambda Q_inlet: Q_inlet * 3600.0, "m3/h",
        "M1.PIPE.inlet.Q",
    )  # fmt: skip
    first_hour = int(aep["reservoir_behaviour"]["first_hour"])
    prev = (first_hour - 1) % len(rows)
    v_init = rec(
        "V_init", SECTION, f"Volume au début de la simulation ({first_hour} h)",
        "V_init = min(V_u, max(0, V_u - (dV_plus - R_prev) / 100 * Qmax_j_tot))",
        {"V_u": V_u, "dV_plus": hyd.dV_plus_pct, "R_prev": rows[prev].cumulative_pct,
         "Qmax_j_tot": hyd.Qmax_j_total},
        lambda V_u, dV_plus, R_prev, Qmax_j_tot:
        min(V_u, max(0.0, V_u - (dV_plus - R_prev) / 100.0 * Qmax_j_tot)), "m3",
        "reservoir_selection.behaviour_case ; M1.CAP.dV_plus ; M1.CAP.R",
        note=f"R_prev = M1.CAP.R.{prev:02d} ; plein à l'heure du plus grand excédent cumulé",
    )  # fmt: skip
    beh, beh_steps = simulate(
        str(sel["behaviour_case"]), hyd.Qmax_j_total, pct, q, V_u, v_init, aep, on
    )
    fire_kept = rec.check(
        "check_incendie", SECTION, "La réserve incendie n'est jamais entamée sur 24 h",
        "V_min >= V_fire", beh.v_min_m3, hyd.V_fire_m3, "m3", "V_min", "V_fire", sense=">=",
        reference=f"M11.RES.{sel['behaviour_case']}.V_min ; M1 réserve incendie",
    )  # fmt: skip
    steps = m1_steps + rec.steps[:-1] + beh_steps + rec.steps[-1:]
    return NeedResult(
        hydraulics=hyd, V_need_m3=first.V_total_m3, V_adopted_m3=V_u, imposed=imposed is not None,
        n_cells=int(n_cells), pump_hours=on, q_supply_m3_h=q, v_init_m3=v_init, behaviour=beh,
        fire_kept=fire_kept,
    ), steps  # fmt: skip
