"""Excel annexes of a new reservoir (spec_M12 §0 step 10, step N8): annexes_reservoir.xlsx.
PROTOTYPE, not for construction.

Sheets (names and headers: config/reservoir_outputs.yaml `workbook`): Variantes (every variant,
status, first failing check), Classement (top 20, gap to the first as a formula), BOQ (quantities of
the chosen variant), Estimation (quantity x DEMO unit price = Excel formula, totals, site
installation, first cost; the engine value beside), Cycle de vie (present values, sums as
formulas), Sensibilité (variation as a formula), Valeurs à confirmer (DEMO answers). Values of the
results only (report_bundle); the formulas only redo sums and products of written values.
Reuses the table writer of report_xlsx (header style, PROTOTYPE notice).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet

from hydra_etudes.m12_reservoir.report_bundle import ReportBundle
from hydra_etudes.report_xlsx import col, new_workbook, write_table

BOLD = Font(bold=True)
RED = Font(bold=True, color="C00000")


def _notice(ws: Worksheet, b: ReportBundle) -> None:
    """French notice under the English one written by write_table (beside the table)."""
    c = ws.cell(2, ws.max_column, b.cfg["notice"])
    c.font = RED
    ws.oddFooter.center.text = b.cfg["notice"]


def _line(
    ws: Worksheet,
    label_col: str,
    label: str,
    value_col: str,
    value: Any,
    engine: tuple[str, float] | None = None,
) -> int:
    """One labelled row under a table; returns its row number."""
    r = ws.max_row + 1
    ws[f"{label_col}{r}"] = label
    ws[f"{label_col}{r}"].font = BOLD
    ws[f"{value_col}{r}"] = value
    if engine is not None:
        ws[f"{engine[0]}{r}"] = engine[1]
    return r


def _variants(ws: Worksheet, b: ReportBundle) -> None:
    w = b.cfg["workbook"]
    rows = []
    for v in b.results["variantes"]:
        rows.append(
            (
                v["rang"],
                b.type_label(v["type"]),
                v["variante"],
                w["word_yes"] if v["conforme"] else w["word_no"],
                w["status_ok"] if v["conforme"] else w["status_ko"],
                v["motif_rejet"] or "",
                ", ".join(v["verifications_en_echec"]),
                v["premier_etablissement"],
                v["cout_global"],
                v["cout_par_m3"],
                v["marge_min_pct"],
                v["marge_min_verification"] or "",
                v["D_m"],
                v["Hw_m"],
                v["beton_m3"],
                v["acier_kg"],
                v["erreur"] or "",
            )
        )
    rows.sort(key=lambda x: (x[0] is None, x[0] or 0, x[2]))
    write_table(ws, w["variants"], rows)


def _ranking(ws: Worksheet, b: ReportBundle) -> None:
    w = b.cfg["workbook"]
    rows = [
        (
            v["rang"],
            b.type_label(v["type"]),
            v["variante"],
            v["premier_etablissement"],
            v["cout_global"],
            v["cout_par_m3"],
            v["marge_min_pct"],
            v["beton_m3"],
            v["acier_kg"],
        )
        for v in b.results["classement"]
    ]
    key = (
        "cout_global"
        if b.results["classement_par"] == "lifecycle_cost"
        else "premier_etablissement"
    )
    c = "E" if key == "cout_global" else "D"
    write_table(
        ws,
        w["ranking"],
        rows,
        [(w["ranking_gap"], lambda r: f"=({c}{r}-{c}$2)/{c}$2*100")] if rows else [],
    )


def _boq(ws: Worksheet, b: ReportBundle) -> None:
    items = b.cost.items if b.cost else []
    write_table(
        ws, b.cfg["workbook"]["boq"], [(i.code, i.label, i.quantity, i.unit) for i in items]
    )


def _estimate(ws: Worksheet, b: ReportBundle) -> None:
    w, cost = b.cfg["workbook"], b.cost
    items = cost.items if cost else []
    last = write_table(
        ws,
        w["estimate"],
        [(i.code, i.label, i.quantity, i.unit, i.unit_price, w["demo_price"]) for i in items],
        [(w["amount"], lambda r: f"=C{r}*E{r}")],
    )
    if not items:
        return
    a = col(ws, w["amount"])
    eng = chr(ord(a) + 1)
    ws[f"{eng}1"] = w["engine"]
    for k, i in enumerate(items, start=2):
        ws[f"{eng}{k}"] = i.amount
    ws.append([])
    r_w = _line(ws, "B", w["works"], a, f"=SUM({a}2:{a}{last})", (eng, cost.works))
    site = next(s for s in b.chosen["steps"] if s.id == "M12.COST.site")
    r_p = _line(ws, "B", w["site_pct"], "E", site.inputs["k_i"])
    ws[f"F{r_p}"] = w["demo_price"]
    r_s = _line(ws, "B", w["site"], a, f"={a}{r_w}*E{r_p}/100", (eng, cost.site_installation))
    _line(ws, "B", w["first"], a, f"={a}{r_w}+{a}{r_s}", (eng, cost.first_cost))


def _lifecycle(ws: Worksheet, b: ReportBundle) -> None:
    w, cost = b.cfg["workbook"], b.cost
    if not cost:
        write_table(ws, w["lifecycle"], [])
        return
    last = write_table(ws, w["lifecycle"], [(x.label, x.amount) for x in cost.lifecycle])
    ws["C1"] = w["engine"]
    ws.append([])
    r_m = _line(ws, "A", w["maintenance"], "B", f"=SUM(B2:B{last})", ("C", cost.maintenance))
    r_f = _line(ws, "A", w["first"], "B", cost.first_cost)
    r_t = _line(ws, "A", w["lifecycle_total"], "B", f"=B{r_f}+B{r_m}", ("C", cost.lifecycle_cost))
    r_v = _line(ws, "A", w["volume"], "B", cost.V_useful_m3)
    _line(ws, "A", w["per_m3"], "B", f"=B{r_t}/B{r_v}", ("C", cost.lifecycle_cost_per_m3))
    _line(ws, "A", w["years"], "B", cost.years)


def _sensitivity(ws: Worksheet, b: ReportBundle) -> None:
    w = b.cfg["workbook"]
    rows = [
        (
            s["finalist"],
            s["label"],
            w["word_yes"] if s["passes"] else w["word_no"],
            s["cost_base"],
            s["cost_new"],
            w["word_yes"] if s["redesigned"] else w["word_no"],
            s["note"],
        )
        for s in b.results.get("sensibilite", [])
    ]
    write_table(
        ws,
        w["sensitivity"],
        rows,
        [(w["change"], lambda r: f"=(E{r}-D{r})/D{r}*100")] if rows else [],
    )


def _confirm(ws: Worksheet, b: ReportBundle) -> None:
    w = b.cfg["workbook"]
    rows = [
        (a.id, a.text, a.display, a.label, a.source)
        for a in b.prelim.project.answers.values()
        if a.origin == "demo"
    ]
    write_table(ws, w["confirm"], rows)


def write_xlsx(b: ReportBundle, path: Path) -> Path:
    s = b.cfg["workbook"]["sheets"]
    wb = new_workbook()
    for key, writer in (
        ("variants", _variants),
        ("ranking", _ranking),
        ("boq", _boq),
        ("estimate", _estimate),
        ("lifecycle", _lifecycle),
        ("sensitivity", _sensitivity),
        ("confirm", _confirm),
    ):
        ws = wb.create_sheet(s[key])
        writer(ws, b)
        _notice(ws, b)
    wb.save(str(path))
    return path
