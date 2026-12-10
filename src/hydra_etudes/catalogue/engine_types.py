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


class _Circular(ReservoirType):
    key: ClassVar[str]

    def geometry_args(self, x: Mapping[str, Any]) -> dict[str, Any]:
        return {}

    def run(self, x: Mapping[str, Any], rules: Mapping[str, Any]) -> TypeResult:
        from hydra_etudes import m2_geometry as m2
        from hydra_etudes.design_loop import design_structure

        support = cfg()["types"][self.key]["support_type"]
        geo = m2.GeometryInput(V_m3=x["V_m3"], support_type=support, **self.geometry_args(x))
        d = design_structure(
            geo, ag_g=x["ag_g"], soil_class=x["soil_class"], q_adm_kpa=x["q_adm_kpa"]
        )
        g = d.geometry
        rows = [Row("Volume utile", x["V_m3"], "m3")]
        for label, attr, unit in (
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


@register_type
class RectSol(ReservoirType):
    key = "rect_sol"

    def run(self, x: Mapping[str, Any], rules: Mapping[str, Any]) -> TypeResult:
        from hydra_etudes.m12_reservoir.rect.tank import RectTankInput, design

        res, steps = design(
            RectTankInput(
                L_m=x["L_m"],
                B_m=x["B_m"],
                Hw_m=x["Hw_m"],
                n_cells=x["n_cells"],
                buried_depth_m=x["buried_depth_m"],
            )
        )
        rows = [
            Row("Volume utile", res.volume_m3, "m3", "M12.RECT.V"),
            Row("Hauteur des voiles", res.H_m, "m", "M12.RECT.H"),
            Row("Béton", res.concrete_m3, "m3"),
            Row("Acier", res.steel_kg, "kg"),
            Row("Tassement", res.settlement_m, "m"),
        ]
        return TypeResult(steps=steps, rows=rows)
