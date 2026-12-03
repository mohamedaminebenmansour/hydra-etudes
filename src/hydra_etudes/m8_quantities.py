"""M8: bill of quantities (concrete, steel) -> quantities.xlsx (spec_outputs §3).

`quantities()` is pure and reads only StudyResult.results (M2 element volumes, M5/M6
steel weights). The workbook keeps the data as values and every derived figure
(weights, totals, ratios, group subtotals) as real Excel formulas.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from hydra_etudes.models import StudyResult
from hydra_etudes.report_xlsx import new_workbook, write_table
from hydra_etudes.trace import CalcStep, Recorder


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
    part: str  # M2 element that holds this steel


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
            part=e["part"],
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


class SteelRatio(BaseModel):
    part: str  # M2 element
    volume_m3: float
    steel_kg: float
    ratio_kg_m3: float


def steel_ratios(q: Quantities) -> tuple[list[SteelRatio], float, list[CalcStep]]:
    """Steel per m3 of concrete: one row per M2 element, and the ratio of the whole tower."""
    rec = Recorder("M8", default_reference="M2 volumes, M5 and M6 steel weights")
    rows = []
    for c in q.concrete:
        steel = sum(s.steel_kg for s in q.steel if s.part == c.element)
        ratio = rec(f"RATIO.{c.element}", "11.7", f"Steel ratio, {c.element.replace('_', ' ')}",
                    "rho = M_s / V_c", {"M_s": steel, "V_c": c.volume_m3},
                    lambda M_s, V_c: M_s / V_c, "kg/m3")  # fmt: skip
        rows.append(SteelRatio(part=c.element, volume_m3=c.volume_m3, steel_kg=steel,
                               ratio_kg_m3=ratio))  # fmt: skip
    total = rec("RATIO.total", "11.7", "Steel ratio of the whole tower", "rho = M_s / V_c",
                {"M_s": q.steel_kg, "V_c": q.concrete_m3}, lambda M_s, V_c: M_s / V_c,
                "kg/m3")  # fmt: skip
    return rows, total, rec.steps


class CostResult(BaseModel):
    currency: str
    concrete_m3: float
    steel_kg: float
    cost_concrete: float
    cost_steel: float
    cost_total: float


def cost(q: Quantities, cfg: Mapping[str, Any]) -> tuple[CostResult, list[CalcStep]]:
    """Cost of concrete + steel with the unit prices of costs.yaml (spec_outputs §3)."""
    cur, prices = cfg["currency"], cfg["unit_prices"]
    rec = Recorder("M8", default_reference="costs.yaml unit_prices (DEMO)")
    c_c = rec("COST.concrete", "11.6", "Cost of concrete", "C_c = V_c * p_c",
              {"V_c": q.concrete_m3, "p_c": prices["concrete_per_m3"]},
              lambda V_c, p_c: V_c * p_c, cur)  # fmt: skip
    c_s = rec("COST.steel", "11.6", "Cost of steel", "C_s = M_s * p_s",
              {"M_s": q.steel_kg, "p_s": prices["steel_per_kg"]},
              lambda M_s, p_s: M_s * p_s, cur)  # fmt: skip
    total = rec("COST.total", "11.6", "Cost of concrete and steel", "C = C_c + C_s",
                {"C_c": c_c, "C_s": c_s}, lambda C_c, C_s: C_c + C_s, cur,
                note="Excluded: formwork, earthworks, waterproofing, pipes, equipment, "
                     "site installation, taxes.")  # fmt: skip
    return CostResult(currency=cur, concrete_m3=q.concrete_m3, steel_kg=q.steel_kg,
                      cost_concrete=c_c, cost_steel=c_s, cost_total=total), rec.steps  # fmt: skip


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
