"""Full study: ProjectInput -> StudyResult (+ files in outputs/<slug>/), spec_outputs §1.

Order: materials (note ch. 4), M1 hydraulics, design loop M2 -> M6, M1b EPANET demo
on the final geometry. The output writers then read only the StudyResult.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import time
import unicodedata
import zlib
from pathlib import Path
from typing import Any

from hydra_etudes import design_loop as dl
from hydra_etudes import m1_hydraulics as m1
from hydra_etudes import m1b_epanet as m1b
from hydra_etudes import m8_quantities as m8
from hydra_etudes.codes import bael91
from hydra_etudes.config import load_config
from hydra_etudes.models import ProjectInput, StudyResult
from hydra_etudes.trace import Trace

DEFAULT_OUT_ROOT = Path(__file__).resolve().parents[2] / "outputs"
MAX_SLUG = 60
# folder of the validation report, and names that Windows refuses
RESERVED_SLUG = re.compile(r"validation|con|prn|aux|nul|(com|lpt)\d")


def slugify(name: str) -> str:
    """'Château d'eau Démo 1' -> 'chateau-d-eau-demo-1'. slugify(slug) == slug.

    A checksum of the name is added when letters are lost (Arabic name, 'œ') or when the name is
    too long for a Windows path: otherwise several projects would share one folder.
    """
    plain = unicodedata.normalize("NFKD", name)
    slug = re.sub(r"[^a-z0-9]+", "-", plain.encode("ascii", "ignore").decode().lower()).strip("-")
    if len(slug) > MAX_SLUG or any(c.isalnum() and not c.isascii() for c in plain):
        tag = f"{zlib.crc32(name.encode()):08x}"
        slug = f"{slug[: MAX_SLUG - len(tag) - 1].strip('-')}-{tag}".strip("-")
    slug = slug or "study"
    return f"{slug}-study" if RESERVED_SLUG.fullmatch(slug) else slug


def _hypotheses(p: ProjectInput, mat: dict[str, Any], rc: dict[str, Any]) -> dict[str, Any]:
    """Assumptions used by the study (config + inputs), for note chapter 4 and the drawing."""
    return {
        "code_system": mat["code_system"],
        "cracking_water_elements": mat["cracking_water_elements"],
        "fc28_mpa": mat["bael91"]["concrete"]["fc28_mpa"],
        "fe_mpa": mat["bael91"]["steel"]["fe_mpa"],
        "concrete_unit_weight_kn_m3": mat["concrete"]["unit_weight_kn_m3"],
        "water_unit_weight_kn_m3": mat["water"]["unit_weight_kn_m3"],
        "steel_density_kg_m3": rc["steel_density_kg_m3"],
        "cover_water_m": rc["cover"]["water_m"],
        "cover_other_m": rc["cover"]["other_m"],
        "cover_foundation_m": rc["cover"]["foundation_m"],
        "soil_q_adm_kpa": p.soil_q_adm_kpa,
        "soil_class": p.soil_class,
        "wind_q_kpa": p.wind_q_kpa,
        "seismic_ag_g": p.seismic_ag_g,
    }


def run_study(
    p: ProjectInput,
    out_root: Path | None = DEFAULT_OUT_ROOT,
    *,
    date: str | None = None,
) -> StudyResult:
    """Run every module and, when out_root is given, write outputs/<slug>/.

    Support on columns: the engine (design_loop.design_for_project) calculates it (spec_M12
    §1.1), but the files and views of the full study (note, drawing, quantities, Studio) are those
    of the shaft: NotImplementedError until they are adapted (ui_fr run_errors.columns)."""
    if p.support_type == "columns":
        raise NotImplementedError("columns support: full study files not available yet (N1: engine)")
    t_start = time.perf_counter()
    out = Path(out_root) / slugify(p.project_name) if out_root is not None else None
    ocfg = load_config("outputs")
    fnames = ocfg["files"]
    mat = load_config("materials")

    mat_res, s_mat = bael91.materials(mat=mat)
    hi = m1.HydraulicsInput.from_project(p)
    t0 = time.perf_counter()
    r1, s1 = m1.run(hi)
    t_m1 = time.perf_counter() - t0
    fig_dir = out / fnames["figures_dir"] if out else None
    design = dl.design_for_project(p, out_dir=fig_dir)
    epa_dir = out / fnames["epanet_dir"] if out else None
    r1b, s1b = m1b.run_demo(hi, r1, design.geometry, out_dir=epa_dir)

    trace = Trace()
    trace.add(*s1, *s1b, *s_mat, *design.steps)

    def dump(m: Any) -> dict[str, Any]:
        return m.model_dump(mode="json")

    results: dict[str, dict[str, Any]] = {
        "M1": dump(r1),
        "M1b": dump(r1b),
        "M2": dump(design.geometry),
        "M3": dump(design.loads),
        "M4": dump(design.structure),
        "M5": {**dump(design.rc), "materials": dump(mat_res)},
        "M6": dump(design.foundation),
        "LOOP": {
            "converged": design.converged,
            "iterations": [dump(i) for i in design.iterations],
            "runtime_s": design.runtime_s,
        },
        "hypotheses": _hypotheses(p, mat, load_config("rc_design")),
        "meta": {
            "date": date or _dt.date.today().isoformat(),
            "slug": slugify(p.project_name),
            "module_runtime_s": {"M1": t_m1, "M1b": r1b.runtime_s, **design.module_runtime_s},
        },
        "files": {},
    }
    t0 = time.perf_counter()
    q = m8.quantities(results)
    r8, s8 = m8.cost(q, load_config("costs"))
    ratios, ratio_total, s_ratio = m8.steel_ratios(q)
    results["M8"] = {
        **dump(r8),
        "steel_ratios": [dump(r) for r in ratios],
        "ratio_kg_m3": ratio_total,
    }
    results["meta"]["module_runtime_s"]["M8"] = time.perf_counter() - t0
    trace.add(*s8, *s_ratio)
    study = StudyResult(inputs=p, trace=trace, results=results)
    if out is not None:
        write_outputs(study, out)
    study.results["meta"]["runtime_s"] = time.perf_counter() - t_start
    return study


def write_outputs(study: StudyResult, out: Path) -> dict[str, str]:
    """Write every file of spec_outputs §1 into `out`; returns {kind: path}."""
    from hydra_etudes import m7_drawing, m8_quantities, m9_report, report_xlsx

    ocfg = load_config("outputs")
    fnames, notice = ocfg["files"], ocfg["notice"]
    out.mkdir(parents=True, exist_ok=True)
    files = study.results["files"]
    for kind in ("M1b", "M4"):
        files.update({f"{kind}_{k}": v for k, v in study.results[kind].get("files", {}).items()})

    times = study.results.setdefault("meta", {}).setdefault("module_runtime_s", {})

    def timed(module: str, writer: Any, target: Path) -> None:
        t0 = time.perf_counter()
        writer(study, target)
        times[module] = times.get(module, 0.0) + time.perf_counter() - t0

    def path(kind: str) -> Path:
        files[kind] = str(out / fnames[kind])
        return out / fnames[kind]

    path("trace").write_text(
        json.dumps({"notice": notice, **study.trace.to_dict()}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    timed("M7", m7_drawing.write_dxf, path("drawing"))
    timed("M8", m8_quantities.write_xlsx, path("quantities"))
    report_xlsx.write_epanet(study, path("epanet"))
    report_xlsx.write_structure(study, path("structure"))
    path("results")
    path("note")
    timed("M9", m9_report.write_docx, out / fnames["note"])
    (out / fnames["results"]).write_text(
        json.dumps(
            {"notice": notice, **study.model_dump(mode="json", exclude={"trace"})},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    return dict(files)
