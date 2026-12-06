"""Branched (tree) network: exact flows from the demands, Hazen-Williams losses (spec_M11 §2.4).

Pure functions. Units: SI (m, m3/s, m/m). The flow of a pipe is the sum of the demands downstream
of it (tree walked from the reservoir); the hydraulic grade line (HGL) goes down from the reservoir
head, the pressure is HGL - ground level. Each value is a CalcStep:
`M11.NET.<case>.Q|V|J|DH.P<pipe>`, `M11.NET.<case>.H|P.N<node>`, `M11.NET.DE|PN.P<pipe>`;
flow checks of the design case `M11.NET.<case>.JMAX|VMAX.P<pipe>` (J above J max = flag « HI »,
like the study's annex).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict

from hydra_etudes.trace import CalcStep, check, step

PREFIX = "M11.NET"
SECTION = "M11 §2.4"
REF_HW = "etude_aep.hazen_williams"


class Node(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    type: str  # reservoir | junction
    elevation_m: float
    demand_m3_s: float = 0.0


class Pipe(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    from_node: str
    to_node: str
    length_m: float
    diam_int_m: float
    hw_c: float


class HazenWilliams(BaseModel):
    """J = k Q^n / (C^n D^n_d), J in m/m."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    k: float
    n: float
    n_d: float


class PressureCriteria(BaseModel):
    """min_m at the nodes with a demand > 0, max_m at every junction (None = no check)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    min_m: float | None = None
    max_m: float | None = None
    reference: str = ""


class NodeResult(BaseModel):
    id: str
    H_m: float
    P_m: float
    steps: list[str]


class PipeResult(BaseModel):
    id: str
    upstream: str
    downstream: str
    Q_m3_s: float  # sign: + from `from_node` to `to_node`
    V_m_s: float
    J_m_m: float
    dH_m: float
    steps: list[str]
    flag: str = ""  # « HI » when J > J max (flow_checks), as printed in the study's annex


class TreeResult(BaseModel):
    case: str
    reservoir: str
    H0_m: float
    nodes: dict[str, NodeResult]
    pipes: dict[str, PipeResult]


def orient(
    nodes: Sequence[Node], pipes: Sequence[Pipe], reservoir: str
) -> list[tuple[Pipe, str, str]]:
    """Pipes as (pipe, upstream, downstream) in breadth-first order from the reservoir.

    Raises ValueError (French) if the network is not a tree connected to the reservoir.
    """
    ids = {n.id for n in nodes}
    if reservoir not in ids:
        raise ValueError(f"Nœud réservoir {reservoir} absent de la liste des nœuds")
    for p in pipes:
        for end in (p.from_node, p.to_node):
            if end not in ids:
                raise ValueError(f"Conduite {p.id} : nœud {end} absent de la liste des nœuds")
    if len(pipes) != len(nodes) - 1:
        raise ValueError(
            f"Réseau non ramifié : {len(pipes)} conduites pour {len(nodes)} nœuds "
            f"(un arbre en a {len(nodes) - 1})"
        )
    around: dict[str, list[Pipe]] = {n: [] for n in ids}
    for p in pipes:
        around[p.from_node].append(p)
        around[p.to_node].append(p)
    order: list[tuple[Pipe, str, str]] = []
    seen, queue = {reservoir}, [reservoir]
    while queue:
        up = queue.pop(0)
        for p in around[up]:
            down = p.to_node if p.from_node == up else p.from_node
            if down in seen:
                continue
            seen.add(down)
            order.append((p, up, down))
            queue.append(down)
    if len(seen) != len(ids):
        missing = ", ".join(sorted(ids - seen))
        raise ValueError(f"Nœuds non reliés au réservoir : {missing}")
    return order


def _sym(prefix: str, id_: str) -> str:
    return f"{prefix}_{id_}".replace("-", "_").replace(".", "_")


def _with_check(s: CalcStep, c: CalcStep) -> CalcStep:
    return s.model_copy(update={"check": c.check})


def solve_tree(
    nodes: Sequence[Node],
    pipes: Sequence[Pipe],
    reservoir: str,
    H0_m: float,
    hw: HazenWilliams,
    case: str,
    criteria: PressureCriteria | None = None,
    *,
    case_title: str = "",
    head_reference: str = "",
) -> tuple[TreeResult, list[CalcStep]]:
    """Flows, velocities, head losses, HGL and pressures of one demand case."""
    order = orient(nodes, pipes, reservoir)
    by_id = {n.id: n for n in nodes}
    pre = f"{PREFIX}.{case}"
    label = f" ({case_title})" if case_title else f" ({case})"
    steps: list[CalcStep] = []
    node_steps: dict[str, list[str]] = {n.id: [] for n in nodes}
    pipe_steps: dict[str, list[str]] = {p.id: [] for p in pipes}

    def add(owner: dict[str, list[str]], key: str, s: CalcStep) -> float:
        steps.append(s)
        owner[key].append(s.id)
        return float(s.value)

    # 1. flows: from the ends of the tree towards the reservoir
    children: dict[str, list[tuple[Pipe, str]]] = {n.id: [] for n in nodes}
    for p, up, down in order:
        children[up].append((p, down))
    flow_steps: dict[str, CalcStep] = {}
    for p, _up, down in reversed(order):
        q_sym = _sym("q_N", down)
        vars_: dict[str, float] = {q_sym: by_id[down].demand_m3_s}
        for child, _ in children[down]:
            vars_[_sym("Q_P", child.id)] = float(flow_steps[child.id].value)
        flow_steps[p.id] = step(
            f"{pre}.Q.P{p.id}",
            f"Débit du tronçon {p.id} = demandes à l'aval du nœud {down}{label}",
            "Q = " + " + ".join(vars_),
            vars_,
            lambda **kw: sum(kw.values()),
            "m3/s",
            "spec_M11 §2.4: arbre, débit = somme des demandes à l'aval",
            section=SECTION,
        )

    # 2. reservoir head, then pipes and nodes from the reservoir downward
    H: dict[str, float] = {}
    H[reservoir] = add(
        node_steps,
        reservoir,
        step(
            f"{pre}.H.N{reservoir}",
            f"Charge au réservoir (nœud {reservoir}){label}",
            "H = H0",
            {"H0": H0_m},
            lambda H0: H0,
            "m",
            head_reference or "etude_aep.projects",
            section=SECTION,
        ),
    )
    results: dict[str, PipeResult] = {}
    for p, up, down in order:
        Q = add(pipe_steps, p.id, flow_steps[p.id])
        V = add(
            pipe_steps,
            p.id,
            step(
                f"{pre}.V.P{p.id}",
                f"Vitesse dans le tronçon {p.id}{label}",
                "V = 4 * Q / (pi * D^2)",
                {"Q": Q, "D": p.diam_int_m},
                lambda Q, D: 4.0 * Q / (math.pi * D**2),
                "m/s",
                "spec_M11 §2.4",
                section=SECTION,
            ),
        )
        J = add(
            pipe_steps,
            p.id,
            step(
                f"{pre}.J.P{p.id}",
                f"Perte de charge unitaire (Hazen-Williams) du tronçon {p.id}{label}",
                "J = k * Q^n / (C^n * D^n_d)",
                {"k": hw.k, "Q": Q, "n": hw.n, "C": p.hw_c, "D": p.diam_int_m, "n_d": hw.n_d},
                lambda k, Q, n, C, D, n_d: k * Q**n / (C**n * D**n_d),
                "m/m",
                REF_HW,
                section=SECTION,
            ),
        )
        dH = add(
            pipe_steps,
            p.id,
            step(
                f"{pre}.DH.P{p.id}",
                f"Perte de charge du tronçon {p.id}{label}",
                "dH = J * L",
                {"J": J, "L": p.length_m},
                lambda J, L: J * L,
                "m",
                "spec_M11 §2.4",
                section=SECTION,
            ),
        )
        H[down] = add(
            node_steps,
            down,
            step(
                f"{pre}.H.N{down}",
                f"Charge (HGL) au nœud {down}{label}",
                "H = H_up - dH",
                {"H_up": H[up], "dH": dH},
                lambda H_up, dH: H_up - dH,
                "m",
                "spec_M11 §2.4",
                section=SECTION,
            ),
        )
        sign = 1.0 if p.from_node == up else -1.0
        results[p.id] = PipeResult(
            id=p.id, upstream=up, downstream=down, Q_m3_s=sign * Q, V_m_s=V, J_m_m=J,
            dH_m=dH, steps=pipe_steps[p.id],
        )  # fmt: skip

    # 3. pressures, checked where the criteria apply
    node_results: dict[str, NodeResult] = {}
    for n in nodes:
        s = step(
            f"{pre}.P.N{n.id}",
            f"Pression au nœud {n.id}{label}",
            "P = H - z",
            {"H": H[n.id], "z": n.elevation_m},
            lambda H, z: H - z,
            "m",
            "spec_M11 §2.4",
            section=SECTION,
        )
        P = float(s.value)
        c = criteria or PressureCriteria()
        ref = c.reference or "etude_aep.pressure_checks"
        if n.id != reservoir and c.min_m is not None and n.demand_m3_s > 0:
            s = _with_check(
                s,
                check(
                    s.id,
                    s.title,
                    "P >= P_min",
                    P,
                    c.min_m,
                    "m",
                    ref,
                    sense=">=",
                    lhs_symbol="P",
                    rhs_symbol="P_min",
                ),
            )
        elif n.id != reservoir and c.max_m is not None:
            s = _with_check(
                s,
                check(
                    s.id,
                    s.title,
                    "P <= P_max",
                    P,
                    c.max_m,
                    "m",
                    ref,
                    sense="<=",
                    lhs_symbol="P",
                    rhs_symbol="P_max",
                ),
            )
        add(node_steps, n.id, s)
        node_results[n.id] = NodeResult(id=n.id, H_m=H[n.id], P_m=P, steps=node_steps[n.id])
    return (
        TreeResult(case=case, reservoir=reservoir, H0_m=H0_m, nodes=node_results, pipes=results),
        steps,
    )


class PipeClass(BaseModel):
    id: str
    de_mm: int | None
    pn: int
    steps: list[str]


class PnRule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    threshold_m: float
    pn_above: int
    pn_default: int
    reference: str = "etude_aep.pn_rule"


def pipe_classes(
    pipes: Sequence[Pipe],
    static: TreeResult,
    de_from_internal_mm: Mapping[int, int],
    rule: PnRule,
    *,
    de_reference: str = "",
) -> tuple[dict[str, PipeClass], list[CalcStep]]:
    """DE from the internal diameter (project mapping), PN from the static pressure downstream."""
    steps: list[CalcStep] = []
    out: dict[str, PipeClass] = {}
    for p in pipes:
        ids: list[str] = []
        d_mm = round(p.diam_int_m * 1000.0)
        de = de_from_internal_mm.get(d_mm)
        if de is not None:
            s = step(
                f"{PREFIX}.DE.P{p.id}",
                f"Diamètre extérieur (DE) du tronçon {p.id}",
                "DE = DE(D_int)",
                {"D_int": d_mm},
                lambda D_int: int(de_from_internal_mm[D_int]),
                "mm",
                de_reference or "etude_aep.projects.<projet>.de_from_internal_mm",
                section=SECTION,
                note="Correspondance diamètre intérieur -> DE de l'étude (catalogue du projet).",
            )
            steps.append(s)
            ids.append(s.id)
        down = static.pipes[p.id].downstream
        s = step(
            f"{PREFIX}.PN.P{p.id}",
            f"Pression nominale (PN) du tronçon {p.id} (pression statique au nœud aval {down})",
            "PN = PN_sup si P_stat > P_lim, sinon PN_inf",
            {
                "P_stat": static.nodes[down].P_m,
                "P_lim": rule.threshold_m,
                "PN_sup": rule.pn_above,
                "PN_inf": rule.pn_default,
            },
            lambda P_stat, P_lim, PN_sup, PN_inf: PN_sup if P_stat > P_lim else PN_inf,
            "bar",
            rule.reference,
            section=SECTION,
        )
        steps.append(s)
        ids.append(s.id)
        out[p.id] = PipeClass(id=p.id, de_mm=de, pn=int(s.value), steps=ids)
    return out, steps


class FlowCriteria(BaseModel):
    """J <= j_max_m_km (failed: pipe flagged `flag`), V <= v_max_m_s; V < v_min_m_s: remark."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    j_max_m_km: float
    v_max_m_s: float
    v_min_m_s: float
    flag: str
    reference: str = "etude_aep.flow_checks"


def flow_checks(
    res: TreeResult, crit: FlowCriteria
) -> tuple[dict[str, str], dict[str, list[str]], list[CalcStep]]:
    """Head-loss and velocity checks of every pipe of one solved case.

    Returns (flag per pipe: crit.flag or "", step ids per pipe, steps).
    """
    pre = f"{PREFIX}.{res.case}"
    steps: list[CalcStep] = []
    flags: dict[str, str] = {}
    ids: dict[str, list[str]] = {}
    for pid, r in res.pipes.items():
        s = step(
            f"{pre}.JMAX.P{pid}",
            f"Perte de charge unitaire du tronçon {pid} comparée à J max",
            "J_km = 1000 * J",
            {"J": r.J_m_m},
            lambda J: 1000.0 * J,
            "m/km",
            crit.reference,
            section=SECTION,
        )
        c = check(
            s.id, s.title, "J_km <= J_max", float(s.value), crit.j_max_m_km, "m/km",
            crit.reference, sense="<=", lhs_symbol="J_km", rhs_symbol="J_max",
        )  # fmt: skip
        flags[pid] = "" if c.check.ok else crit.flag
        note = "" if c.check.ok else (
            f"Tronçon signalé « {crit.flag} » (J > J max), comme dans l'annexe de l'étude."
        )  # fmt: skip
        s = s.model_copy(update={"check": c.check, "note": note})
        v = check(
            f"{pre}.VMAX.P{pid}",
            f"Vitesse maximale du tronçon {pid}",
            "V <= V_max",
            abs(r.V_m_s),
            crit.v_max_m_s,
            "m/s",
            crit.reference,
            sense="<=",
            lhs_symbol="V",
            rhs_symbol="V_max",
            section=SECTION,
            note=(
                f"V < V_min = {crit.v_min_m_s:g} m/s : écoulement lent (remarque, pas une "
                "vérification : débit imposé par la demande d'une borne fontaine)."
                if abs(r.V_m_s) < crit.v_min_m_s
                else ""
            ),
        )
        steps += [s, v]
        ids[pid] = [s.id, v.id]
    return flags, ids, steps
