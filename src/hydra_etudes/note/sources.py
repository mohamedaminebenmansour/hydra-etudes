"""Adapters: what each kind of run gives -> NoteSource (plan phase 4).

`from_catalogue` reads a CatalogueRun (inputs with origin, key results, tables); `from_steps`
takes any traced run (château, pipe, AEP study, drawn network). `with_project` adds the identity
of the project and the values of project.yaml with their origin. No engineering here.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hydra_etudes.config import load_config
from hydra_etudes.note.model import DataLine, KeyResult, NoteSource, Table, cfg
from hydra_etudes.trace import CalcStep

if TYPE_CHECKING:
    from hydra_etudes.catalogue.run import CatalogueRun
    from hydra_etudes.projet.model import Ouvrage, Project


def today() -> str:
    return _dt.date.today().isoformat()


def _kind_label(kind: str) -> str:
    kinds = load_config("projects")["ouvrage_kinds"]
    return str(kinds.get(kind, {}).get("label", kind))


def files_list(
    files: Iterable[Path], root: Path, skip: Iterable[str] = ()
) -> list[tuple[str, str]]:
    """(path relative to root, French kind) of the delivered files, note files left out."""
    kinds = cfg()["annex"]["file_kinds"]
    skip = set(skip)
    out = []
    for f in sorted(Path(x) for x in files):
        if f.name in skip:
            continue
        try:
            rel = f.relative_to(root).as_posix()
        except ValueError:
            rel = f.name
        out.append((rel, str(kinds.get(f.suffix.lower(), f.suffix.lstrip(".")))))
    return out


def from_catalogue(run: CatalogueRun) -> NoteSource:
    from hydra_etudes.catalogue.base import cfg as cat_cfg

    cc = cat_cfg()
    label = cc["types"][run.type_key]["label"]
    chapter = int(cc["note"].get("table_chapter", 3))
    default_word = "défaut"
    r = run.result
    return NoteSource(
        title=run.title,
        kind="reservoir",
        kind_label=label,
        steps=list(r.steps),
        identity=[
            (cfg()["ouvrage_label"], run.title),
            (cfg()["kind_label"], label),
            (cfg()["date_label"], today()),
        ],
        date=today(),
        data=[
            DataLine(
                i.label,
                i.value,
                i.unit,
                i.origin,
                i.source,
                default_word in i.origin or "DEMO" in i.origin,
            )
            for i in run.inputs
        ],
        key_results=[KeyResult(x.label, x.value, x.unit, x.step) for x in r.rows],
        tables=[
            (chapter, Table(t, list(h), [list(row) for row in rows]))
            for t, (h, rows) in r.tables.items()
        ],
        notes=list(r.notes),
    )


def from_steps(title: str, kind: str, steps: Sequence[CalcStep]) -> NoteSource:
    return NoteSource(
        title=title, kind=kind, kind_label=_kind_label(kind), steps=list(steps), date=today()
    )


def _sourced_line(label: str, v: Any) -> DataLine:
    return DataLine(label, v.value, v.unit, v.label, v.source, bool(v.to_confirm))


def with_project(src: NoteSource, p: Project, o: Ouvrage) -> NoteSource:
    """Identity of the project (chapter 1) and its values with their origin (chapter 2)."""
    c = cfg()
    pc = load_config("projects")
    words = {"mission": pc.get("missions", {}), "criteria_profile": {}}
    ident: list[tuple[str, str]] = []
    for f in c["identity"]:
        v = getattr(p, f["key"], "")
        if v in ("", None):
            continue
        table = words.get(f["key"])
        if isinstance(table, dict) and v in table:
            v = f"{v} ({table[v]})" if isinstance(table[v], str) else v
        ident.append((f["label"], str(v)))
    ident += [
        (c["ouvrage_label"], o.name or o.id),
        (c["kind_label"], src.kind_label),
        (c["date_label"], src.date or today()),
    ]
    src.identity = ident
    src.title = o.name or o.id
    if not src.data:  # catalogue runs already list their resolved form
        src.data = [_sourced_line(k, v) for k, v in o.data.items()]
    src.project_data = [
        _sourced_line(f"{b}.{k}", v) for b, blk in p.data.items() for k, v in blk.items()
    ]
    return src
