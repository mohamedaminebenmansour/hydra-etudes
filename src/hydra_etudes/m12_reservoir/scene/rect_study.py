"""Rectangular tank study for the Studio 3D view (reservoir plan R4-R5). PROTOTYPE.

`run(demo)` chains: tank design (rect.tank, walls for the uphill wall when the demo has a
`site` slope, R8) -> site checks (rect.site) -> valve chamber (equipment.chamber) -> leak test
-> access and safety -> 24 h behaviour of the tank (M11 `simulate`, mode AUTO) -> 3D scene
(RectSceneBuilder) with the level track « bilan horaire M11 » -> JSON contract
{meta, scene, steps, summary}. Every value of the scene comes from these steps; the contract
test checks that no part names a missing step.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep.reservoir_behaviour import simulate
from hydra_etudes.m12_reservoir.equipment import (
    AccessInput,
    ChamberInput,
    access_items,
    leak_test,
    wetted_area_rect,
)
from hydra_etudes.m12_reservoir.equipment import design as chamber_design
from hydra_etudes.m12_reservoir.rect import RectTankInput, SiteInput, site_run, uphill_input
from hydra_etudes.m12_reservoir.rect import design as tank_design
from hydra_etudes.serialize import step_contract

from .model import Track
from .rect_builder import RectSceneBuilder

TRACK_SOURCE = "bilan horaire M11 (simulation sur 24 h, mode automatique)"


def run(demo: Mapping[str, Any] | None = None) -> dict[str, Any]:
    rc = load_config("rect_tank")
    d = dict(demo or rc["demo"])
    given = RectTankInput(**d["tank"]).resolved(rc["defaults"])
    site = SiteInput(**d.get("site", {}))
    tank, steps = tank_design(uphill_input(given, site, rc["defaults"]))
    x = tank.inp
    depth = given.buried_depth_m  # at the tank centre (x.buried_depth_m = uphill wall)
    site_res, st = site_run(tank, site, depth)
    steps += st
    s = (x.L_m - (x.n_cells - 1) * x.e_partition_m) * x.B_m
    ch, st = chamber_design(
        ChamberInput(
            Q_in_m3_s=d["Q_in_m3_s"],
            Q_out_m3_s=d["Q_out_m3_s"],
            S_m2=s,
            Hw_m=x.Hw_m,
            freeboard_m=x.freeboard_m,
            n_cells=x.n_cells,
            V_fire_m3=d["V_fire_m3"],
            floor_depth_m=depth,
        )
    )
    steps += st
    a_wet = wetted_area_rect(x.L_m, x.B_m, x.Hw_m, x.n_cells, x.e_partition_m)
    lt, st = leak_test(a_wet, s, x.Hw_m)
    steps += st
    roof_top = tank.H_m + x.roof_thickness_m
    acc, st = access_items(
        AccessInput(
            inner_height_m=roof_top,
            roof_above_ground_m=max(roof_top - depth, 0.0),
            roof_perimeter_m=2 * (x.L_m + x.B_m + 4 * x.e_wall_m),
            n_cells=x.n_cells,
        )
    )
    steps += st

    # 24 h behaviour (M11), mode AUTO, the tank volume as capacity
    hyd, aep = load_config("hydraulics"), load_config("etude_aep")
    pct = dict(enumerate(hyd["hourly_distribution_pct"][d["hourly_class"]]))
    beh, st = simulate(
        "RECT",
        d["daily_m3"],
        pct,
        d["Q_in_m3_s"] * 3600,
        tank.volume_m3,
        d["v_init_fraction"] * tank.volume_m3,
        aep,
    )
    steps += st
    prefix = "M11.RES.AUTO.RECT"
    track = Track(
        id="level_24h",
        label="Niveau d'eau sur 24 h",
        source=TRACK_SOURCE,
        target="water_c",
        t_h=[float(r.hour) for r in beh.rows],
        values=[r.volume_m3 / s for r in beh.rows],
        unit="m",
        sources=[f"{prefix}.{r.hour:02d}h.V" for r in beh.rows],
    )

    scene = (
        RectSceneBuilder(tank)
        .structure()
        .site(site_res, depth)
        .water()
        .rebar()
        .chamber(ch)
        .access(acc)
        .track(track)
        .build(f"Cuve rectangulaire {x.n_cells} cellule(s), {tank.volume_m3:.0f} m3")
    )
    ids = {s_.id for s_ in steps}
    missing = scene.missing_sources(ids)
    return {
        "meta": {
            "prototype": scene.prototype,
            "missing_sources": missing,
            "track_source": TRACK_SOURCE,
            "texts": load_config("ui_fr")["cuve3d"],
        },
        "scene": scene.model_dump(mode="json"),
        "steps": {s_.id: step_contract(s_) for s_ in steps},
        "summary": {
            "kpi_steps": {
                "volume": "M12.RECT.V",
                "steel": "M12.RECT.steel",
                "settlement": "M12.RECT.SETTLE.s",
                "chamber": "M12.CHAMBER.L",
                "leak": "M12.LEAK.loss",
            },
            "volume_m3": tank.volume_m3,
            "H_m": tank.H_m,
            "K0": tank.K0,
            "steel_kg": tank.steel_kg,
            "concrete_m3": tank.concrete_m3,
            "settlement_mm": tank.settlement_m * 1000,
            "tank_ok": tank.all_ok,
            "chamber": {
                "L_m": ch.L_int_m,
                "W_m": ch.W_int_m,
                "H_m": ch.H_int_m,
                "ok": ch.all_ok,
                "boq": [b.model_dump() for b in ch.boq],
            },
            "leak_test": lt.model_dump(),
            "site": site_res.model_dump(mode="json"),
            "access": [i.model_dump() for i in acc.items],
            "checks": {
                "n": sum(1 for s_ in steps if s_.check),
                "failed": [s_.id for s_ in steps if s_.check and not s_.check.ok],
            },
        },
    }


@cache
def demo_contract() -> dict[str, Any]:
    """The demo study, computed once per process (FEM about 15 s)."""
    return run()
