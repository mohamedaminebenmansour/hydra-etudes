"""Access and safety items of a tank (reservoir plan R3). PROTOTYPE, not for construction.

`run(inp)` -> (AccessResult, steps M12.ACCESS.*): inner ladders (one per cell), outer ladder to
the roof with its cage and rest landings (ISO 14122-4), roof guard rails (ISO 14122-3), hatches,
vents, lightning protection (elevated tanks, EN 62305 risk check). Each item is a priced line of
the bill of quantities. Config: access_safety.yaml.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from hydra_etudes.config import load_config
from hydra_etudes.trace import CalcStep, Recorder

SEC = "11.12"


class AccessInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inner_height_m: float = Field(gt=0, description="Floor to roof top (inner ladder climb).")
    roof_above_ground_m: float = Field(ge=0, description="Roof top above the ground outside.")
    roof_perimeter_m: float = Field(gt=0)
    n_cells: int = Field(default=1, ge=1, le=2)
    elevated: bool = False


class AccessItem(BaseModel):
    key: str
    label: str
    quantity: float
    unit: str


class AccessResult(BaseModel):
    items: list[AccessItem]
    outer_cage: bool
    guard_rail: bool


def ladder_length(climb_m: float, above_m: float) -> float:
    return climb_m + above_m


def run(
    inp: AccessInput, *, cfgs: Mapping[str, Mapping[str, Any]] | None = None
) -> tuple[AccessResult, list[CalcStep]]:
    c = (cfgs or {}).get("access_safety") or load_config("access_safety")
    rec = Recorder("M12", "access_safety.yaml (ISO 14122-3 / -4, EN 62305)")
    ld = c["ladder"]
    items: list[AccessItem] = []
    n_in = inp.n_cells if ld["inner_per_cell"] else 1
    l_in = rec(
        "ACCESS.L_in",
        SEC,
        "Échelle intérieure (par cuve)",
        "L = H + a",
        {"H": inp.inner_height_m, "a": ld["above_landing_m"]},
        lambda H, a: ladder_length(H, a),
        "m",
    )
    items.append(
        AccessItem(
            key="ladder_inner", label="échelle intérieure inox", quantity=n_in * l_in, unit="m"
        )
    )
    cage = False
    if inp.roof_above_ground_m > 0:
        l_out = rec(
            "ACCESS.L_out",
            SEC,
            "Échelle extérieure (sol -> toiture)",
            "L = h + a",
            {"h": inp.roof_above_ground_m, "a": ld["above_landing_m"]},
            lambda h, a: ladder_length(h, a),
            "m",
        )
        items.append(
            AccessItem(
                key="ladder_outer", label="échelle extérieure galvanisée", quantity=l_out, unit="m"
            )
        )
        cage = inp.roof_above_ground_m > ld["cage_from_m"]
        rec.info(
            "ACCESS.cage",
            SEC,
            "Crinoline de l'échelle extérieure",
            (
                f"oui: montée {inp.roof_above_ground_m:.2f} m > {ld['cage_from_m']:.1f} m"
                if cage
                else "non: montée courte"
            ),
            "ISO 14122-4",
        )
        if cage:
            l_cage = rec(
                "ACCESS.L_cage",
                SEC,
                "Longueur de crinoline",
                "L_c = L - s",
                {"L": l_out, "s": ld["cage_start_m"]},
                lambda L, s: max(L - s, 0.0),
                "m",
                "ISO 14122-4",
            )
            items.append(AccessItem(key="cage", label="crinoline", quantity=l_cage, unit="m"))
            n_land = rec(
                "ACCESS.n_landing",
                SEC,
                "Paliers de repos",
                "n = ceil(h / s) - 1",
                {"h": inp.roof_above_ground_m, "s": ld["rest_landing_every_m"]},
                lambda h, s: max(math.ceil(h / s) - 1, 0),
                "-",
                "ISO 14122-4",
            )
            if n_land:
                items.append(
                    AccessItem(key="landing", label="palier de repos", quantity=n_land, unit="u")
                )
    gr = c["guard_rail"]
    rail = inp.roof_above_ground_m > gr["from_fall_m"]
    if rail:
        l_r = rec(
            "ACCESS.L_rail",
            SEC,
            f"Garde-corps de toiture (h = {gr['height_m']:.2f} m)",
            "L = P",
            {"P": inp.roof_perimeter_m},
            lambda P: P,
            "m",
            "ISO 14122-3",
        )
        items.append(AccessItem(key="guard_rail", label="garde-corps", quantity=l_r, unit="m"))
    items.append(
        AccessItem(
            key="hatch",
            label="trappe d'accès verrouillable",
            quantity=c["hatch_per_cell"] * inp.n_cells,
            unit="u",
        )
    )
    items.append(
        AccessItem(
            key="vent",
            label="ventilation col de cygne + grillage",
            quantity=c["vents_per_cell"] * inp.n_cells,
            unit="u",
        )
    )
    lp = c["lightning"]
    if inp.elevated or not lp["elevated_only"]:
        items.append(
            AccessItem(
                key="lightning",
                label="paratonnerre + descentes",
                quantity=lp["down_conductors"],
                unit="u",
            )
        )
        rec.info(
            "ACCESS.lightning",
            SEC,
            "Protection foudre",
            "à confirmer par l'analyse de risque EN 62305",
            "EN 62305-2",
        )
    rec.info(
        "ACCESS.items",
        SEC,
        "Équipements d'accès et de sécurité (métré)",
        "; ".join(f"{i.label} {i.quantity:g} {i.unit}" for i in items),
    )
    return AccessResult(items=items, outer_cage=cage, guard_rail=rail), rec.steps
