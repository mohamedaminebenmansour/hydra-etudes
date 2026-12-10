"""Variants of one pipe for the sliders of the Studio (spec_studio_reseau §1, §4).

`flow_head` = steady state for a range of flows Q and upstream levels H0; `closures` = water hammer
for a range of closure times. Every node is calculated here with the functions of `hydraulics` and
`water_hammer`: the browser only chooses a node, it never calculates nor interpolates. The variants
are for display: they have no CalcStep, only the adopted values of the study do.
Nodes: config/network_outputs.yaml `studio`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from hydra_etudes import criteria
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import hydraulics, water_hammer
from hydra_etudes.m10_reseau.hydraulics import HydraulicsResult, to_bar
from hydra_etudes.m10_reseau.scenarios import ProfileStudy
from hydra_etudes.m10_reseau.water_hammer import WaterHammerResult

_EPS = 1e-9


class FlowNode(BaseModel):
    Q_l_s: float
    adopted: bool
    V_m_s: float
    J_m_m: float  # adopted formula, linear losses only
    dH_m: float  # total head loss
    H0_required_m: float  # lowest H0 that respects the minimum pressures


class HeadNode(BaseModel):
    H0_m: float
    adopted: bool
    Hs_m: float  # static level
    pn_line_m: float  # the pipe must stay above this level (static pressure = limit of the PN)
    P_stat_m: list[float]
    static: str  # one letter per point, see `static_classes`
    P_stat_max_bar: float
    P_stat_max_point: int


class Node(BaseModel):
    """One flow with one upstream level."""

    H_m: list[float]
    P_dyn_m: list[float]
    classes: str  # one letter per point, see `classes`
    P_dyn_min_m: float
    P_dyn_min_point: int
    P_dyn_end_m: float
    P_max_bar: float  # water hammer, closure time of the study
    P_min_m: float
    failed: list[str]  # ids of the checks of the study that this variant does not satisfy


class FlowHeadGrid(BaseModel):
    flows: list[FlowNode]
    heads: list[HeadNode]
    nodes: list[list[Node]]  # nodes[flow][head]


class ClosureNode(BaseModel):
    T_s: float
    adopted: bool
    minimum: bool  # first whole second from the shortest acceptable closure
    rapid: bool
    dH_m: float
    P_max_bar: float
    P_max_ratio: float  # P_max / PN
    P_max_point: int
    P_min_m: float
    P_min_point: int
    H_max_m: list[float]
    H_min_m: list[float]
    P_max_m: list[float]
    P_min_at_m: list[float]
    pn_line_m: float  # the pipe must stay above this level (P_stat + dH = k PN)
    classes: str
    failed: list[str]


# --------------------------------------------------------------------------- #
# Nodes
# --------------------------------------------------------------------------- #


def head_nodes(H0: float, required: float, cfg: Mapping[str, Any]) -> list[float]:
    """Whole levels around H0 and the required H0, at a regular step, with the exact H0."""
    low, high = min(H0, required) - cfg["below_m"], max(H0, required) + cfg["above_m"]
    step = next(
        (s for s in cfg["steps_m"] if (high - low) / s <= cfg["max_nodes"]), cfg["steps_m"][-1]
    )
    a, b = math.floor(low / step), math.ceil(high / step)
    return sorted({float(k * step) for k in range(a, b + 1)} | {H0})


def classes(P: Sequence[float], P_min: Sequence[float]) -> str:
    """Per point: n = below the atmospheric pressure, l = below the minimum, o = accepted."""
    return "".join(
        "n" if p < 0 else "l" if p < m else "o" for p, m in zip(P, P_min, strict=True)
    )


def static_classes(P_stat: Sequence[float], limit_m: float) -> str:
    """Per point: x = static pressure above the limit of the PN, o = accepted."""
    return "".join("x" if p > limit_m + _EPS else "o" for p in P_stat)


# --------------------------------------------------------------------------- #
# Q and H0
# --------------------------------------------------------------------------- #


def flow_head(
    study: ProfileStudy, index: int = 0, cfg: Mapping[str, Any] | None = None
) -> FlowHeadGrid:
    """Grid of the scenario `index` of a study (same formulas and checks as `hydraulics.run` and
    `water_hammer.run`, without their steps)."""
    cfg = cfg or load_config("network_outputs")["studio"]
    crit, hcfg = load_config("network_criteria"), load_config("hydraulics")
    hyd = criteria.network_hydraulics(study.resolved.kind, crit["hydraulics"])  # role (C5)
    wcfg = crit["water_hammer"]
    gamma = load_config("materials")["water"]["unit_weight_kn_m3"]
    res, surge, pipe = study.results[index], study.water_hammer[index], study.resolved.pipe
    scn, profile = res.scenario, study.profile
    pts = profile.points
    z, x = hydraulics.axis_levels(profile, pipe), [p.pk_m - pts[0].pk_m for p in pts]
    delivery, service, p_min = hydraulics.minimum_pressures(profile, scn, hyd)
    limit_bar, limit_m = res.PN_limit_bar, 100.0 * res.PN_limit_bar / gamma
    i_low = min(range(len(z)), key=z.__getitem__)
    surge_max = wcfg["k_surge"] * pipe.PN_bar
    ids = f"M10.HYD.{scn.id}", f"M10.WH.{scn.id}"

    heads = []
    for H0 in head_nodes(scn.H0_m, res.H0_required_m, cfg["head"]):
        Hs = max(H0, H0 if scn.Hs_m is None else scn.Hs_m)
        P_stat = [Hs - v for v in z]
        heads.append(HeadNode(
            H0_m=H0, adopted=H0 == scn.H0_m, Hs_m=Hs, pn_line_m=Hs - limit_m, P_stat_m=P_stat,
            static=static_classes(P_stat, limit_m), P_stat_max_bar=to_bar(Hs - z[i_low], gamma),
            P_stat_max_point=pts[i_low].point,
        ))  # fmt: skip

    flows, nodes = [], []
    for k in cfg["flow_factors"]:
        Q = k * scn.Q_m3_s
        V = hydraulics.velocity(Q, pipe.Di_m)
        J = hydraulics.gradient(Q, pipe, hyd, hcfg)
        Jt = J * (1.0 + res.singular_ratio)
        flows.append(FlowNode(
            Q_l_s=1000.0 * Q, adopted=k == 1, V_m_s=V, J_m_m=J, dH_m=Jt * x[-1],
            H0_required_m=max(v + m + Jt * d for v, m, d in zip(z, p_min, x, strict=True)),
        ))  # fmt: skip
        dH = water_hammer.surge(surge.L_m, V, surge.celerity_m_s, hcfg["g_m_s2"],
                                surge.closure_time_s)  # fmt: skip
        row = []
        for h in heads:
            H = [h.H0_m - Jt * d for d in x]
            P = [a - b for a, b in zip(H, z, strict=True)]
            i = min(range(len(P)), key=P.__getitem__)
            P_max, P_min = h.P_stat_max_bar + to_bar(dH, gamma), P[i] - dH
            verdicts = {
                f"{ids[0]}.check_Vmin": V >= hyd["velocity_min_m_s"],
                f"{ids[0]}.check_Vmax": V <= hyd["velocity_max_m_s"],
                f"{ids[0]}.check_PN": h.P_stat_max_bar <= limit_bar,
                f"{ids[0]}.check_P_air": P[i] >= hyd["pressure_min_air_m"],
                **{f"{ids[0]}.check_P_service.P{q.point}": p >= service
                   for q, p in zip(pts, P, strict=True) if q.point in delivery},
                f"{ids[1]}.check_surge": P_max <= surge_max,
                f"{ids[1]}.check_cavitation": P_min >= surge.cavitation_limit_m,
            }  # fmt: skip
            row.append(Node(
                H_m=H, P_dyn_m=P, classes=classes(P, p_min), P_dyn_min_m=P[i],
                P_dyn_min_point=pts[i].point, P_dyn_end_m=P[-1], P_max_bar=P_max, P_min_m=P_min,
                failed=[c for c, ok in verdicts.items() if not ok],
            ))  # fmt: skip
        nodes.append(row)
    return FlowHeadGrid(flows=flows, heads=heads, nodes=nodes)


# --------------------------------------------------------------------------- #
# Closure time
# --------------------------------------------------------------------------- #


def closure_nodes(
    adopted: float, critical: float, minimum: float | None, cfg: Mapping[str, Any]
) -> list[float]:
    """Times of the config up to a few critical times, the time of the study and the minimum."""
    end = max(cfg["critical_times"] * critical, 2.0 * (minimum or 0.0), adopted)
    times = {float(t) for t in cfg["times_s"] if t <= end} | {float(adopted)}
    return sorted(times | ({float(math.ceil(minimum - _EPS))} if minimum else set()))


def closures(
    study: ProfileStudy, index: int = 0, cfg: Mapping[str, Any] | None = None
) -> list[ClosureNode]:
    """`water_hammer.run` at each closure time, for the Q and H0 of the study."""
    cfg = cfg or load_config("network_outputs")["studio"]
    res, surge = study.results[index], study.water_hammer[index]
    first = float(math.ceil(surge.T_min_s - _EPS)) if surge.T_min_s else None
    out = []
    for T in closure_nodes(
        surge.closure_time_s, surge.T_critical_s, surge.T_min_s, cfg["closure"]
    ):
        w, _ = water_hammer.run(study.profile, study.resolved.pipe, res, closure_time_s=T)
        out.append(closure_node(res, w, adopted=T == surge.closure_time_s, minimum=T == first))
    return out


def closure_node(
    res: HydraulicsResult, w: WaterHammerResult, *, adopted: bool, minimum: bool
) -> ClosureNode:
    own = next(c for c in w.classes if c.adopted)
    P_max, P_min = [r.P_max_m for r in w.points], [r.P_min_m for r in w.points]
    z = [r.z_pipe_m for r in res.points]
    gamma = load_config("materials")["water"]["unit_weight_kn_m3"]
    # c = the water column may break, n = below the atmospheric pressure, o = positive
    letters = "".join("c" if p < w.cavitation_limit_m else "n" if p < 0 else "o" for p in P_min)
    return ClosureNode(
        T_s=w.closure_time_s, adopted=adopted, minimum=minimum, rapid=w.rapid, dH_m=w.dH_m,
        P_max_bar=w.P_max_bar, P_max_ratio=own.ratio_PN, P_max_point=w.P_max_point,
        P_min_m=w.P_min_m, P_min_point=w.P_min_point,
        H_max_m=[a + b for a, b in zip(z, P_max, strict=True)],
        H_min_m=[a + b for a, b in zip(z, P_min, strict=True)],
        P_max_m=P_max, P_min_at_m=P_min,
        pn_line_m=z[0] + P_max[0] - 100.0 * own.limit_bar / gamma, classes=letters, failed=w.failed,
    )  # fmt: skip
