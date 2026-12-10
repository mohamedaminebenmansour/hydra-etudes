"""Every file of an AEP study: outputs/etude-<name>/ (spec_M11 §3).

`run_outputs(project_yaml)` is the entry point of the CLI command `etude-aep`: the project name is
the folder of project.yaml (data/real/chaamba/project.yaml -> chaamba -> outputs/etude-chaamba/).
"""

from __future__ import annotations

import datetime as _dt
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.outputs import check_writable
from hydra_etudes.m11_etude_aep import drawing, epanet, note, workbook
from hydra_etudes.m11_etude_aep.bundle import AepBundle, make_bundle
from hydra_etudes.m11_etude_aep.compare import compare
from hydra_etudes.m11_etude_aep.settings import known, settings
from hydra_etudes.m11_etude_aep.study import run_study
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, slugify


@dataclass
class AepOutputs:
    bundle: AepBundle
    folder: Path
    files: dict[str, Path]  # kind (keys of outputs.files, inp_<case>) -> file
    runtime_s: float


def folder_name(name: str, cfg: Mapping[str, Any] | None = None) -> str:
    """'chaamba' -> 'etude-chaamba'."""
    cfg = cfg or load_config("etude_aep")["outputs"]
    return f"{cfg['folder_prefix']}{slugify(name)}"


def run_outputs(
    project_yaml: str | Path,
    out_root: str | Path = DEFAULT_OUT_ROOT,
    *,
    date: str | None = None,
) -> AepOutputs:
    """Run the whole study of the project and write its files. Raises KeyError (project not in the
    config), FileNotFoundError / ValueError (data not valid) or PermissionError (a file of the
    folder is open in another program: nothing is written then)."""
    t0 = time.perf_counter()
    project_yaml = Path(project_yaml)
    data_dir = project_yaml.parent
    name = data_dir.name
    acfg = load_config("etude_aep")
    if not known(acfg, name, data_dir):
        raise KeyError(name)
    cfg = acfg["outputs"]
    out = Path(out_root) / folder_name(name, cfg)
    files = {kind: out / fname for kind, fname in cfg["files"].items()}
    cases = settings(acfg, name)["cases"]
    labels = cfg["case_labels"]
    files |= {
        f"inp_{case}": out / cfg["inp_pattern"].format(case=labels.get(case, case))
        for case in cases
    }
    check_writable(files)

    study, steps = run_study(name, data_dir)
    b = make_bundle(study, steps, compare(study, data_dir), date or _dt.date.today().isoformat(),
                    acfg)  # fmt: skip
    out.mkdir(parents=True, exist_ok=True)
    write_inp(b, files)
    drawing.write_dxf(b, files["drawing"])
    workbook.write_xlsx(b, files["workbook"])
    note.write_figure(b, files["figure"])
    note.write_docx(b, files["note"], files["figure"], [p.name for p in files.values()])
    notice = f"{cfg['notice']} / {cfg['notice_en']}"

    def dump(kind: str, data: Mapping[str, Any]) -> None:
        text = json.dumps({"notice": notice, **data}, ensure_ascii=False, indent=1)
        files[kind].write_text(text, encoding="utf-8")

    dump("trace", b.trace.to_dict())
    dump("results", {
        "name": name, "date": b.date, "source": study.source,
        "n_steps": len(b.trace), "n_checks": len(b.trace.checks()),
        "failed": [s.id for s in b.failed],
        "files": {kind: p.name for kind, p in files.items()},
        "comparison": b.comparison.model_dump(mode="json"),
        "study": study.model_dump(mode="json", exclude={"project": {"raw"}}),
    })  # fmt: skip
    return AepOutputs(bundle=b, folder=out, files=files, runtime_s=time.perf_counter() - t0)


def write_inp(b: AepBundle, files: Mapping[str, Path]) -> None:
    """EPANET file of each case: reservoir at the head of the case, junctions with the demands of
    the case, pipes with Hazen-Williams C (EPANET uses the exponent 1.852)."""
    net, ecfg = b.study.network, b.acfg["epanet"]
    for case, res in net.cases.items():
        nodes = [
            n.model_copy(update={"demand_m3_s": net.input.demands_l_s[case][n.id] / 1000.0})
            for n in net.input.nodes
        ]
        wn = epanet.build(nodes, net.input.pipes, net.input.reservoir, res.H0_m, ecfg)
        epanet.write_inp(wn, files[f"inp_{case}"])
