"""Run one catalogue type and write its files (results.json, trace.json, note_de_calcul.docx).

Entry point of the project runner `reservoir` (projet/ouvrages.py) and of tests.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hydra_etudes.catalogue.base import TypeResult, cfg, form, get_type, resolve
from hydra_etudes.trace import Trace

FILES = {"results": "results.json", "trace": "trace.json"}  # + the note (note_template.yaml)


@dataclass
class InputLine:
    key: str
    label: str
    value: Any
    unit: str
    origin: str  # French wording (« valeur saisie », « valeur par défaut » ...)
    source: str = ""


@dataclass
class CatalogueRun:
    type_key: str
    title: str
    inputs: list[InputLine]
    result: TypeResult
    folder: Path
    files: dict[str, Path] = field(default_factory=dict)

    @property
    def trace(self) -> Trace:
        return Trace(steps=self.result.steps)

    def to_json(self) -> dict[str, Any]:
        r = self.result
        return {
            "type": self.type_key,
            "label": cfg()["types"][self.type_key]["label"],
            "title": self.title,
            "inputs": [vars(i) for i in self.inputs],
            "rows": [vars(x) for x in r.rows],
            "notes": r.notes,
            "tables": {k: {"headers": h, "rows": rows} for k, (h, rows) in r.tables.items()},
            "n_steps": len(r.steps),
            "n_checks": len(r.checks),
            "failed": r.failed,
        }


def run_type(
    type_key: str,
    values: Mapping[str, Any],
    out_dir: Path,
    *,
    title: str = "",
    origins: Mapping[str, tuple[str, str]] | None = None,
) -> CatalogueRun:
    """`values`: plain form values; `origins`: key -> (origin wording, source) for the note."""
    x, defaulted = resolve(type_key, values)
    t = get_type(type_key)
    rules = cfg()["types"][type_key].get("rules", {})
    result = t.run(x, rules)
    Trace(steps=result.steps)  # refuses duplicate step ids
    origins = origins or {}
    lines = []
    for f in form(type_key):
        o, src = (
            ("valeur par défaut (catalogue.yaml)", "")
            if f.key in defaulted
            else origins.get(f.key, ("valeur saisie", ""))
        )
        lines.append(InputLine(f.key, f.label, x[f.key], f.unit, o, src))
    run = CatalogueRun(
        type_key, title or cfg()["types"][type_key]["label"], lines, result, Path(out_dir)
    )
    run.folder.mkdir(parents=True, exist_ok=True)
    p = run.folder / FILES["results"]
    p.write_text(
        json.dumps(run.to_json(), ensure_ascii=False, indent=1, default=str), encoding="utf-8"
    )
    run.files["results"] = p
    p = run.folder / FILES["trace"]
    p.write_text(json.dumps(run.trace.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    run.files["trace"] = p
    write_catalogue_note(run)
    return run


def section_names(type_key: str) -> dict[str, str]:
    """Titles of the sections of a type's steps (catalogue.yaml `note` + the type's own)."""
    c = cfg()
    return {**c["note"]["sections"], **c["types"][type_key].get("note_sections", {})}


def write_catalogue_note(run: CatalogueRun, src: Any = None) -> dict[str, Path]:
    """The 12-chapter note (note/): note_de_calcul.docx + note.json in the run folder."""
    from hydra_etudes.note import write_note
    from hydra_etudes.note.sources import from_catalogue

    files = write_note(src or from_catalogue(run), run.folder,
                       section_names=section_names(run.type_key))  # fmt: skip
    run.files.update(files)
    return files
