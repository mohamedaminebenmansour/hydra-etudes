"""An M11 study rebuilt as an M13 network project and calculated by M13 (ref_09
`chaamba_round_trip`, spec_M13 §6). PROTOTYPE, not for construction.

Input files of the study only (m11_etude_aep.project.read_input: nodes.csv node, type, elev_m and
the demand columns; pipes.csv ends, length, internal diameter, C), never its results:
- nodes: names = study ids; the reservoir at the head of each M11 case (etude_aep.yaml
  projects.<name>.cases); demands = R5 `demand.from_m11_study` (peak case stored on the model),
  the static case = peak x the study's coefficient (`demand.case_coefficients` with project.yaml);
- geometry: nodes_xy.csv (placed on the M11 map, WGS 84) when every node is placed, else a
  synthetic plan (x = distance along the pipes from the reservoir, m11_etude_aep.layout; one row
  per branch, `calc.rebuild.row_spacing_m`): pipes on another row are longer on the plan than in
  the study, and the study length is kept (flagged `length_study_m`);
- pipes: Di and C of the study, DE from the study's mapping (de_from_internal_mm);
- calculation: m13_reseau.calc (EPANET path) with the exponent of the study (1.85, legacy).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import layout, placement
from hydra_etudes.m11_etude_aep import project as m11_project
from hydra_etudes.m13_reseau import calc, demand, io_inp
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.trace import CalcStep

BY = "rebuild"


class Rebuilt(BaseModel):
    """The calculation of the rebuilt study, per M13 case."""

    name: str
    geometry: str  # "nodes_xy.csv" | "synthétique"
    hw_exponent: float
    cases: dict[str, calc.CaseResult]  # M13 case -> result
    m11_case: dict[str, str]  # M13 case -> M11 case
    lengths_wrong: list[str]  # pipes whose calculation length is not the study length
    lengths_overridden: int  # pipes whose study length differs from the plan (flagged)
    static_demand_diff_m3_s: float  # |k_static x D_peak - D_static of the study| max


def _study(name: str, aep: Mapping[str, Any]) -> Mapping[str, Any]:
    if name not in aep["projects"]:
        raise ValueError(f"Étude {name!r} absente de config/etude_aep.yaml projects")
    return aep["projects"][name]


def build_project(name: str, data_dir: str | Path, head_m: float, *,
                  cfg: Mapping[str, Any] | None = None) -> tuple[m.Project, str, list[CalcStep]]:  # fmt: skip
    """Project of the study (reservoir head `head_m`, peak demands on the nodes) and the kind
    of geometry used."""
    c = cfg or load_config("network_design")
    aep = load_config("etude_aep")
    st = _study(name, aep)
    data_dir = Path(data_dir)
    data = m11_project.read_input(data_dir, dict(st["cases"]))
    placed = placement.read_placed(data_dir / "nodes_xy.csv")
    ids = [n.id for n in data.nodes]
    if ids and all(i in placed for i in ids):
        geometry = "nodes_xy.csv"
        project = m.new_project(f"{name} (reconstruit)", cfg=c)
        where = {i: {"lonlat": (placed[i].lon, placed[i].lat)} for i in ids}
    else:
        geometry = "synthétique"
        project = m.new_project(f"{name} (reconstruit)", local=True, cfg=c)
        slots = layout.tree_layout(data.nodes, data.pipes, data.reservoir, 1.0)
        dy = float(c["calc"]["rebuild"]["row_spacing_m"])
        where = {i: {"xy": (s.distance_m, -dy * s.row)} for i, s in slots.items()}
    # the study's software had no minor losses: the rebuilt project keeps its numbers (C5)
    project = project.model_copy(update={"rules": {**project.rules, "minor_loss_pct": 0.0}})
    nid: dict[str, str] = {}
    for n in data.nodes:
        if n.id == data.reservoir:
            kind, props = "reservoir", {"elevation_m": n.elevation_m, "head_m": head_m}
        else:
            kind, props = "junction", {"elevation_m": n.elevation_m}
        project, nid[n.id], _ = m.add_node(project, kind, props=props, source="import", by=BY,  # type: ignore[arg-type]
                                           name=n.id, cfg=c, **where[n.id])  # fmt: skip
    de_map = {int(k): int(v) for k, v in st.get("de_from_internal_mm", {}).items()}
    steps: list[CalcStep] = []
    for p in data.pipes:
        de = de_map.get(round(p.diam_int_m * 1000.0))
        project, _, s = m.add_pipe(
            project, nid[p.from_node], nid[p.to_node], di_m=p.diam_int_m, hw_c=p.hw_c,
            length_study_m=p.length_m, source="import", by=BY, name=p.id, cfg=c,
            **({"de_mm": de} if de is not None else {}),
        )  # fmt: skip
        steps += s
    dem, s = demand.from_m11_study(name, data_dir, project=project, cfg=c, aep_cfg=aep)
    steps += s
    project = demand.store(project, dem["peak"], by=BY)
    return project, geometry, steps


def case_coefficients(name: str, data_dir: str | Path,
                      cfg: Mapping[str, Any] | None = None) -> dict[str, tuple[float, str]]:  # fmt: skip
    """Coefficients of the cases: project.yaml of the study (design_rules) if present."""
    aep = load_config("etude_aep")
    f = Path(data_dir) / aep["project_file"]["name"]
    raw = yaml.safe_load(f.read_text(encoding="utf-8")) if f.is_file() else {}
    return demand.case_coefficients(cfg, raw)


def rebuild(name: str, data_dir: str | Path, *,
            cfg: Mapping[str, Any] | None = None) -> tuple[Rebuilt, list[CalcStep]]:  # fmt: skip
    """Rebuild the study and calculate each case of `demand.m11_cases` with M13."""
    c = cfg or load_config("network_design")
    aep = load_config("etude_aep")
    st = _study(name, aep)
    opts = calc.options(c, hw_exponent=st["hw_exponent"])
    coefs = case_coefficients(name, data_dir, c)
    mapping = {k: v for k, v in c["demand"]["m11_cases"].items() if v in st["cases"]}
    out: dict[str, calc.CaseResult] = {}
    steps: list[CalcStep] = []
    geometry = ""
    lengths_wrong: list[str] = []
    overridden = 0
    for case, m11 in mapping.items():
        project, geometry, s = build_project(name, data_dir, float(st["cases"][m11]
                                                                   ["reservoir_head_m"]), cfg=c)  # fmt: skip
        steps += s
        r, s = calc.run_case(project, case, opts, c, coefficients=coefs)
        out[case] = r
        steps += s
        if case == next(iter(mapping)):
            wn = io_inp.to_wntr(project, c)
            for p in project.pipes.values():
                study = float(p.length_study_m.value) if p.length_study_m else None  # type: ignore[arg-type]
                got = float(wn.get_link(p.name).length)
                if study is None or not p.length_is_study or abs(got - study) > 1e-9:
                    lengths_wrong.append(f"{p.name} : {got} m (étude {study})")
                elif abs(float(p.length_geom_m.value) - study) > 1e-6:  # type: ignore[arg-type]
                    overridden += 1
    # static demands of M13 (k x peak) vs the static column of the study
    dem, _ = demand.from_m11_study(name, data_dir, cfg=c, aep_cfg=aep)
    k = coefs["static"][0] if "static" in coefs else 0.0
    diff = max((abs(k * dem["peak"].values_m3_s.get(n, 0.0) - v)
                for n, v in dem.get("static", dem["peak"]).values_m3_s.items()), default=0.0)  # fmt: skip
    return Rebuilt(name=name, geometry=geometry, hw_exponent=opts.hw_exponent, cases=out,
                   m11_case=mapping, lengths_wrong=lengths_wrong, lengths_overridden=overridden,
                   static_demand_diff_m3_s=diff), m.unique_steps(steps)  # fmt: skip
