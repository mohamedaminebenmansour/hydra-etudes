"""Network of one AEP project: data/real/<name>/ files + config/etude_aep.yaml -> both cases.

Reads nodes.csv (demands per case), pipes.csv and the optional nodes_xy.csv (lat, lon).
Only the inputs of the study are read; HGL, pressures, flows, velocities and losses are computed
by network.py, the columns of the study's results in the CSV are never used here.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep.network import (
    HazenWilliams,
    Node,
    Pipe,
    PipeClass,
    PnRule,
    PressureCriteria,
    TreeResult,
    pipe_classes,
    solve_tree,
)
from hydra_etudes.trace import CalcStep

NODE_COLUMNS = ("node", "type", "elev_m")
PIPE_COLUMNS = ("pipe", "from_node", "to_node", "length_m", "diam_int_mm", "hw_c")
COORD_FILE = "nodes_xy.csv"


class NetworkInput(BaseModel):
    """Read data. `demands_l_s[case][node]`, `coords[node] = (lat, lon)`."""

    nodes: list[Node]  # demand 0: demands are per case
    pipes: list[Pipe]
    reservoir: str
    demands_l_s: dict[str, dict[str, float]]
    coords: dict[str, tuple[float, float]]


class ProjectNetwork(BaseModel):
    name: str
    hw: HazenWilliams
    input: NetworkInput
    cases: dict[str, TreeResult]
    classes: dict[str, PipeClass]


def _rows(path: Path, columns: tuple[str, ...]) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in columns if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name} : colonnes absentes {', '.join(missing)}")
        return [{k: (v or "").strip() for k, v in row.items() if k} for row in reader]


def _number(row: dict[str, str], key: str, file: str) -> float:
    try:
        return float(row[key])
    except (KeyError, ValueError):
        raise ValueError(f"{file} : valeur {key!r} illisible ({row.get(key)!r})") from None


def read_input(data_dir: Path, cases: dict[str, Any]) -> NetworkInput:
    """Raises FileNotFoundError (missing file) or ValueError (French, unreadable content)."""
    columns = NODE_COLUMNS + tuple(c["demand_column"] for c in cases.values())
    node_rows = _rows(data_dir / "nodes.csv", columns)
    pipe_rows = _rows(data_dir / "pipes.csv", PIPE_COLUMNS)
    nodes = [
        Node(id=r["node"], type=r["type"], elevation_m=_number(r, "elev_m", "nodes.csv"))
        for r in node_rows
    ]
    reservoirs = [n.id for n in nodes if n.type == "reservoir"]
    if len(reservoirs) != 1:
        raise ValueError(
            f"nodes.csv : un seul nœud de type reservoir attendu, {len(reservoirs)} trouvé(s)"
        )
    demands = {
        case: {
            r["node"]: _number(r, c["demand_column"], "nodes.csv") if r[c["demand_column"]] else 0.0
            for r in node_rows
        }
        for case, c in cases.items()
    }
    pipes = [
        Pipe(
            id=r["pipe"],
            from_node=r["from_node"],
            to_node=r["to_node"],
            length_m=_number(r, "length_m", "pipes.csv"),
            diam_int_m=_number(r, "diam_int_mm", "pipes.csv") / 1000.0,
            hw_c=_number(r, "hw_c", "pipes.csv"),
        )  # fmt: skip
        for r in pipe_rows
    ]
    coords: dict[str, tuple[float, float]] = {}
    xy = data_dir / COORD_FILE
    if xy.is_file():
        for r in _rows(xy, ("node", "lat", "lon")):
            if r["lat"] and r["lon"]:
                coords[r["node"]] = (_number(r, "lat", COORD_FILE), _number(r, "lon", COORD_FILE))
    return NetworkInput(
        nodes=nodes, pipes=pipes, reservoir=reservoirs[0], demands_l_s=demands, coords=coords
    )


def hazen_williams(cfg: dict[str, Any], exponent: str | float) -> HazenWilliams:
    """`exponent` = 'default' | 'legacy' (config keys) or a number."""
    hw = cfg["hazen_williams"]
    n = hw[f"exponent_{exponent}"] if isinstance(exponent, str) else float(exponent)
    return HazenWilliams(k=hw["k"], n=n, n_d=hw["n_d"])


def run_network(
    name: str, data_dir: Path, exponent: str | float | None = None
) -> tuple[ProjectNetwork, list[CalcStep]]:
    """Both cases of config `projects.<name>` and the DE / PN of each pipe."""
    cfg = load_config("etude_aep")
    project = cfg["projects"][name]
    data = read_input(data_dir, project["cases"])
    hw = hazen_williams(cfg, project["hw_exponent"] if exponent is None else exponent)
    steps: list[CalcStep] = []
    results: dict[str, TreeResult] = {}
    for case, c in project["cases"].items():
        crit = cfg["pressure_checks"].get(case, {})
        nodes = [
            n.model_copy(update={"demand_m3_s": data.demands_l_s[case][n.id] / 1000.0})
            for n in data.nodes
        ]
        res, s = solve_tree(
            nodes,
            data.pipes,
            data.reservoir,
            c["reservoir_head_m"],
            hw,
            case,
            PressureCriteria(
                min_m=crit.get("min_m"),
                max_m=crit.get("max_m"),
                reference=f"etude_aep.pressure_checks.{case}",
            ),  # fmt: skip
            case_title=c["title"],
            head_reference=f"etude_aep.projects.{name}.cases.{case}.reservoir_head_m",
        )
        results[case] = res
        steps += s
    rule = cfg["pn_rule"]
    classes, s = pipe_classes(
        data.pipes,
        results[rule["case"]],
        {int(k): int(v) for k, v in project["de_from_internal_mm"].items()},
        PnRule(
            threshold_m=rule["threshold_m"],
            pn_above=rule["pn_above"],
            pn_default=rule["pn_default"],
        ),  # fmt: skip
        de_reference=f"etude_aep.projects.{name}.de_from_internal_mm",
    )
    steps += s
    return ProjectNetwork(name=name, hw=hw, input=data, cases=results, classes=classes), steps
