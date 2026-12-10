"""Values of the project <-> Excel (valeurs_xlsx): every value with its origin, besoins to fill.

Export: one row per value (`data.<bloc>.<clé>` or `<ouvrage>.<clé>`), value, unit, origin, source,
then empty rows for the besoins the project does not hold yet. Import: a row whose value or unit
differs from the project becomes a value of origin `imported` (source = file, row); rows left as
they are are not read again, so an export / import round trip changes nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from hydra_etudes.echange.base import Adapter, ImportReport, cfg, register
from hydra_etudes.projet import workflow as wf
from hydra_etudes.projet.model import Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository


def _cell(v: Any) -> Any:
    return ", ".join(str(x) for x in v) if isinstance(v, list) else v


def rows(p: Project) -> list[list[Any]]:
    c = cfg()["values_sheet"]
    out = [[path, _cell(v.value), v.unit, v.label, v.source] for path, v in p.values()]
    have = {r[0].rsplit(".", 1)[-1] for r in out}
    block = c["besoins_block"]
    for key in wf.cfg()["besoins_keys"]:
        if key not in have and key in c["besoins_units"]:
            out.append([f"data.{block}.{key}", None, c["besoins_units"][key], "", ""])
    return out


def _number(v: Any) -> Any:
    if isinstance(v, str):
        t = v.strip().replace(" ", "").replace(" ", "")
        try:
            return float(t.replace(",", ".")) if t else None
        except ValueError:
            return v.strip()
    return v


@register
class ValuesExcel(Adapter):
    key = "valeurs_xlsx"

    def write(
        self, repo: ProjectRepository, p: Project, folder: Path, **options: Any
    ) -> list[Path]:
        c = cfg()["values_sheet"]
        wb = Workbook()
        ws = wb.active
        ws.title = c["name"]
        ws.append(c["headers"])
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for r in rows(p):
            ws.append(r)
        for col, w in zip("ABCDE", (34, 16, 10, 40, 30), strict=True):
            ws.column_dimensions[col].width = w
        ws.cell(row=ws.max_row + 2, column=1, value=c["help"]).font = Font(italic=True)
        out = Path(folder) / f"valeurs-{p.id}.xlsx"
        wb.save(out)
        return [out]

    def read(self, repo: ProjectRepository, p: Project, path: Path, **options: Any) -> ImportReport:
        c = cfg()["values_sheet"]
        name = options.get("name") or path.name
        try:
            wb = load_workbook(path, data_only=True, read_only=True)
        except Exception as exc:  # noqa: BLE001 - any unreadable file: one French line
            raise ProjectError(
                f"{name} : classeur Excel illisible ({exc.__class__.__name__})"
            ) from None
        if c["name"] not in wb.sheetnames:
            raise ProjectError(f"{name} : feuille « {c['name']} » absente")
        ws = wb[c["name"]]
        it = ws.iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(it, [])]
        if head[: len(c["headers"])] != c["headers"]:
            raise ProjectError(f"{name} : en-têtes attendus {', '.join(c['headers'])}")
        current = dict(p.values())
        rep = ImportReport(p)
        errors: list[str] = []
        for i, row in enumerate(it, start=2):
            path_, value, unit = (list(row) + [None] * 3)[:3]
            if not path_ or value is None or (isinstance(value, str) and not value.strip()):
                continue
            path_ = str(path_).strip()
            value, unit = _number(value), "" if unit is None else str(unit).strip()
            old = current.get(path_)
            if old is not None and _cell(old.value) == value and old.unit == unit:
                continue
            item = {
                "value": value,
                "unit": unit,
                "origin": "imported",
                "source": f"{name}, ligne {i}",
            }
            try:
                rep.project = wf.set_value(rep.project, path_, item)
            except ProjectError as exc:
                errors += [f"ligne {i} : {e}" for e in exc.errors]
                continue
            rep.changed.append(path_)
        if errors:
            raise ProjectError(errors)
        rep.messages.append(f"{len(rep.changed)} valeur(s) importée(s) de {name}")
        return rep
