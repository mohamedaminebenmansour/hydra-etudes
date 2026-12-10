"""Whole AEP study of a project (spec_M11 §2): every module once, one list of steps.

No engineering here: the modules compute, this file only runs them in order and keeps one copy of
the loader steps (M11.PRJ.*), which every module records.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import demand as dem
from hydra_etudes.m11_etude_aep import pumping as pmp
from hydra_etudes.m11_etude_aep import quantities as qty
from hydra_etudes.m11_etude_aep import reservoir_behaviour as rb
from hydra_etudes.m11_etude_aep import water_hammer as wh
from hydra_etudes.m11_etude_aep.project import ProjectNetwork, run_network
from hydra_etudes.m11_etude_aep.settings import settings
from hydra_etudes.m11_etude_aep.study_input import ProjectData, read_project
from hydra_etudes.trace import CalcStep


class AepStudy(BaseModel):
    name: str
    title: str  # config projects.<name>.title
    source: str  # citation of the public study (config projects.<name>.source)
    project: ProjectData
    demand: dem.DemandResult
    reservoir: rb.ReservoirResult
    pumping: pmp.PumpingResult
    network: ProjectNetwork
    water_hammer: wh.WaterHammerResult
    quantities: qty.QuantitiesResult


def unique_steps(*groups: list[CalcStep]) -> list[CalcStep]:
    """Steps in order, one per id (the loader steps are recorded by every module)."""
    out: dict[str, CalcStep] = {}
    for g in groups:
        for s in g:
            out.setdefault(s.id, s)
    return list(out.values())


def run_study(name: str, data_dir: Path) -> tuple[AepStudy, list[CalcStep]]:
    """project.yaml + CSV files of `data_dir` and config `projects.<name>`. Raises KeyError (project
    not in the config), FileNotFoundError or ValueError (French, data not valid)."""
    cfg = load_config("etude_aep")
    pcfg = settings(cfg, name, data_dir)
    data_dir = Path(data_dir)
    project, s0 = read_project(name, data_dir, cfg)
    demand_res, s1 = dem.run(project, cfg)
    reservoir_res, s2 = rb.run_reservoir(name, data_dir)
    pumping_res, s3 = pmp.run(project, demand_res, cfg)
    net, s4 = run_network(name, data_dir)
    wh_res, s5 = wh.run_water_hammer(name, data_dir)
    qty_res, s6 = qty.run(project, net, cfg)
    study = AepStudy(
        name=name, title=pcfg["title"], source=pcfg["source"], project=project,
        demand=demand_res, reservoir=reservoir_res, pumping=pumping_res, network=net,
        water_hammer=wh_res, quantities=qty_res,
    )  # fmt: skip
    return study, unique_steps(s0, s1, s2, s3, s4, s5, s6)
