"""Excel reports rapport_epanet.xlsx and structure_results.xlsx (spec_outputs §4).

Values come from StudyResult.results / trace (SI; display conversions here only).
Derived columns, totals and statuses are real Excel formulas.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from hydra_etudes.config import load_config
from hydra_etudes.models import StudyResult

HEAD_FONT = Font(bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F4E79")
# formula column: header + builder(row number) -> "=..." ; uses column letters of the sheet
FormulaCol = tuple[str, Callable[[int], str]]


def new_workbook() -> Workbook:
    wb = Workbook()
    wb.remove(wb.active)
    wb.calculation.fullCalcOnLoad = True  # Excel computes the formulas on opening
    return wb


def col(ws: Worksheet, header: str) -> str:
    """Column letter of a header written by write_table."""
    for c in ws[1]:
        if c.value == header:
            return get_column_letter(c.column)
    raise KeyError(header)


def write_table(
    ws: Worksheet,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    formulas: Sequence[FormulaCol] = (),
) -> int:
    """Header row 1, data from row 2, then formula columns. Returns the last data row."""
    all_heads = [*headers, *(h for h, _ in formulas)]
    ws.append(all_heads)
    for c in ws[1]:
        c.font, c.fill = HEAD_FONT, HEAD_FILL
    for r, row in enumerate(rows, start=2):
        values = [*row, *(f(r) for _, f in formulas)]
        ws.append(values)
    for i, h in enumerate(all_heads, start=1):
        ws.column_dimensions[get_column_letter(i)].width = max(10, min(45, len(str(h)) + 4))
    ws.freeze_panes = "A2"
    notice = load_config("outputs")["notice"]
    mark = ws.cell(1, len(all_heads) + 2, notice)  # beside the table: no row is moved
    mark.font = Font(bold=True, color="C00000")
    ws.oddHeader.center.text = notice
    return len(rows) + 1


def engine_status(oks: Sequence[bool]) -> FormulaCol:
    """Column with the verdict of the engine: all the checks of the row, not only one formula."""
    return ("All checks (engine)", lambda r: "OK" if oks[r - 2] else "NOT OK")


def status(cond: str) -> str:
    return f'=IF({cond},"OK","NOT OK")'


# --------------------------------------------------------------------------- #
# rapport_epanet.xlsx
# --------------------------------------------------------------------------- #

NODE_HEADS = ("Node", "Elevation [m]", "Demand [L/s]", "Head [m]", "Pressure [m]")


def _nodes(ws: Worksheet, nodes: list[dict[str, Any]]) -> int:
    rows = [
        (n["id"], n["elevation_m"], n["demand_l_s"], n["head_m"], n["pressure_m"]) for n in nodes
    ]
    return write_table(
        ws,
        NODE_HEADS,
        rows,
        [("Status", lambda r: status(f"AND(E{r}>=Summary!$B$2,E{r}<=Summary!$B$3)"))],
    )


def write_epanet(study: StudyResult, path: Path) -> Path:
    e = study.results["M1b"]
    wb = new_workbook()
    sm = wb.create_sheet("Summary")
    peak, low = wb.create_sheet("Nodes_peak"), wb.create_sheet("Nodes_min")
    n_peak, n_low = _nodes(peak, e["nodes_peak"]), _nodes(low, e["nodes_min"])
    lk = wb.create_sheet("Links_peak")
    n_lk = write_table(
        lk,
        (
            "Link",
            "Material",
            "Length [m]",
            "DN [mm]",
            "Flow [L/s]",
            "Velocity [m/s]",
            "Head loss [m/km]",
        ),  # fmt: skip
        [
            (
                x["id"],
                x["material"],
                x["length_m"],
                x["DN_mm"],
                x["flow_l_s"],
                x["velocity_m_s"],
                x["headloss_m_per_km"],
            )  # fmt: skip
            for x in e["links_peak"]
        ],
        [("Head loss [m]", lambda r: f"=C{r}*G{r}/1000")],
    )
    tl = wb.create_sheet("Tank_level")
    n_tl = write_table(tl, ("Time [h]", "Level [m]"), e["tank_level_series"])

    rng = f"Nodes_peak!E2:E{n_peak}"
    rng_low = f"Nodes_min!E2:E{n_low}"
    rows: list[tuple[str, Any, str]] = [
        ("Pmin [m]", e["p_min_m"], "epanet.yaml"),
        ("Pmax [m]", e["p_max_m"], "epanet.yaml"),
        ("Source", e["source_type"], ""),
        ("Junctions", e["n_junctions"], ""),
        ("Tank floor elevation [m]", e["tank_elevation_m"], "M1"),
        ("Tank diameter [m]", e["tank_diameter_m"], "M2"),
        ("Water depth Hw [m]", e["Hw_m"], "M2"),
        ("Peak hour [h]", e["peak_hour"], ""),
        ("Min pressure at peak [m]", f"=MIN({rng})", "formula"),
        ("Max pressure at min demand [m]", f"=MAX({rng_low})", "formula"),
        ("Nodes below Pmin at peak", f'=COUNTIF({rng},"<"&B2)', "formula"),
        ("Nodes above Pmax at min demand", f'=COUNTIF({rng_low},">"&B3)', "formula"),
        ("Max velocity [m/s]", f"=MAX(Links_peak!F2:F{n_lk})", "formula"),
        ("Tank level min [m]", f"=MIN(Tank_level!B2:B{n_tl})", "formula"),
        ("Tank level max [m]", f"=MAX(Tank_level!B2:B{n_tl})", "formula"),
        ("Worst pressure node (engine)", e["worst_pressure_node"], "M1b"),
        ("Worst velocity link (engine)", e["worst_velocity_link"], "M1b"),
        # the sheets above hold the peak and lowest-demand hours only, the checks cover all hours
        ("Lowest pressure, all hours [m]", e["worst_pressure_m"], "M1b"),
        ("Highest pressure, all hours [m]", e["max_pressure_m"], "M1b"),
        ("Highest velocity, all hours [m/s]", e["worst_velocity_m_s"], "M1b"),
        ("Checks NOT OK (engine)", sum(not s.ok for s in study.trace.checks()
                                       if s.module == "M1b"), "M1b"),
    ]
    write_table(sm, ("Item", "Value", "Source"), rows)
    sm.column_dimensions["A"].width = 34
    wb.save(path)
    return path


# --------------------------------------------------------------------------- #
# structure_results.xlsx
# --------------------------------------------------------------------------- #

SECTION_HEADS = ("Combination", "Type", "Case", "z [m]", "x [m]", "N [kN]", "V [kN]",
                 "M [kNm]")  # fmt: skip


def _section_rows(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            r["combination"],
            r["type"],
            r["case"],
            r["z_m"],
            r["x_m"],
            r["N_kn"],
            r["V_kn"],
            r["M_knm"],
        )  # fmt: skip
        for r in rows
    ]


def write_structure(study: StudyResult, path: Path) -> Path:
    res = study.results
    wb = new_workbook()

    ws = wb.create_sheet("Combinations")
    write_table(
        ws,
        (
            "Combination",
            "Type",
            "Case",
            "N shaft base [kN]",
            "V shaft base [kN]",
            "M shaft base [kNm]",
            "N raft [kN]",
            "V raft [kN]",
            "M raft [kNm]",
        ),  # fmt: skip
        [
            (
                c["name"],
                c["type"],
                c["case"],
                c["N_shaft_base_kn"],
                c["V_shaft_base_kn"],
                c["M_shaft_base_knm"],
                c["N_raft_kn"],
                c["V_raft_kn"],
                c["M_raft_knm"],
            )  # fmt: skip
            for c in res["M3"]["combinations"]
        ],
        [("e raft = M/N [m]", lambda r: f"=IF(G{r}=0,0,I{r}/G{r})")],
    )

    ws = wb.create_sheet("Shaft_NVM")
    write_table(ws, SECTION_HEADS, _section_rows(res["M4"]["table"]))
    ws = wb.create_sheet("Shaft_base")
    write_table(ws, SECTION_HEADS, _section_rows(res["M4"]["base"]))

    ws = wb.create_sheet("FE_check")
    write_table(
        ws,
        (
            "Combination",
            "Case",
            "N statics [kN]",
            "N FE [kN]",
            "V statics [kN]",
            "V FE [kN]",
            "M statics [kNm]",
            "M FE [kNm]",
        ),  # fmt: skip
        [
            (
                f["combination"],
                f["case"],
                f["N_statics_kn"],
                f["N_fe_kn"],
                f["V_statics_kn"],
                f["V_fe_kn"],
                f["M_statics_knm"],
                f["M_fe_knm"],
            )  # fmt: skip
            for f in res["M4"]["fe_check"]
        ],
        [
            ("dN [%]", lambda r: f"=IF(C{r}=0,0,(D{r}-C{r})/ABS(C{r})*100)"),
            ("dM [%]", lambda r: f"=IF(G{r}=0,0,(H{r}-G{r})/ABS(G{r})*100)"),
        ],
    )

    ws = wb.create_sheet("Soil")
    write_table(
        ws,
        (
            "Combination",
            "Type",
            "Case",
            "N [kN]",
            "V [kN]",
            "M [kNm]",
            "e [m]",
            "sigma max [kPa]",
            "sigma min [kPa]",
            "sigma 3/4 [kPa]",
            "sigma ref [kPa]",
            "q allowed [kPa]",
            "FS overturning",
            "FS sliding",
        ),  # fmt: skip
        [
            (
                s["combination"],
                s["type"],
                s["case"],
                s["N_kn"],
                s["V_kn"],
                s["M_knm"],
                s["e_m"],
                s["sigma_max_kpa"],
                s["sigma_min_kpa"],
                s["sigma_34_kpa"],
                s["sigma_ref_kpa"],
                s["q_allowed_kpa"],
                s["fs_overturning"],
                s["fs_sliding"],
            )  # fmt: skip
            for s in res["M6"]["rows"]
        ],
        [
            ("sigma ref / q", lambda r: f"=K{r}/L{r}"),
            ("Pressure", lambda r: status(f"K{r}<=L{r}")),
            engine_status(
                [all(v for k, v in s.items() if k.startswith("ok_")) for s in res["M6"]["rows"]]
            ),
        ],
    )

    ws = wb.create_sheet("RC_elements")
    elems = [("M5", e) for e in res["M5"]["elements"]] + [("M6", e) for e in res["M6"]["steel"]]
    write_table(
        ws,
        (
            "Module",
            "Element",
            "Governing force",
            "As req [cm²]",
            "As min [cm²]",
            "Bars",
            "As prov [cm²]",
            "Steel [kg]",
        ),  # fmt: skip
        [
            (
                m,
                e["element"],
                e["force"],
                e["As_req_m2"] * 1e4,
                e["As_min_m2"] * 1e4,
                e["bars"]["label"],
                e["bars"]["As_prov_m2"] * 1e4,
                e["steel_kg"],
            )  # fmt: skip
            for m, e in elems
        ],
        [
            ("As prov / max(As req, As min)", lambda r: f"=G{r}/MAX(D{r},E{r})"),
            ("Steel", lambda r: status(f"G{r}>=MAX(D{r},E{r})")),
            engine_status([e["checks_ok"] for _, e in elems]),
        ],
    )

    ws = wb.create_sheet("Wall_bands")
    bands = res["M5"]["wall_bands"]
    write_table(
        ws,
        ("Band", "T [kN/m]", "As req [cm²/m]", "Bars", "As prov [cm²/m]", "sigma_b [kPa]"),
        [
            (
                b["band"],
                b["T_kn_per_m"],
                b["As_req_m2"] * 1e4,
                b["bars"],
                b["As_prov_m2"] * 1e4,
                b["sigma_b_kpa"],
            )  # fmt: skip
            for b in bands
        ],
        [("As prov / As req", lambda r: f"=E{r}/C{r}")],
    )

    ws = wb.create_sheet("Checks")
    checks = study.trace.checks()
    write_table(
        ws,
        ("Id", "Section", "Title", "Criterion", "lhs", "rhs", "Unit", "Margin [%]", "Engine"),
        [
            (
                s.id,
                s.section,
                s.title,
                s.check.criterion,
                s.check.lhs,
                s.check.rhs,
                s.check.unit,
                s.check.margin_pct,
                "OK" if s.check.ok else "NOT OK",
            )  # fmt: skip
            for s in checks
            if s.check is not None
        ],
    )
    n = len(checks) + 1
    ws.append([])
    ws.append(["Checks", f"=COUNTA(A2:A{n})"])
    ws.append(["Passed", f'=COUNTIF(I2:I{n},"OK")'])
    ws.append(["Failed", f'=COUNTIF(I2:I{n},"NOT OK")'])
    ws.column_dimensions["C"].width = 50
    ws.column_dimensions["D"].width = 40
    wb.save(path)
    return path
