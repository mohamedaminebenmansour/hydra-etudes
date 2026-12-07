"""Steps 1-4 of a new reservoir (spec_M12_nouveau_reservoir §0): intake, need and capacity, levels,
type candidates. PROTOTYPE, not for construction.

`run(path)` reads a reservoir_project.yaml (data/demo/nouveau_reservoir.yaml for the demo) and
returns (PreliminaryResult, steps). When the intake names an M11 study network
(reseau.etude_reseau), the critical node and the losses to it are read on that network and replace
the answers cote_point_critique_m / pertes_point_critique_m (origin « donnée du maître d'ouvrage »).
No CLI yet (N6), no AI (N7).
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir import candidates, intake, levels, need
from hydra_etudes.m12_reservoir.candidates import TypesResult
from hydra_etudes.m12_reservoir.intake import ReservoirProject
from hydra_etudes.m12_reservoir.levels import LevelsResult
from hydra_etudes.m12_reservoir.need import NeedResult
from hydra_etudes.trace import CalcStep, Trace, make_step

DEMO_FILE = Path(__file__).resolve().parents[3] / "data" / "demo" / "nouveau_reservoir.yaml"


class PreliminaryResult(BaseModel):
    project: ReservoirProject
    need: NeedResult
    levels: LevelsResult
    types: TypesResult


def run_project(
    project: ReservoirProject, steps_in: list[CalcStep] | None = None
) -> tuple[PreliminaryResult, list[CalcStep]]:
    """Steps 2-4 on an intake already read (steps_in = its M12.IN steps)."""
    cfgs = {
        name: load_config(name)
        for name in ("reservoir_selection", "ground_tank", "etude_aep", "columns")
    }
    steps = list(steps_in or [])
    critical = None
    study = project.value("etude_reseau")
    if study:
        critical, s = levels.critical_from_study(str(study), cfg=cfgs["reservoir_selection"])
        steps += s
        src = f"étude {critical.study}, nœud {critical.node} (M12.LEV.NET)"
        replaced = {"cote_point_critique_m": critical.z_m, "pertes_point_critique_m": critical.dH_m}
        steps = [s for s in steps if s.id not in {f"M12.IN.{k}" for k in replaced}]
        for qid, value in replaced.items():
            project = project.replace(qid, value, "owner", src)
            a = project.answers[qid]
            steps.append(
                make_step(
                    f"M12.IN.{qid}", a.text, f"{qid} = valeur retenue", {}, value, a.unit,
                    f"M12.LEV.NET.critique ({critical.study})", section=intake.SECTION,
                    note=f"{a.label} ; {src}",
                )  # fmt: skip
            )
        project = project.model_copy(update={"warnings": [*project.warnings, (
            f"Point critique lu sur le réseau de l'étude {critical.study} : nœud {critical.node} "
            "(remplace la cote et les pertes saisies)."
        )]})  # fmt: skip
    nd, s = need.run(project, cfgs)
    steps += s
    lv, s = levels.run(project, nd.hydraulics, critical, cfgs["ground_tank"])
    steps += s
    ty, s = candidates.run(project, nd, lv, cfgs)
    steps += s
    Trace(steps=steps)  # unique ids
    return PreliminaryResult(project=project, need=nd, levels=lv, types=ty), steps


def run(path: Path | str = DEMO_FILE) -> tuple[PreliminaryResult, list[CalcStep]]:
    project, s0 = intake.load(path)
    return run_project(project, s0)
