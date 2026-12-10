"""Every file of one pipe study: outputs/reseau-<name>/ (spec_M10 §8).

`run_outputs` is the entry point for one profile CSV: CLI command `reseau`, and the batch.
"""

from __future__ import annotations

import datetime as _dt
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import drawing, note, scenarios, workbook
from hydra_etudes.m10_reseau.bundle import NetworkBundle, make_bundle
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, slugify


@dataclass
class NetworkOutputs:
    bundle: NetworkBundle
    folder: Path
    files: dict[str, Path]  # kind (keys of `files` in the config, epanet_<scenario>) -> file
    n_sheets: int
    runtime_s: float


def folder_name(csv_name: str, cfg: Mapping[str, Any] | None = None) -> str:
    """'zaghdoud_pl07_profile' -> 'reseau-zaghdoud-pl07'."""
    cfg = cfg or load_config("network_outputs")
    short = csv_name.removesuffix(cfg["name_suffix_dropped"]) or csv_name
    return f"{cfg['folder_prefix']}{slugify(short)}"


def check_writable(paths: Mapping[str, Path]) -> None:
    """PermissionError before any calculation if a file is open in Excel, Word or AutoCAD."""
    for path in paths.values():
        if path.exists():
            with path.open("r+b"):
                pass


def run_outputs(
    csv_path: str | Path,
    out_root: str | Path = DEFAULT_OUT_ROOT,
    override: Mapping[str, Any] | None = None,
    *,
    date: str | None = None,
    out_dir: str | Path | None = None,
    extra: Callable[[Any], Any] | None = None,
) -> NetworkOutputs:
    """Run the study of one profile and write its drawing, workbook, EPANET files, note and JSON.

    override: see scenarios.resolve. Raises ProfileError (file not valid) or PermissionError (a
    file of the folder is open in another program: nothing is written then).

    out_dir: write in this folder instead of out_root/reseau-<name> (M14: one folder per PL).
    extra(study) -> payload stored in `bundle.m14` (the writers add the M14 sheet, DXF layer and
    chapter, and write profondeur.json); its steps are NOT part of the M10 trace.
    """
    t0 = time.perf_counter()
    csv_path = Path(csv_path)
    cfg = load_config("network_outputs")
    out = Path(out_dir) if out_dir else Path(out_root) / folder_name(csv_path.stem, cfg)
    files = {kind: out / name for kind, name in cfg["files"].items()}
    if extra is not None:
        files["profondeur"] = out / "profondeur.json"
    epanet = {
        f"epanet_{sid}": out / f"{csv_path.stem}_{sid}.inp"
        for sid in load_config("network_scenarios")["scenarios"]
    }
    check_writable({**files, **epanet})

    study, steps = scenarios.run_profile(csv_path, override, inp_dir=out)
    b = make_bundle(
        csv_path.stem, study, steps, scenarios.load_meta(csv_path),
        date or _dt.date.today().isoformat(), cfg,
    )  # fmt: skip
    if extra is not None:
        b.m14 = extra(study)
    files |= epanet
    n_sheets = write_outputs(b, files)
    return NetworkOutputs(
        bundle=b, folder=out, files=files, n_sheets=n_sheets, runtime_s=time.perf_counter() - t0
    )


def write_outputs(b: NetworkBundle, files: Mapping[str, Path]) -> int:
    """Write every file except the EPANET ones; returns the number of sheets of the drawing."""
    files["trace"].parent.mkdir(parents=True, exist_ok=True)
    notice = f"{b.cfg['notice']} / {b.cfg['notice_en']}"

    def dump(kind: str, data: Mapping[str, Any]) -> None:
        text = json.dumps({"notice": notice, **data}, ensure_ascii=False, indent=1)
        files[kind].write_text(text, encoding="utf-8")

    n_sheets = drawing.write_dxf(b, files["drawing"])
    workbook.write_xlsx(b, files["workbook"])
    note.write_figure(b, files["figure"])
    note.write_docx(b, files["note"], files["figure"], [p.name for p in files.values()])
    dump("trace", b.trace.to_dict())
    if b.m14 is not None:
        dump("profondeur", b.m14.to_dict())
    dump("results", {
        "name": b.name, "date": b.date, "labels": vars(b.labels), "n_sheets": n_sheets,
        "n_checks": len(b.trace.checks()), "failed": [s.id for s in b.failed],
        "files": {kind: p.name for kind, p in files.items()},
        "study": b.study.model_dump(mode="json"),
    })  # fmt: skip
    return n_sheets
