"""Note de calcul (docx) of a catalogue type: data with their origin, results, checks, every step.

Built only from CatalogueRun (inputs, rows, tables, trace) and config/catalogue.yaml `note`,
config/outputs.yaml (watermark, disclaimer, engine section titles). Step layout = M9 helpers.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from docx import Document
from docx.shared import Cm, Pt

from hydra_etudes.catalogue.base import cfg
from hydra_etudes.config import load_config
from hydra_etudes.m9_report import _header_footer, _table, _write_step, group_steps
from hydra_etudes.trace import fmt_value

if TYPE_CHECKING:
    from hydra_etudes.catalogue.run import CatalogueRun


def _v(x: Any, unit: str = "") -> str:
    return x if isinstance(x, str) else fmt_value(x, unit)


def build(run: CatalogueRun) -> Any:
    out = load_config("outputs")
    nc = cfg()["note"]
    tcfg = cfg()["types"][run.type_key]
    names = {**out.get("sections", {}), **nc["sections"], **tcfg.get("note_sections", {})}
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(2.0)
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)
    _header_footer(doc, out["watermark"], out["disclaimer"], run.title)
    label = cfg()["types"][run.type_key]["label"]
    doc.add_heading(f"Note de calcul — {run.title}", level=0)
    doc.add_paragraph(f"Type d'ouvrage : {label}. {out['disclaimer']}")

    ch = nc["chapters"]
    doc.add_heading(ch["data"], level=1)
    _table(
        doc,
        ["Donnée", "Valeur", "Unité", "Origine", "Source"],
        [[i.label, _v(i.value, i.unit), i.unit, i.origin, i.source] for i in run.inputs],
        [6.0, 2.5, 1.5, 3.5, 3.5],
    )
    defaulted = [i for i in run.inputs if "défaut" in i.origin]
    if defaulted:
        doc.add_heading(nc["defaults_title"], level=2)
        for i in defaulted:
            doc.add_paragraph(
                f"{i.label} = {_v(i.value, i.unit)} {i.unit}".rstrip(), style="List Bullet"
            )

    r = run.result
    doc.add_heading(ch["results"], level=1)
    _table(
        doc,
        ["Résultat", "Valeur", "Unité", "Étape"],
        [[x.label, _v(x.value, x.unit), x.unit, x.step] for x in r.rows],
        [6.0, 4.0, 2.0, 5.0],
    )
    for title, (headers, rows) in r.tables.items():
        doc.add_heading(title, level=2)
        _table(doc, headers, rows)
    for n in r.notes:
        doc.add_paragraph(n).runs[0].italic = True

    doc.add_heading(ch["checks"], level=1)
    checks = r.checks
    n_ok = sum(1 for s in checks if s.check.ok)
    doc.add_paragraph(
        f"{n_ok} / {len(checks)} vérifications satisfaites."
        + (
            ""
            if n_ok == len(checks)
            else " Les vérifications non satisfaites sont listées en premier."
        )
    )
    ordered = sorted(checks, key=lambda s: s.check.ok)
    _table(
        doc,
        ["Étape", "Vérification", "Critère", "Résultat"],
        [[s.id, s.title, s.substituted, "OK" if s.check.ok else "NON VÉRIFIÉ"] for s in ordered],
        [4.0, 6.0, 5.0, 2.0],
    )

    doc.add_page_break()
    doc.add_heading(ch["steps"], level=1)
    for _, sections in group_steps(r.steps).items():
        for section, steps in sections.items():
            doc.add_heading(f"{section} {names.get(section, '')}".strip(), level=2)
            for s in steps:
                _write_step(doc, s)
    return doc


def write_note(run: CatalogueRun, path: Path) -> Path:
    build(run).save(str(path))
    return path
