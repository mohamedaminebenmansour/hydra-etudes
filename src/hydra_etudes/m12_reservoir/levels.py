"""Levels of a new reservoir (spec_M12_nouveau_reservoir §0 step 3).
PROTOTYPE, not for construction.

The radier level, its height above the ground and the overflow level are those of M1 (3.7):
  Cr = CTN_crit + Pmin + dH,  Hs = Cr - CTN_tank,  CTP = Cr + Hw.
The critical node and the losses to it are the intake's answers, or are read on an M11 network
(`critical_from_study`): the network is solved by M11 (`project.run_network`, case of
reservoir_selection.yaml network_study.case); at each demand node the loss from the reservoir is
dH_i = H0 - H_i and the head the node needs without its pressure is z_i + dH_i; the critical node is
the one with the largest value, its level and loss go to M1 (one formula of Cr: M1's).
M12 adds the radier levels available to the ground types (ground - burial of ground_tank.yaml) and
their margins over the required level, which decide ground / semi-buried / elevated.
Steps M12.LEV.* (section 12.3).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m1_hydraulics import HydraulicsResult
from hydra_etudes.m11_etude_aep.project import run_network
from hydra_etudes.m12_reservoir.intake import ReservoirProject
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "12.3"
REF = "spec_M12 §0 étape 3"
Category = Literal["ground", "semi_buried", "elevated"]
GROUND_TYPES = ("ground", "semi_buried")


class CriticalNode(BaseModel):
    study: str
    case: str
    node: str
    z_m: float
    dH_m: float
    H0_m: float
    required_head_m: float  # z + dH


class LevelsResult(BaseModel):
    ground_m: float
    Cr_m: float  # required radier level (M1)
    Hs_m: float  # its height above the ground (M1)
    CTP_m: float  # overflow level (M1)
    C_fire_m: float
    Hw_m: float
    burial_m: dict[str, float]  # ground type -> raft top below the ground
    Cr_available_m: dict[str, float]  # ground type -> radier level available
    margin_m: dict[str, float]  # ground type -> Cr_available - Cr (>= 0: feasible by the levels)
    category: Category
    critical: CriticalNode | None = None


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def critical_from_study(
    name: str,
    data_dir: Path | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> tuple[CriticalNode, list[CalcStep]]:
    """Critical node of an M11 study network (M11.NET steps of the case, then M12.LEV.NET)."""
    sel = load_config("reservoir_selection") if cfg is None else cfg
    ns = sel["network_study"]
    data_dir = repo_root() / ns["data_root"] / name if data_dir is None else Path(data_dir)
    case = str(ns["case"])
    net, net_steps = run_network(name, data_dir, run_epanet=False)
    if case not in net.cases:
        raise ValueError(f"étude {name} : cas {case!r} absent ({', '.join(net.cases)})")
    res = net.cases[case]
    H0 = res.nodes[net.input.reservoir].H_m
    rec = Recorder("M12.LEV.NET", REF)
    req: dict[str, tuple[float, float, float]] = {}
    for n in net.input.nodes:
        if n.type == "reservoir" or net.input.demands_l_s[case].get(n.id, 0.0) <= 0.0:
            continue
        dH = rec(
            f"dH.N{n.id}", SECTION, f"Pertes de charge du réservoir au nœud {n.id} ({case})",
            "dH = H0 - H_i", {"H0": H0, "H_i": res.nodes[n.id].H_m},
            lambda H0, H_i: H0 - H_i, "m", f"M11.NET.{case}.H.N{n.id}",
        )  # fmt: skip
        Hreq = rec(
            f"Hreq.N{n.id}", SECTION, f"Charge requise sans la pression au nœud {n.id}",
            "H_req = z_i + dH", {"z_i": n.elevation_m, "dH": dH}, lambda z_i, dH: z_i + dH, "m",
            "nodes.csv elev_m",
        )  # fmt: skip
        req[n.id] = (n.elevation_m, dH, Hreq)
    if not req:
        raise ValueError(f"étude {name} : aucun nœud avec une demande dans le cas {case!r}")
    crit = max(req, key=lambda k: req[k][2])
    z, dH, Hreq = req[crit]
    rec.info(
        "critique", SECTION, "Nœud critique du réseau",
        f"nœud {crit} : z = {z:.2f} m, dH = {dH:.2f} m, z + dH = {Hreq:.2f} m (le plus grand des "
        f"{len(req)} nœuds desservis, étude {name}, cas {case})",
        "reservoir_selection.network_study",
    )  # fmt: skip
    return CriticalNode(
        study=name, case=case, node=crit, z_m=z, dH_m=dH, H0_m=H0, required_head_m=Hreq
    ), net_steps + rec.steps


def run(
    project: ReservoirProject,
    hyd: HydraulicsResult,
    critical: CriticalNode | None = None,
    ground_tank: Mapping[str, Any] | None = None,
) -> tuple[LevelsResult, list[CalcStep]]:
    """Ground types' radier levels and margins from the M1 levels."""
    gt = load_config("ground_tank") if ground_tank is None else ground_tank
    lev = hyd.levels
    if lev is None:
        raise ValueError("niveaux non calculés par M1 : cote du site ou du point critique absente")
    rec = Recorder("M12.LEV", REF)
    TN = float(project.value("cote_tn_m"))
    burial: dict[str, float] = {}
    available: dict[str, float] = {}
    margin: dict[str, float] = {}
    for t in GROUND_TYPES:
        burial[t] = float(gt["buried_depth_m"][t])
        available[t] = rec(
            f"Cr_dispo.{t}", SECTION, f"Cote du radier disponible ({t})", "Cr_dispo = CTN - e",
            {"CTN": TN, "e": burial[t]}, lambda CTN, e: CTN - e, "m",
            f"ground_tank.buried_depth_m.{t} (DEMO)",
        )  # fmt: skip
        margin[t] = rec(
            f"marge.{t}", SECTION, f"Marge du radier disponible sur le radier requis ({t})",
            "marge = Cr_dispo - Cr", {"Cr_dispo": available[t], "Cr": lev.Cr_m},
            lambda Cr_dispo, Cr: Cr_dispo - Cr, "m", "M1.LEV.Cr",
            note="marge >= 0 : le type est possible par les niveaux",
        )  # fmt: skip
    if lev.Hs_m > 0:
        category: Category = "elevated"
    elif margin["semi_buried"] >= 0:
        category = "semi_buried"
    else:
        category = "ground"
    words = {"elevated": "surélevé", "semi_buried": "semi-enterré possible", "ground": "au sol"}
    rec.info(
        "categorie", SECTION, "Position du réservoir par rapport au terrain",
        f"Hs = {lev.Hs_m:.2f} m (M1.LEV.Hs) : réservoir {words[category]}",
    )  # fmt: skip
    return LevelsResult(
        ground_m=TN, Cr_m=lev.Cr_m, Hs_m=lev.Hs_m, CTP_m=lev.CTP_m, C_fire_m=lev.C_fire_m,
        Hw_m=lev.CTP_m - lev.Cr_m, burial_m=burial, Cr_available_m=available, margin_m=margin,
        category=category, critical=critical,
    ), rec.steps  # fmt: skip
