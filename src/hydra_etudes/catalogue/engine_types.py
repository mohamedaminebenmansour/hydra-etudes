"""Types designed by the existing tank engine, wrapped as catalogue plug-ins (Adapter).

Circular tanks (ground, semi-buried, shaft, columns): design_loop.design_structure (M2-M6 with
resizing); rectangular ground tank: m12_reservoir/rect/tank.design. The engine records its own
steps; the wrapper only builds its input from the form and picks the key results.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

from hydra_etudes.catalogue.base import (
    ReservoirType,
    Row,
    TypeResult,
    cfg,
    register_type,
)

IMPOSED = {"D_impose_m": "D_m", "Hw_impose_m": "Hw_m", "e_paroi_impose_m": "e_wall_m"}


def imposed(x: Mapping[str, Any]) -> dict[str, Any]:
    """Geometry read on a plan (> 0) instead of the M2 sizing rules: check of a signed design."""
    return {arg: float(x[k]) for k, arg in IMPOSED.items() if float(x.get(k) or 0.0) > 0.0}


class _Circular(ReservoirType):
    key: ClassVar[str]

    def geometry_args(self, x: Mapping[str, Any]) -> dict[str, Any]:
        return {}

    def run(self, x: Mapping[str, Any], rules: Mapping[str, Any]) -> TypeResult:
        from hydra_etudes import m2_geometry as m2
        from hydra_etudes.design_loop import design_structure

        support = cfg()["types"][self.key]["support_type"]
        geo = m2.GeometryInput(
            V_m3=x["V_m3"], support_type=support, **imposed(x), **self.geometry_args(x)
        )
        d = design_structure(
            geo, ag_g=x["ag_g"], soil_class=x["soil_class"], q_adm_kpa=x["q_adm_kpa"]
        )
        g = d.geometry
        rows = [Row("Volume utile demandé", x["V_m3"], "m3")]
        for label, attr, unit in (
            ("Volume utile obtenu", "V_useful_m3", "m3"),
            ("Diamètre intérieur", "D_m", "m"),
            ("Hauteur d'eau", "Hw_m", "m"),
            ("Épaisseur de paroi", "e_wall_m", "m"),
        ):
            val = getattr(g, attr, None)
            if val is not None:
                rows.append(Row(label, val, unit))
        notes = (
            [] if d.converged else ["Le dimensionnement n'a pas convergé : voir les vérifications."]
        )
        rows.append(Row("Itérations de dimensionnement", len(d.iterations), ""))
        return TypeResult(steps=list(d.steps), rows=rows, notes=notes)


@register_type
class SolCirculaire(_Circular):
    key = "sol_circulaire"


@register_type
class SemiEnterre(_Circular):
    key = "semi_enterre"

    def geometry_args(self, x: Mapping[str, Any]) -> dict[str, Any]:
        return {"buried_depth_m": x["buried_depth_m"]}


@register_type
class ChateauFut(_Circular):
    key = "chateau_fut"

    def geometry_args(self, x: Mapping[str, Any]) -> dict[str, Any]:
        return {"tower_height_m": x["tower_height_m"]}


@register_type
class ChateauPoteaux(_Circular):
    key = "chateau_poteaux"

    def geometry_args(self, x: Mapping[str, Any]) -> dict[str, Any]:
        return {"tower_height_m": x["tower_height_m"], "n_columns": x["n_columns"]}


def rect_with_slabs(
    inp: Any,
    cover_m: float = 0.0,
    raft_depth_m: float | None = None,
    groundwater_depth_m: float | None = None,
) -> tuple[list[Any], list[Row], bool]:
    """Walls (tank.design), then roof slab and raft (slabs.design_slabs): steps, rows, all ok."""
    from hydra_etudes.m12_reservoir.rect.slabs import design_slabs
    from hydra_etudes.m12_reservoir.rect.tank import design

    res, steps = design(inp)
    sl, s2 = design_slabs(
        res, cover_m, raft_depth_m=raft_depth_m, groundwater_depth_m=groundwater_depth_m
    )
    rows = [
        Row("Volume utile", res.volume_m3, "m3", "M12.RECT.V"),
        Row("Hauteur des voiles", res.H_m, "m", "M12.RECT.H"),
        Row("Béton", res.concrete_m3, "m3", "M12.RECT.Vc"),
        Row("Acier des voiles", res.steel_kg, "kg", "M12.RECT.steel"),
        Row("Acier couverture + radier", sl.steel_kg, "kg", "M12.RSLAB.steel"),
        Row("Contrainte sous radier (plein)", sl.q_bearing_kpa, "kPa", "M12.RSLAB.q_full"),
        Row("Tassement", res.settlement_m, "m", "M12.RECT.SETTLE.s"),
    ]
    if sl.fs_uplift is not None:
        rows.append(Row("Sécurité au soulèvement", sl.fs_uplift, "-", "M12.RSLAB.FS_up"))
    return steps + s2, rows, res.all_ok and sl.all_ok


@register_type
class RectSol(ReservoirType):
    key = "rect_sol"

    def run(self, x: Mapping[str, Any], rules: Mapping[str, Any]) -> TypeResult:
        from hydra_etudes.m12_reservoir.rect.tank import RectTankInput

        steps, rows, _ = rect_with_slabs(
            RectTankInput(
                L_m=x["L_m"],
                B_m=x["B_m"],
                Hw_m=x["Hw_m"],
                n_cells=x["n_cells"],
                buried_depth_m=x["buried_depth_m"],
            )
        )
        return TypeResult(steps=steps, rows=rows)


@register_type
class RectEnterre(ReservoirType):
    """Fully buried: the earth reaches the roof top and covers it (cover_m). The walls see the
    earth over their whole height plus, at their top, the weight of the roof slab and of the cover
    as a surcharge (q_eq = q + gamma_s (t_c + h_c)); the groundwater depth is then counted from the
    wall top. The raft and the uplift use the depths from the natural ground."""

    key = "rect_enterre"

    def run(self, x: Mapping[str, Any], rules: Mapping[str, Any]) -> TypeResult:
        from hydra_etudes.config import load_config
        from hydra_etudes.m12_reservoir.rect.tank import RectTankInput
        from hydra_etudes.trace import Recorder

        rc = load_config("rect_tank")
        d = rc["defaults"]
        rec = Recorder("CAT", "catalogue.yaml rect_enterre (DEMO)")
        h = rec(
            "ENT.H",
            "2.3",
            "Hauteur des voiles",
            "H = Hw + f",
            {"Hw": x["Hw_m"], "f": d["freeboard_m"]},
            lambda Hw, f: Hw + f,
            "m",
        )
        top = rec(
            "ENT.z_top",
            "2.3",
            "Profondeur du dessus des voiles sous le terrain",
            "z_v = t_c + h_c",
            {"t_c": d["roof_thickness_m"], "h_c": x["cover_m"]},
            lambda t_c, h_c: t_c + h_c,
            "m",
        )
        d_r = rec(
            "ENT.d_r",
            "2.3",
            "Profondeur du dessus du radier sous le terrain",
            "d_r = H + z_v",
            {"H": h, "z_v": top},
            lambda H, z_v: H + z_v,
            "m",
        )
        q_eq = rec(
            "ENT.q_eq",
            "2.3",
            "Surcharge en tête des voiles (couverture + terres + q)",
            "q_eq = q + gamma_s * z_v",
            {"q": d["surcharge_kpa"], "gamma_s": rc["soil"]["unit_weight_kn_m3"], "z_v": top},
            lambda q, gamma_s, z_v: q + gamma_s * z_v,
            "kPa",
        )
        d_w_top = rec(
            "ENT.d_w_top",
            "2.3",
            "Profondeur de la nappe sous le dessus des voiles",
            "d_w,v = max(0, d_w - z_v)",
            {"d_w": x["groundwater_depth_m"], "z_v": top},
            lambda d_w, z_v: max(0.0, d_w - z_v),
            "m",
        )
        inp = RectTankInput(
            L_m=x["L_m"],
            B_m=x["B_m"],
            Hw_m=x["Hw_m"],
            n_cells=x["n_cells"],
            buried_depth_m=h,
            surcharge_kpa=q_eq,
            groundwater_depth_m=d_w_top,
        )
        steps, rows, _ = rect_with_slabs(
            inp, x["cover_m"], raft_depth_m=d_r, groundwater_depth_m=x["groundwater_depth_m"]
        )
        return TypeResult(steps=rec.steps + steps, rows=rows)
