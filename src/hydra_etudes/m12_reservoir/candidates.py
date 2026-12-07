"""Type candidates of a new reservoir (spec_M12_nouveau_reservoir §0 step 4).
PROTOTYPE, not for construction.

Four types: ground circular, semi-buried circular, elevated on a shaft, elevated on columns +
bracing rings (4 / 6 / 8 columns, vertical or inclined). Each one is feasible or not, with its
reasons in French (sentences of config/reservoir_selection.yaml `reasons`) and the config keys of
the rules applied:
- ground types: radier level available >= required (margins of the levels, step 3); semi-buried:
  groundwater depth >= burial + margin;
- elevated types: Hs > 0, tower H = max(Hs, H_min) <= H_max;
- every type: volume <= V_max, footprint k x S (S = plan area of M1) <= available area (if given),
  2 cells only for the ground types;
- columns: one variant per count (columns.yaml n_columns_allowed) and batter, bracing levels
  k = ceil(H / panel_max) - 1 <= columns.yaml bracing_levels_max, volume <= V_max of the count;
- owner's preference: a feasible preferred type sets the others aside (`retained`); an infeasible
  one is said and every feasible type is kept.
Steps M12.TYPE.* (section 12.4); no Check: a type that is not feasible is not a failed verification.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir.intake import ReservoirProject
from hydra_etudes.m12_reservoir.levels import LevelsResult
from hydra_etudes.m12_reservoir.need import NeedResult
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "12.4"
REF = "spec_M12 §0 étape 4"
TypeName = Literal["ground", "semi_buried", "shaft", "columns"]
ELEVATED = ("shaft", "columns")


class ColumnsVariant(BaseModel):
    n_columns: int
    batter: float
    bracing_levels: int
    feasible: bool
    reason: str


class TypeOption(BaseModel):
    type: TypeName
    label: str
    feasible: bool  # technically
    retained: bool  # feasible and not set aside by the owner's preference
    reasons: list[str]
    rules: list[str]  # config keys of the rules applied
    tower_height_m: float | None = None  # elevated types
    burial_m: float | None = None  # ground types
    columns_variants: list[ColumnsVariant] = []


class TypesResult(BaseModel):
    options: list[TypeOption]
    feasible: list[str]
    retained: list[str]
    preference: str
    warnings: list[str]

    def option(self, name: str) -> TypeOption:
        return next(o for o in self.options if o.type == name)


def run(
    project: ReservoirProject,
    need: NeedResult,
    levels: LevelsResult,
    cfgs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[TypesResult, list[CalcStep]]:
    cfgs = cfgs or {}
    sel = cfgs.get("reservoir_selection") or load_config("reservoir_selection")
    col = cfgs.get("columns") or load_config("columns")
    tcfg, say = sel["types"], sel["reasons"]
    rec = Recorder("M12.TYPE", REF)
    V = need.V_adopted_m3
    S = need.hydraulics.levels.S_m2 if need.hydraulics.levels else None
    area = project.value("surface_disponible_m2")
    nappe = float(project.value("nappe_profondeur_m"))
    options: list[TypeOption] = []

    for t in tcfg["order"]:
        c = tcfg[t]
        key = f"reservoir_selection.types.{t}"
        reasons: list[str] = []
        rules: list[str] = []
        ok = True
        H: float | None = None
        burial: float | None = None
        variants: list[ColumnsVariant] = []
        if t in ("ground", "semi_buried"):
            burial = levels.burial_m[t]
            m = levels.margin_m[t]
            rules.append(f"M12.LEV.marge.{t} >= 0 (ground_tank.buried_depth_m.{t})")
            fmt = {"Cr_dispo": levels.Cr_available_m[t], "Cr": levels.Cr_m, "marge": m,
                   "manque": -m}  # fmt: skip
            if m >= 0:
                reasons.append(say["ground_ok"].format(**fmt))
            else:
                ok = False
                reasons.append(say["ground_low"].format(**fmt))
            if t == "semi_buried":
                lim = rec(
                    f"{t}.nappe_lim", SECTION, "Profondeur minimale de la nappe (semi-enterré)",
                    "z_lim = e + m_n", {"e": burial, "m_n": c["groundwater_margin_m"]},
                    lambda e, m_n: e + m_n, "m",
                    f"ground_tank.buried_depth_m.{t} ; {key}.groundwater_margin_m (DEMO)",
                )  # fmt: skip
                rules.append(f"nappe >= z_lim ({key}.groundwater_margin_m)")
                if nappe < lim:
                    ok = False
                    reasons.append(say["groundwater_high"].format(
                        nappe=nappe, limite=lim, e=burial, m=c["groundwater_margin_m"],
                    ))  # fmt: skip
        else:
            Hs = levels.Hs_m
            rules.append(f"Hs > 0 ; H <= {key}.max_tower_height_m")
            H = rec(
                f"{t}.H", SECTION, f"Hauteur de la tour ({c['label']})", "H = max(Hs, H_min)",
                {"Hs": Hs, "H_min": c["min_tower_height_m"]}, lambda Hs, H_min: max(Hs, H_min),
                "m", f"M1.LEV.Hs ; {key}.min_tower_height_m (DEMO)",
            )  # fmt: skip
            if Hs <= 0:
                ok = False
                reasons.append(say["elevated_not_needed"].format(Hs=Hs))
            elif H > c["max_tower_height_m"]:
                ok = False
                reasons.append(say["elevated_too_high"].format(H=H, H_max=c["max_tower_height_m"]))
            else:
                reasons.append(say["elevated_ok"].format(Hs=Hs, H=H, H_max=c["max_tower_height_m"]))
                if H > Hs:
                    reasons.append(say["elevated_min_height"].format(Hs=Hs, H=H))
        # volume
        rules.append(f"V_u <= {key}.max_volume_m3")
        if V > c["max_volume_m3"]:
            ok = False
            reasons.append(say["volume_too_large"].format(V=V, V_max=c["max_volume_m3"]))
        # footprint
        if area is not None and S is not None:
            A = rec(
                f"{t}.A", SECTION, f"Emprise nécessaire ({c['label']})", "A = k * S",
                {"k": c["footprint_factor"], "S": S}, lambda k, S: k * S, "m2",
                f"{key}.footprint_factor (DEMO) ; M1.LEV.S",
            )  # fmt: skip
            rules.append(f"A <= surface disponible ({key}.footprint_factor)")
            if A > float(area):
                ok = False
                reasons.append(say["footprint_small"].format(A=A, A_dispo=float(area)))
            else:
                reasons.append(say["footprint_ok"].format(A=A, A_dispo=float(area)))
        # cells
        if need.n_cells == 2 and t not in tcfg["two_cells_types"]:
            ok = False
            rules.append("reservoir_selection.types.two_cells_types")
            reasons.append(say["two_cells"])
        # columns variants
        if t == "columns" and H is not None and ok:
            panel = float(c["bracing_panel_max_m"])
            k = rec(
                f"{t}.k", SECTION, "Niveaux de ceintures entre la base et la cuve",
                "k = max(0, ceil(H / l_max) - 1)", {"H": H, "l_max": panel},
                lambda H, l_max: max(0, math.ceil(H / l_max - 1e-9) - 1), "-",
                f"{key}.bracing_panel_max_m (DEMO)",
            )  # fmt: skip
            k_max = int(col["bracing_levels_max"])
            for n in col["n_columns_allowed"]:
                v_max = float(c["max_volume_m3_by_n"][n])
                for b in c["batters"]:
                    incl = say["vertical"] if b == 0 else say["inclined"].format(batter=b)
                    if V > v_max:
                        vok, why = False, say["columns_variant_volume"].format(
                            n=n, V=V, V_max=v_max)  # fmt: skip
                    elif k > k_max:
                        vok, why = False, say["columns_variant_bracing"].format(
                            n=n, k=k, k_max=k_max)  # fmt: skip
                    else:
                        vok, why = True, say["columns_variant_ok"].format(
                            n=n, inclinaison=incl, k=k, panel=panel)  # fmt: skip
                    variants.append(ColumnsVariant(
                        n_columns=int(n), batter=float(b), bracing_levels=int(k), feasible=vok,
                        reason=why,
                    ))  # fmt: skip
            rules.append(f"{key}.max_volume_m3_by_n ; columns.bracing_levels_max")
            if not any(v.feasible for v in variants):
                ok = False
                reasons.append(variants[0].reason)
        options.append(TypeOption(
            type=t, label=c["label"], feasible=ok, retained=ok, reasons=reasons, rules=rules,
            tower_height_m=H, burial_m=burial, columns_variants=variants,
        ))  # fmt: skip

    # owner's preference
    pref = str(project.value("type_souhaite") or "auto")
    warnings: list[str] = []
    labels = {o.type: o.label for o in options}
    if pref != "auto":
        chosen = next(o for o in options if o.type == pref)
        if chosen.feasible:
            for o in options:
                if o.type != pref and o.feasible:
                    o.retained = False
                    o.reasons.append(say["preference_other"].format(pref=labels[pref]))
        else:
            warnings.append(say["preference_infeasible"].format(pref=labels[pref]))
    feasible = [o.type for o in options if o.feasible]
    retained = [o.type for o in options if o.retained]
    for o in options:
        rec.info(
            f"{o.type}.verdict", SECTION, f"Type : {o.label}",
            ("retenu" if o.retained else "faisable, écarté" if o.feasible else "non faisable")
            + " : " + " ".join(o.reasons),
            " ; ".join(o.rules),
        )  # fmt: skip
    return TypesResult(
        options=options, feasible=feasible, retained=retained, preference=pref, warnings=warnings
    ), rec.steps
