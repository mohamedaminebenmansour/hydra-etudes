"""Bordereau des prix unitaires <-> Excel (prix_xlsx).

Export: a BPU template prefilled with the DEMO prices of costs.yaml (to replace). Import: every
row `code, désignation, unité, prix` becomes the value `data.prix.<code>` (unit « <devise>/<u> »,
origin `imported`, source = the designation and the row).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from hydra_etudes.config import load_config
from hydra_etudes.echange.base import Adapter, ImportReport, cfg, register
from hydra_etudes.echange.values import _number
from hydra_etudes.projet import workflow as wf
from hydra_etudes.projet.model import Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository

CODE_RE = re.compile(r"^[a-z0-9_]{1,40}$")


def lookup(ref: str) -> Any:
    """`file:dotted.key` of config/ (e.g. costs:unit_prices.steel_per_kg)."""
    name, key = ref.split(":", 1)
    v: Any = load_config(name)
    for part in key.split("."):
        v = v[part]
    return v


def currency() -> str:
    return str(lookup(cfg()["prices_sheet"]["currency_from"]))


@register
class PricesExcel(Adapter):
    key = "prix_xlsx"

    def write(
        self, repo: ProjectRepository, p: Project, folder: Path, **options: Any
    ) -> list[Path]:
        c = cfg()["prices_sheet"]
        wb = Workbook()
        ws = wb.active
        ws.title = c["name"]
        ws.append(c["headers"])
        for cell in ws[1]:
            cell.font = Font(bold=True)
        cur = currency()
        have = p.data.get(c["block"], {})
        for d in c["demo"]:
            v = have.get(d["code"])
            ws.append([d["code"], d["label"], d["unit"], v.value if v else lookup(d["from"])])
        for code, v in have.items():  # prices of the project not in the template
            if code not in {d["code"] for d in c["demo"]}:
                ws.append([code, v.source, v.unit.split("/", 1)[-1], v.value])
        ws.cell(row=ws.max_row + 2, column=1, value=f"{c['help']} Devise : {cur}.").font = Font(
            italic=True
        )
        for col, w in zip("ABCD", (20, 50, 8, 14), strict=True):
            ws.column_dimensions[col].width = w
        out = Path(folder) / f"bpu-{p.id}.xlsx"
        wb.save(out)
        return [out]

    def read(self, repo: ProjectRepository, p: Project, path: Path, **options: Any) -> ImportReport:
        c = cfg()["prices_sheet"]
        name = options.get("name") or path.name
        try:
            wb = load_workbook(path, data_only=True, read_only=True)
        except Exception as exc:  # noqa: BLE001
            raise ProjectError(
                f"{name} : classeur Excel illisible ({exc.__class__.__name__})"
            ) from None
        ws = wb[c["name"]] if c["name"] in wb.sheetnames else wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(it, [])]
        if head[:4] != c["headers"]:
            raise ProjectError(f"{name} : en-têtes attendus {', '.join(c['headers'])}")
        cur, rep, errors = currency(), ImportReport(p), []
        for i, row in enumerate(it, start=2):
            code, label, unit, price = (list(row) + [None] * 4)[:4]
            if code is None or price is None:
                continue
            code = str(code).strip()
            if not CODE_RE.match(code):
                errors.append(f"ligne {i} : code {code!r} (minuscules, chiffres, « _ »)")
                continue
            price = _number(price)
            if not isinstance(price, float | int) or price < 0:
                errors.append(f"ligne {i} : prix {price!r} non numérique ou négatif")
                continue
            item = {
                "value": float(price),
                "unit": f"{cur}/{unit or ''}".rstrip("/"),
                "origin": "imported",
                "source": f"{label or code} ({name}, ligne {i})",
            }
            rep.project = wf.set_value(rep.project, f"data.{c['block']}.{code}", item)
            rep.changed.append(f"data.{c['block']}.{code}")
        if errors:
            raise ProjectError(errors)
        rep.messages.append(f"{len(rep.changed)} prix importé(s) de {name}")
        return rep
