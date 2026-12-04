"""Workbook of the batch, written from the content of reseau-synthese.json (batch.synthesis)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from hydra_etudes.m10_reseau.workbook import RED, RED_FILL
from hydra_etudes.report_xlsx import HEAD_FILL, HEAD_FONT, new_workbook

HEAD = 4  # header row: the notice and a sentence are above every table
DEMO_FILL = PatternFill("solid", fgColor="FFF2CC")
# input of the study -> its cells in the table
DEMO_CELLS = {
    "DE_mm": ("DE_mm", "pipe_origin"), "PN_bar": ("PN_bar", "pipe_origin"),
    "Q_l_s": ("Q_l_s", "Q_origin"), "H0_m_ngt": ("H0_m", "H0_origin"),
}  # fmt: skip


def _sheet(
    wb: Workbook, cfg: Mapping[str, Any], name: str, intro: str, headers: Sequence[str],
    rows: Sequence[Sequence[Any]], widths: Sequence[float], formats: Sequence[str] = (),
) -> Worksheet:  # fmt: skip
    ws = wb.create_sheet(name)
    ws["A1"], ws["A2"] = cfg["notice"], intro
    ws["A1"].font = Font(bold=True, color="C00000", size=14)
    for j, h in enumerate(headers, start=1):
        c = ws.cell(HEAD, j, h)
        c.font, c.fill = HEAD_FONT, HEAD_FILL
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(j)].width = widths[j - 1]
    for i, row in enumerate(rows, start=HEAD + 1):
        for j, v in enumerate(row, start=1):
            c = ws.cell(i, j, v)
            if isinstance(v, str):
                c.data_type = "s"  # a text that starts with "=" is not a formula
            elif formats:
                c.number_format = formats[j - 1]
            c.alignment = Alignment(wrap_text=isinstance(v, str), vertical="top")
    ws.auto_filter.ref = f"A{HEAD}:{get_column_letter(len(headers))}{HEAD + len(rows)}"
    ws.freeze_panes = ws.cell(HEAD + 1, 2)
    ws.oddHeader.center.text = cfg["notice"]
    ws.oddFooter.center.text = cfg["notice_en"]
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{HEAD}:{HEAD}"
    return ws


def _table(wb: Workbook, data: Mapping[str, Any], cfg: Mapping[str, Any]) -> None:
    b, n = cfg["batch"], data["counts"]
    keys = [c["key"] for c in data["columns"]]
    ws = _sheet(
        wb, cfg, "Synthèse",
        f"{data['date']} – {n['profiles']} profils : {n['done']} calculés, {n['errors']} en échec. "
        f"{n['unread']} PDF sans profil. En jaune : valeurs DEMO, à confirmer. Voir la feuille "
        "Légende.",
        [c["label"] for c in data["columns"]],
        [[r["cells"][k] for k in keys] for r in data["rows"]],
        [w for _, _, w, _ in b["columns"]], [c["format"] for c in data["columns"]],
    )  # fmt: skip
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 4  # about 50 columns
    ws.print_title_cols = "A:A"
    last = HEAD + len(data["rows"])
    for i, r in enumerate(data["rows"], start=HEAD + 1):
        d = r["data"]
        red = {k for k in keys if r["cells"][k] == b["ko"]}
        if r["state"] == "error":
            red |= {"state", "summary"}
        yellow: set[str] = set()
        if d:
            red |= {"summary"} if d["failed"] else set()
            yellow = {k for name, cells in DEMO_CELLS.items()
                      if d["inputs"][name]["to_confirm"] for k in cells}  # fmt: skip
            yellow |= {"T_closure_s"} if d["T_closure_demo"] else set()
        for fill, names in ((DEMO_FILL, yellow), (RED_FILL, red)):
            for k in names:
                ws.cell(i, keys.index(k) + 1).fill = fill
    ws.cell(last + 2, 1, "TOTAL (doublons : voir Légende)").font = Font(bold=True)
    for k in b["totals"]:
        j = keys.index(k) + 1
        letter = get_column_letter(j)
        c = ws.cell(last + 2, j, f"=SUM({letter}{HEAD + 1}:{letter}{last})")
        c.font, c.number_format = Font(bold=True), b["columns"][j - 1][3]


def build(data: Mapping[str, Any], cfg: Mapping[str, Any]) -> Workbook:
    wb = new_workbook()
    _table(wb, data, cfg)
    ws = _sheet(
        wb, cfg, "Vérifications",
        "Nombre de profils où chaque critère n'est pas satisfait, avec les valeurs DEMO en cours.",
        ("Vérification", "Profils contrôlés", "Profils NON VÉRIFIÉS", "Lesquels"),
        [(c["label"], c["n_profiles"], len(c["failed"]), "\n".join(c["failed"]))
         for c in data["checks"] if c["n_profiles"]],
        (48, 12, 14, 70),
    )  # fmt: skip
    for row in ws.iter_rows(min_row=HEAD + 1, max_col=4):
        if row[2].value:
            row[2].fill = RED_FILL
    remarks = [
        *((r["name"], "Erreur", t) for r in data["rows"] for t in r["errors"]),
        *((r["name"], "Vérification", t) for r in data["rows"] if r["data"]
          for t in r["data"]["failures"]),
        *((r["name"], "Profil", t) for r in data["rows"] for t in r["flags"]),
    ]  # fmt: skip
    _sheet(
        wb, cfg, "Détail", "Erreurs, vérifications non satisfaites et réserves de chaque profil.",
        ("Profil (fichier CSV)", "Sujet", "Remarque"), remarks, (50, 14, 130),
    )  # fmt: skip
    _sheet(
        wb, cfg, "Doublons probables",
        "Aucun profil n'est supprimé. Version à retenir : à confirmer par le maître d'ouvrage.",
        ("Groupe", "Profil A", "Profil B", "Raison", "Longueur commune [m]"),
        [(d["group"], d["a"], d["b"], d["text"], d["common_m"]) for d in data["duplicates"]],
        (9, 52, 52, 44, 12), ("General", "General", "General", "General", "0.00"),
    )  # fmt: skip
    ws = _sheet(
        wb, cfg, "Légende", cfg["notice_en"], ("Sujet", "Explication"),
        [(n["title"], n["text"]) for n in data["notes"]], (30, 130),
    )  # fmt: skip
    ws["A2"].font = RED
    return wb


def write_xlsx(data: Mapping[str, Any], cfg: Mapping[str, Any], path: Path) -> None:
    build(data, cfg).save(path)
