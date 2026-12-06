"""EPANET (WNTR) model of an AEP network and cross-check of the tree solver (spec_M11 §2.4).

PROTOTYPE, not for construction. The model holds the same data as network.solve_tree: the
reservoir node at the head H0 of the case, one junction per node (elevation, demand of the case),
one pipe per pipe (length, internal diameter, Hazen-Williams C). EPANET always uses the
Hazen-Williams exponent 1.852 (its own constants): its heads are compared with our solver run
with the same exponent (Check), and with the adopted exponent of the project (difference only,
e.g. 1.85 for the study of Chaâmba). Steps `M11.NET.<case>.EPA.*`.
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import wntr
from pydantic import BaseModel

from hydra_etudes.m1b_epanet import _run_epanet
from hydra_etudes.m11_etude_aep.network import PREFIX, SECTION, Node, Pipe, TreeResult
from hydra_etudes.trace import CalcStep, check, step

REF = "EPANET 2.2 (WNTR) ; spec_M11 §2.4"


class EpanetCheck(BaseModel):
    case: str
    exponent_epanet: float  # exponent of the solver run compared with EPANET (Check)
    exponent_adopted: float
    heads_m: dict[str, float]  # EPANET head per node
    diff_same_m: dict[str, float]  # H_EPANET - H (solver, exponent_epanet)
    diff_adopted_m: dict[str, float]  # H_EPANET - H (solver, adopted exponent)
    max_diff_m: float
    worst_node: str
    allowed_m: float
    ok: bool
    steps: dict[str, list[str]]  # node -> its step ids


def build(
    nodes: Sequence[Node],
    pipes: Sequence[Pipe],
    reservoir: str,
    H0_m: float,
    ecfg: Mapping[str, Any],
) -> Any:
    """WNTR model of one demand case (demands of `nodes`, m3/s)."""
    wn = wntr.network.WaterNetworkModel()
    wn.name = "PROTOTYPE - NOT FOR CONSTRUCTION"
    opt = wn.options
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # "units of the roughness": no pipe exists yet
        opt.hydraulic.headloss = "H-W"
    opt.hydraulic.inpfile_units = ecfg["inp_units"]
    opt.hydraulic.accuracy = ecfg["accuracy"]
    opt.time.duration = 0
    for n in nodes:
        if n.id == reservoir:
            wn.add_reservoir(n.id, base_head=H0_m)
        else:
            wn.add_junction(n.id, base_demand=n.demand_m3_s, elevation=n.elevation_m)
    for p in pipes:
        wn.add_pipe(
            p.id, p.from_node, p.to_node, length=p.length_m, diameter=p.diam_int_m,
            roughness=p.hw_c,
        )  # fmt: skip
    return wn


def write_inp(wn: Any, path: str | Path) -> Path:
    """Write the .inp file (opens in the EPANET program)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wntr.network.write_inpfile(wn, str(path), units=wn.options.hydraulic.inpfile_units)
    return path


def run_heads(wn: Any) -> dict[str, float]:
    """Head of every node after one EPANET steady-state run (heads are float32 in EPANET)."""
    heads = _run_epanet(wn).node["head"].iloc[0]
    return {str(k): float(v) for k, v in heads.items()}


def cross_check(
    heads: Mapping[str, float],
    same: TreeResult,
    adopted: TreeResult,
    exponent_epanet: float,
    exponent_adopted: float,
    ecfg: Mapping[str, Any],
    *,
    reference: str = "etude_aep.epanet",
) -> tuple[EpanetCheck, list[CalcStep]]:
    """Heads of EPANET vs the solver: `same` (EPANET's exponent, checked) and `adopted` (shown).

    Allowed difference = max(max_diff_pct x total head loss / 100, head_resolution_m).
    """
    case = adopted.case
    pre = f"{PREFIX}.{case}.EPA"
    steps: list[CalcStep] = []
    per_node: dict[str, list[str]] = {}
    d_same: dict[str, float] = {}
    d_adopted: dict[str, float] = {}
    tag_same = f"{exponent_epanet:g}"
    tag_adopted = f"{exponent_adopted:g}"
    for nid in same.nodes:
        h = step(
            f"{pre}.H.N{nid}",
            f"Charge au nœud {nid} calculée par EPANET (Hazen-Williams, exposant {tag_same})",
            "H_EPANET = résultat EPANET",
            {"H_EPANET": heads[nid]},
            lambda H_EPANET: H_EPANET,
            "m",
            REF,
            section=SECTION,
        )
        a = step(
            f"{pre}.DIFF.N{nid}",
            f"Écart EPANET - solveur au nœud {nid} (même exposant {tag_same})",
            "ecart = H_EPANET - H",
            {"H_EPANET": heads[nid], "H": same.nodes[nid].H_m},
            lambda H_EPANET, H: H_EPANET - H,
            "m",
            REF,
            section=SECTION,
        )
        b = step(
            f"{pre}.DIFF_ADOPTE.N{nid}",
            f"Écart EPANET (exposant {tag_same}) - solveur adopté (exposant {tag_adopted}) "
            f"au nœud {nid}",
            "ecart = H_EPANET - H",
            {"H_EPANET": heads[nid], "H": adopted.nodes[nid].H_m},
            lambda H_EPANET, H: H_EPANET - H,
            "m",
            REF,
            section=SECTION,
            note="Différence attendue : exposants différents (pas une erreur de calcul)."
            if exponent_epanet != exponent_adopted
            else "",
        )
        steps += [h, a, b]
        per_node[nid] = [h.id, a.id, b.id]
        d_same[nid] = float(a.value)
        d_adopted[nid] = float(b.value)
    worst = max(d_same, key=lambda k: abs(d_same[k]))
    h_min = min(same.nodes.values(), key=lambda n: n.H_m)
    loss = step(
        f"{pre}.dH_total",
        f"Perte de charge totale du cas (solveur, exposant {tag_same})",
        "dH = H0 - H_min",
        {"H0": same.H0_m, "H_min": h_min.H_m},
        lambda H0, H_min: H0 - H_min,
        "m",
        "spec_M11 §2.4",
        section=SECTION,
        note=f"H_min au nœud {h_min.id}",
    )
    allowed = step(
        f"{pre}.ecart_adm",
        "Écart admissible entre EPANET et le solveur",
        "ecart_adm = max(p * dH / 100, r)",
        {"p": ecfg["max_diff_pct"], "dH": float(loss.value), "r": ecfg["head_resolution_m"]},
        lambda p, dH, r: max(p * dH / 100.0, r),
        "m",
        reference,
        section=SECTION,
    )
    diff = abs(d_same[worst])
    c = check(
        f"{pre}.check_ecart",
        f"Contrôle du solveur par EPANET (écart maximal, nœud {worst})",
        "ecart_max <= ecart_adm",
        diff,
        float(allowed.value),
        "m",
        reference,
        sense="<=",
        lhs_symbol="ecart_max",
        rhs_symbol="ecart_adm",
        section=SECTION,
        note=f"{len(d_same)} nœuds comparés ; EPANET utilise ses propres constantes de "
        "Hazen-Williams (exposant 1.852).",
    )
    steps += [loss, allowed, c]
    result = EpanetCheck(
        case=case,
        exponent_epanet=exponent_epanet,
        exponent_adopted=exponent_adopted,
        heads_m=dict(heads),
        diff_same_m=d_same,
        diff_adopted_m=d_adopted,
        max_diff_m=diff,
        worst_node=worst,
        allowed_m=float(allowed.value),
        ok=bool(c.check.ok),
        steps=per_node,
    )
    return result, steps
