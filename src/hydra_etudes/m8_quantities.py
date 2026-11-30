"""M8: bill of quantities (concrete, steel) -> quantities.xlsx (spec_outputs §3).

`quantities()` is pure and reads only StudyResult.results (M2 element volumes, M5/M6
steel weights). The workbook keeps the data as values and every derived figure
(weights, totals, ratios, group subtotals) as real Excel formulas.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel

from hydra_etudes.models import StudyResult
from hydra_etudes.report_xlsx import new_workbook, write_table


class ConcreteRow(BaseModel):
    element: str
    group: str
    volume_m3: float
    unit_weight_kn_m3: float

    @property
    def weight_kn(self) -> float:
        return self.volume_m3 * self.unit_weight_kn_m3


class SteelRow(BaseModel):
    module: str
    element: str
    bars: str
    As_prov_cm2: float
    steel_kg: float


class Quantities(BaseModel):
    concrete: list[ConcreteRow]
    steel: list[SteelRow]
    concrete_m3: float
    steel_kg: float

    @property
    def ratio_kg_m3(self) -> float:
        return self.steel_kg / self.concrete_m3 if self.concrete_m3 else 0.0

    def by_group(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for r in self.concrete:
            out[r.group] = out.get(r.group, 0.0) + r.volume_m3
        return out


def quantities(results: dict[str, Any]) -> Quantities:
    gamma = results["hypotheses"]["concrete_unit_weight_kn_m3"]
    concrete = [
        ConcreteRow(
            element=e["name"], group=e["group"], volume_m3=e["volume_m3"], unit_weight_kn_m3=gamma
        )
        for e in results["M2"]["elements"]
    ]
    steel = [
        SteelRow(
            module=m,
            element=e["element"],
            bars=e["bars"]["label"],
            As_prov_cm2=e["bars"]["As_prov_m2"] * 1e4,
            steel_kg=e["steel_kg"],
        )
        for m, key in (("M5", "elements"), ("M6", "steel"))
        for e in results[m][key]
    ]
    return Quantities(
        concrete=concrete,
        steel=steel,
        concrete_m3=sum(r.volume_m3 for r in concrete),
        steel_kg=sum(r.steel_kg for r in steel),
    )


def write_xlsx(study: StudyResult, path: Path) -> Path:
    q = quantities(study.results)
    wb = new_workbook()
    sm = wb.create_sheet("Summary")

    wc = wb.create_sheet("Concrete")
    last_c = write_table(
        wc,
        ("Element", "Group", "Volume [m3]", "Unit weight [kN/m3]"),
        [(r.element, r.group, r.volume_m3, r.unit_weight_kn_m3) for r in q.concrete],
        [("Weight [kN]", lambda r: f"=C{r}*D{r}")],
    )
    wc.append(["TOTAL", "", f"=SUM(C2:C{last_c})", "", f"=SUM(E2:E{last_c})"])
    tot_c = last_c + 1

    ws = wb.create_sheet("Steel")
    last_s = write_table(
        ws,
        ("Module", "Element", "Bars", "As prov [cm² or cm²/m]", "Steel [kg]"),
        [(r.module, r.element, r.bars, r.As_prov_cm2, r.steel_kg) for r in q.steel],
    )
    ws.append(["TOTAL", "", "", "", f"=SUM(E2:E{last_s})"])
    tot_s = last_s + 1
    ws.column_dimensions["B"].width = 40
    ws.column_dimensions["C"].width = 30

    rows: list[tuple[str, str, str]] = [
        ("Concrete [m3]", f"=Concrete!C{tot_c}", "sum of Concrete"),
        ("Concrete weight [kN]", f"=Concrete!E{tot_c}", "sum of Concrete"),
        ("Steel [kg]", f"=Steel!E{tot_s}", "sum of Steel"),
        ("Steel [t]", "=B4/1000", "1 t = 1000 kg"),
        ("Steel ratio [kg/m3]", "=B4/B2", "steel / concrete"),
    ]
    for group in q.by_group():
        rows.append(
            (
                f"Concrete, {group} [m3]",
                f'=SUMIF(Concrete!B2:B{last_c},"{group}",Concrete!C2:C{last_c})',
                "SUMIF on Concrete",
            )
        )
    for module in dict.fromkeys(r.module for r in q.steel):
        rows.append(
            (
                f"Steel, {module} [kg]",
                f'=SUMIF(Steel!A2:A{last_s},"{module}",Steel!E2:E{last_s})',
                "SUMIF on Steel",
            )
        )
    write_table(sm, ("Item", "Value", "Formula"), rows)
    sm.column_dimensions["A"].width = 30
    wb.save(path)
    return path
