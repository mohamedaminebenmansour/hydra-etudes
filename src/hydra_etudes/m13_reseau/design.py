"""Automatic design of a network drawn on the map (spec_M13 §7, step R7). PROTOTYPE, not for
construction.

1. Diameters: `economic_diameter` (pure) = smallest catalogue diameter with J <= J_max and
   V_min <= V <= V_max at the flow of the pipe (head loss: m10_reseau.hydraulics
   gradient_hazen_williams, velocity: m10_reseau.hydraulics.velocity); no diameter = explicit
   failure with the best candidate, never a silent choice. `design_diameters` iterates EPANET
   (m13_reseau.calc.run_case, peak case) until the diameters are stable (design.iteration_limit),
   then upsizes the pipes upstream of the nodes below the minimum service pressure (largest head
   saved first, estimate at constant flow checked by the next EPANET run).
2. Cost-optimal option: the machinery of the M12 optimiser (m12_reservoir.optimise: Latin
   hypercube, neighbours, Variant / VariantResult, rank, Pareto front, cache by variant key) on
   the DE of the pipes that govern the pressures; prices of config/network_costs.yaml through the
   M10 / M11 quantity formulas (pipe mass, trench); compliant options only, ranked by cost.
3. PN of each pipe from its static envelope along its profile (m10_reseau.hydraulics: static
   line of the static case, every profile point), rule in config `design_auto.pn_rule`; where the
   static pressure exceeds the highest PN, the BC / pressure reducer options of M10 with their
   location (PK, x, y) and level; service pressure above design.p_max: pressure reducer proposal.
4. Profiles per pipe (survey / DEM: m13_reseau.elevation, else the model elevations) -> M10: slope
   blocks and cover (slope_blocks), ventouses / vidanges (equipment), water hammer of the rising
   mains (water_hammer, PN raised when the surge needs it).
5. Quantities and DEMO cost: lengths per DE / PN + 5 %, trench (m11_etude_aep.quantities.line),
   ventouses, vidanges and chambers (m11_etude_aep.quantities.appurtenances).

Every automatic choice is a CalcStep `M13.DESIGN.*` with its reason in French, e.g.
« DE 110 retenu : DE 90 donnait J = 12,4 m/km > 10 m/km ». Rules: config/network_design.yaml
`design` (copied in the project) and `design_auto` (catalogue, options), DEMO values.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from functools import cache
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import equipment as m10_equipment
from hydra_etudes.m10_reseau import hydraulics as m10_hyd
from hydra_etudes.m10_reseau import pipes as m10_pipes
from hydra_etudes.m10_reseau import slope_blocks as m10_slopes
from hydra_etudes.m10_reseau import water_hammer as m10_wh
from hydra_etudes.m10_reseau.profile import Profile, ProfilePoint
from hydra_etudes.m10_reseau.quantities import mass_per_metre
from hydra_etudes.m11_etude_aep import quantities as m11_qty
from hydra_etudes.m12_reservoir import optimise as m12_opt
from hydra_etudes.m13_reseau import calc, elevation, io_inp, topology
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.trace import CalcStep, check, make_step, step

SECTION = "M13 §7"
REF = "spec_M13 §7 ; config/network_design.yaml design, design_auto"
PREFIX = "M13.DESIGN"
BY = "design"
SUPPLY_KINDS = ("reservoir", "source", "tank")
_EPS = 1e-9


def _cfg(cfg: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return cfg or load_config("network_design")


def _rules(project: m.Project, c: Mapping[str, Any]) -> dict[str, float]:
    """Rules of the project (copy of `design` at its creation), completed by the config."""
    return {**{k: float(v) for k, v in c["design"].items()},
            **{k: float(v) for k, v in project.rules.items()}}  # fmt: skip


def _fr(x: float, nd: int = 2) -> str:
    """French number: 12.4 -> '12,40' (nd decimals)."""
    return f"{x:.{nd}f}".replace(".", ",")


def _frg(x: float) -> str:
    """French number, shortest form: 1.5 -> '1,5'."""
    return f"{x:g}".replace(".", ",")


def _hw(n: float) -> dict[str, float]:
    """Constants of the Hazen-Williams formula (etude_aep.yaml, as m13_reseau.calc) with the
    exponent n."""
    return calc._hw(load_config("etude_aep"), n)


# --------------------------------------------------------------------------- #
# 1. Economic diameter of one pipe (pure)
# --------------------------------------------------------------------------- #


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str  # "DE 110" or "Di 90 mm"
    di_mm: float
    J_m_per_m: float
    V_m_s: float
    j_ok: bool
    v_min_ok: bool
    v_max_ok: bool

    @property
    def ok(self) -> bool:
        return self.j_ok and self.v_min_ok and self.v_max_ok


class EconomicDiameter(BaseModel):
    """Result of `economic_diameter`: `index` None = no diameter satisfies (explicit failure),
    `best_index` = the candidate closest to the criteria (largest relative excess smallest)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    Q_m3_s: float
    hw_c: float
    hw_exponent: float
    j_max_m_per_m: float
    v_min_m_s: float
    v_max_m_s: float
    candidates: list[Candidate]  # by increasing internal diameter
    index: int | None
    best_index: int
    reason: str  # French

    @property
    def found(self) -> bool:
        return self.index is not None

    @property
    def di_mm(self) -> float | None:
        return None if self.index is None else self.candidates[self.index].di_mm

    @property
    def adopted(self) -> Candidate:
        """Chosen candidate, else the best one (to be shown as such, never silently)."""
        return self.candidates[self.index if self.index is not None else self.best_index]


def _excess(c: Candidate, j_max: float, v_min: float, v_max: float) -> float:
    """Largest relative excess over the three criteria (0 = all respected)."""
    low = (v_min / c.V_m_s - 1.0) if c.V_m_s > 0 else (math.inf if v_min > 0 else 0.0)
    return max(0.0, c.J_m_per_m / j_max - 1.0, c.V_m_s / v_max - 1.0, low)


def _why_not(c: Candidate, j_max: float, v_min: float, v_max: float) -> str:
    out = []
    if not c.j_ok:
        out.append(f"J = {_fr(c.J_m_per_m * 1000)} m/km > {_frg(j_max * 1000)} m/km")
    if not c.v_max_ok:
        out.append(f"V = {_fr(c.V_m_s)} m/s > {_frg(v_max)} m/s")
    if not c.v_min_ok:
        out.append(f"V = {_fr(c.V_m_s)} m/s < {_frg(v_min)} m/s")
    return " et ".join(out)


def economic_diameter(
    Q: float,
    catalogue_internal_mm: Sequence[float],
    hw_c: float,
    hw_exponent: float,
    v_min: float,
    v_max: float,
    j_max: float,
    *,
    labels: Sequence[str] | None = None,
    hw: Mapping[str, float] | None = None,
) -> EconomicDiameter:
    """Smallest internal diameter of the catalogue with J <= j_max and v_min <= V <= v_max.

    Q [m3/s] (sign ignored), catalogue_internal_mm [mm, trade unit of the catalogue], hw_c [-],
    hw_exponent: exponent of Q in Hazen-Williams, v_min / v_max [m/s], j_max [m/m]. J = M10
    Hazen-Williams formula (constants `hw` {k, n_d}, default config/etude_aep.yaml), V = 4 Q /
    (pi Di²). labels: names of the candidates in the reason ("DE 110"), default "Di 90 mm"."""
    if not catalogue_internal_mm:
        raise ValueError("Catalogue de diamètres vide")
    if labels is not None and len(labels) != len(catalogue_internal_mm):
        raise ValueError("Un libellé par diamètre du catalogue")
    const = dict(hw) if hw is not None else _hw(hw_exponent)
    const["n_q"] = float(hw_exponent)
    q = abs(float(Q))
    order = sorted(range(len(catalogue_internal_mm)), key=lambda i: catalogue_internal_mm[i])
    cands: list[Candidate] = []
    for i in order:
        d = float(catalogue_internal_mm[i])
        D = d / 1000.0
        J = m10_hyd.gradient_hazen_williams(q, hw_c, D, const) if q > 0 else 0.0
        V = m10_hyd.velocity(q, D)
        cands.append(Candidate(
            label=labels[i] if labels is not None else f"Di {d:g} mm", di_mm=d, J_m_per_m=J,
            V_m_s=V, j_ok=J <= j_max + _EPS, v_min_ok=V >= v_min - _EPS,
            v_max_ok=V <= v_max + _EPS,
        ))  # fmt: skip
    index = next((k for k, c in enumerate(cands) if c.ok), None)
    best = index if index is not None else min(
        range(len(cands)), key=lambda k: (_excess(cands[k], j_max, v_min, v_max), k))
    if index is not None:
        c = cands[index]
        if index == 0:
            reason = (f"{c.label} retenu : plus petit diamètre du catalogue (J = "
                      f"{_fr(c.J_m_per_m * 1000)} m/km, V = {_fr(c.V_m_s)} m/s)")  # fmt: skip
        else:
            prev = cands[index - 1]
            reason = (f"{c.label} retenu (J = {_fr(c.J_m_per_m * 1000)} m/km, V = "
                      f"{_fr(c.V_m_s)} m/s) : {prev.label} donnait "
                      f"{_why_not(prev, j_max, v_min, v_max)}")  # fmt: skip
    else:
        b = cands[best]
        reason = (f"Aucun diamètre du catalogue ne respecte J ≤ {_frg(j_max * 1000)} m/km et "
                  f"{_frg(v_min)} ≤ V ≤ {_frg(v_max)} m/s : meilleur candidat {b.label} "
                  f"({_why_not(b, j_max, v_min, v_max)}), à décider par l'ingénieur")  # fmt: skip
    return EconomicDiameter(
        Q_m3_s=q, hw_c=float(hw_c), hw_exponent=float(hw_exponent), j_max_m_per_m=float(j_max),
        v_min_m_s=float(v_min), v_max_m_s=float(v_max), candidates=cands, index=index,
        best_index=best, reason=reason,
    )  # fmt: skip


def economic_step(id: str, title: str, eco: EconomicDiameter, value: float, unit: str,
                  note: str = "") -> CalcStep:  # fmt: skip
    """CalcStep of an economic choice: value = adopted diameter, reason in the note."""
    return make_step(
        id, title, "D = min{D_i : J(Q, D_i) <= J_max ; V_min <= V(Q, D_i) <= V_max}",
        {"Q": eco.Q_m3_s, "C": eco.hw_c, "n": eco.hw_exponent, "J_max": eco.j_max_m_per_m,
         "V_min": eco.v_min_m_s, "V_max": eco.v_max_m_s},
        value, unit, "network_design.design j_max_m_per_m, v_min_m_s, v_max_m_s ; "
        "m10_reseau.hydraulics.gradient_hazen_williams", section=SECTION,
        note="; ".join(t for t in (eco.reason, note) if t),
    )  # fmt: skip


# --------------------------------------------------------------------------- #
# Catalogue of a pipe (config/pipes.yaml through m10_reseau.pipes.select)
# --------------------------------------------------------------------------- #


@cache
def _section(material: str, pn_bar: float, de_mm: float) -> m10_pipes.Pipe | None:
    try:
        return m10_pipes.select(de_mm, PN_bar=pn_bar, material=material)[0]
    except ValueError:
        return None


def _material(pipe: m.Pipe) -> str:
    mat = str(pipe.material.value)
    pcfg = load_config("pipes")
    return mat if mat in pcfg["materials"] else str(pcfg["default_material"])


def catalogue(material: str, pn_bar: float, de_list: Sequence[float]) -> list[m10_pipes.Pipe]:
    """Pipes of config/pipes.yaml of this material and PN for the DE of `de_list` (by DE)."""
    out = [_section(material, float(pn_bar), float(de)) for de in de_list]
    return sorted((p for p in out if p is not None), key=lambda p: p.DE_mm)


def pn_classes(material: str, de_mm: float) -> list[float]:
    """PN of the catalogue for this DE (increasing)."""
    pcfg = load_config("pipes")
    pns = []
    for name in pcfg["series"]:
        p = _section(material, _series_pn(name), float(de_mm))
        if p is not None:
            pns.append(p.PN_bar)
    return sorted(set(pns))


@cache
def _series_pn(series: str) -> float:
    pcfg = load_config("pipes")
    mat = pcfg["materials"][pcfg["default_material"]]
    sigma = m10_pipes.design_stress(mat["mrs_mpa"], mat["design_coefficient"])
    return m10_pipes.nominal_pressure(sigma, pcfg["series"][series]["sdr"])


def _de(p: m.Pipe) -> float:
    return float(p.de_mm.value)  # type: ignore[arg-type]


def _pn(p: m.Pipe) -> float:
    return float(p.pn_bar.value)  # type: ignore[arg-type]


def _di(p: m.Pipe) -> float:
    return float(p.di_m.value)  # type: ignore[arg-type]


def _set(project: m.Project, sections: Mapping[str, tuple[float, float]], by: str = BY
         ) -> tuple[m.Project, list[CalcStep]]:  # fmt: skip
    """New DE / PN of the pipes {id: (DE, PN)} (source calc); Di from the catalogue."""
    steps: list[CalcStep] = []
    for pid, (de, pn) in sections.items():
        p = project.pipes[pid]
        if _de(p) == de and _pn(p) == pn:
            continue
        project, _, s = m.set_pipe_section(project, pid, de_mm=de, pn_bar=pn,
                                           material=_material(p), source="calc", by=by)  # fmt: skip
        steps += s
    return project, steps


# --------------------------------------------------------------------------- #
# Network results helpers
# --------------------------------------------------------------------------- #


def _end_name(project: m.Project, pipe: m.Pipe, end: str) -> str:
    """EPANET node name of a pipe end (a pipe leaving a drawn device starts downstream of it)."""
    name = project.nodes[end].name
    if end == pipe.from_node and end in io_inp.drawn_devices(project):
        return f"{name}{_cfg(None)['exchange']['inp']['downstream_suffix']}"
    return name


def _flow(res: calc.CaseResult, pipe: m.Pipe) -> float:
    link = res.links.get(pipe.name)
    return 0.0 if link is None else float(link.flow_m3_s)


def _ends_in_flow(project: m.Project, res: calc.CaseResult, pid: str) -> tuple[str, str]:
    """(upstream node id, downstream node id) in the direction of the flow of `res`."""
    p = project.pipes[pid]
    return (p.from_node, p.to_node) if _flow(res, p) >= 0 else (p.to_node, p.from_node)


def demand_nodes(project: m.Project, res: calc.CaseResult) -> list[str]:
    """Junction-like nodes with a demand > 0 in the case (minimum service pressure)."""
    out = []
    for nid, n in project.nodes.items():
        r = res.nodes.get(n.name)
        if n.kind in io_inp.JUNCTION_KINDS and r is not None and r.demand_m3_s > 0:
            out.append(nid)
    return sorted(out, key=lambda i: topology.natural_key(project.nodes[i].name))


def upstream_path(project: m.Project, res: calc.CaseResult, node_id: str) -> list[str]:
    """Pipes from `node_id` back to a supply (or a device), against the flow of `res`; at a node
    fed by several pipes, the one carrying the largest flow."""
    incoming: dict[str, list[tuple[str, str]]] = {}
    for pid in project.pipes:
        up, down = _ends_in_flow(project, res, pid)
        incoming.setdefault(down, []).append((pid, up))
    path: list[str] = []
    seen, cur = {node_id}, node_id
    while True:
        cands = [(pid, up) for pid, up in incoming.get(cur, []) if up not in seen]
        if not cands:
            return path
        pid, up = max(cands, key=lambda t: (abs(_flow(res, project.pipes[t[0]])), t[0]))
        path.append(pid)
        seen.add(up)
        cur = up
        if project.nodes[up].kind in (*SUPPLY_KINDS, *m.DEVICE_KINDS, "bc"):
            return path


# --------------------------------------------------------------------------- #
# Diameters: economic loop with EPANET, then pressure-driven upsizing
# --------------------------------------------------------------------------- #


class IterationRow(BaseModel):
    """One pipe at one pass of the economic loop (shown before / after in the Studio)."""

    iteration: int
    pipe_id: str
    pipe: str
    de_before_mm: float
    de_after_mm: float
    Q_m3_s: float
    J_m_per_m: float  # at the adopted DE
    V_m_s: float
    found: bool  # a DE respects every criterion
    reason: str


class UpsizeRow(BaseModel):
    """One upsizing for the minimum service pressure."""

    pass_no: int
    pipe_id: str
    pipe: str
    de_before_mm: float
    de_after_mm: float
    node: str  # critical node (name)
    pressure_m: float
    p_min_m: float
    dH_before_m: float
    dH_after_m: float  # estimate at constant flow, checked by the next EPANET run
    reason: str


class DiameterDesign(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    project: m.Project
    iterations: list[IterationRow]
    n_iterations: int
    converged: bool
    upsizing: list[UpsizeRow]
    pressures_ok: bool
    critical_nodes: list[str]  # node ids below p_min before upsizing
    economic: dict[str, EconomicDiameter]  # pipe id -> last economic choice
    economic_de: dict[str, float]  # pipe id -> economic DE (before upsizing)
    peak: calc.CaseResult  # EPANET peak case of the designed network
    valid: bool
    messages: list[str]


def _run(project: m.Project, case: str, opts: calc.CalcOptions, c: Mapping[str, Any],
         coefficients: Mapping[str, tuple[float, str]] | None
         ) -> tuple[calc.CaseResult, list[CalcStep]]:  # fmt: skip
    return calc.run_case(project, case, opts, c, coefficients=coefficients)


def _economic_pass(project: m.Project, res: calc.CaseResult, it: int, rules: Mapping[str, float],
                   n: float, des: Sequence[float]
                   ) -> tuple[dict[str, tuple[float, float]], list[IterationRow],
                              dict[str, EconomicDiameter], list[CalcStep]]:  # fmt: skip
    hw = _hw(n)
    changes: dict[str, tuple[float, float]] = {}
    rows: list[IterationRow] = []
    ecos: dict[str, EconomicDiameter] = {}
    steps: list[CalcStep] = []
    for pid in sorted(project.pipes, key=lambda i: topology.natural_key(project.pipes[i].name)):
        p = project.pipes[pid]
        cat = catalogue(_material(p), _pn(p), des)
        if not cat:
            raise ValueError(f"Conduite {p.name} : aucun DE du catalogue en PN {_pn(p):g} "
                             "(network_design.yaml design_auto.de_catalogue_mm)")  # fmt: skip
        q = abs(_flow(res, p))
        eco = economic_diameter(
            q, [c.Di_mm for c in cat], float(p.hw_c.value), n,  # type: ignore[arg-type]
            rules["v_min_m_s"], rules["v_max_m_s"], rules["j_max_m_per_m"],
            labels=[f"DE {c.DE_mm:g}" for c in cat], hw=hw,
        )  # fmt: skip
        chosen = cat[[c.Di_mm for c in cat].index(eco.adopted.di_mm)]
        ecos[pid] = eco
        before = _de(p)
        rows.append(IterationRow(
            iteration=it, pipe_id=pid, pipe=p.name, de_before_mm=before,
            de_after_mm=chosen.DE_mm, Q_m3_s=q, J_m_per_m=eco.adopted.J_m_per_m,
            V_m_s=eco.adopted.V_m_s, found=eco.found, reason=eco.reason,
        ))  # fmt: skip
        steps.append(economic_step(
            f"{PREFIX}.ECO.it{it}.{p.name}",
            f"Diamètre économique de {p.name} (itération {it}, DE {before:g} -> "
            f"{chosen.DE_mm:g})", eco, chosen.DE_mm, "mm",
            note=f"PN {_pn(p):g} ; débit de l'itération précédente (EPANET, cas de pointe)",
        ))  # fmt: skip
        if chosen.DE_mm != before:
            changes[pid] = (chosen.DE_mm, _pn(p))
    return changes, rows, ecos, steps


def _upsize_loop(project: m.Project, res: calc.CaseResult, opts: calc.CalcOptions,
                 c: Mapping[str, Any], rules: Mapping[str, float], des: Sequence[float],
                 coefficients: Mapping[str, tuple[float, str]] | None, start_pass: int = 1,
                 tag: str = "UP",
                 ) -> tuple[m.Project, calc.CaseResult, list[UpsizeRow], list[str], bool,
                            list[str], list[CalcStep]]:  # fmt: skip
    """Upsize pipes upstream of the nodes below p_min until every demand node passes."""
    gamma = io_inp._gamma_w()
    p_min = rules["p_min_kpa"] / gamma
    n_d = float(load_config("etude_aep")["hazen_williams"]["n_d"])
    limit = int(c["design_auto"]["upsizing_limit"])
    rows: list[UpsizeRow] = []
    critical: list[str] = []
    messages: list[str] = []
    steps: list[CalcStep] = []
    for k in range(start_pass, start_pass + limit):
        low = [(nid, res.nodes[project.nodes[nid].name].pressure_m)
               for nid in demand_nodes(project, res)]  # fmt: skip
        low = [(nid, P) for nid, P in low if P < p_min - _EPS]
        if not low:
            return project, res, rows, critical, True, messages, steps
        critical += [nid for nid, _ in low if nid not in critical]
        worst, P = min(low, key=lambda t: (t[1], t[0]))
        wname = project.nodes[worst].name
        deficit = p_min - P
        path = upstream_path(project, res, worst)
        # current head loss of each pipe of the path and its next DE
        state: dict[str, tuple[float, float, float]] = {}  # pid -> (DE, Di, dH)
        for pid in path:
            p = project.pipes[pid]
            link = res.links.get(p.name)
            state[pid] = (_de(p), _di(p), abs(link.headloss_m) if link else 0.0)
        new: dict[str, tuple[float, float]] = {}
        gained = 0.0
        while gained < deficit - _EPS:
            best: tuple[float, str, m10_pipes.Pipe] | None = None
            for pid in path:
                p = project.pipes[pid]
                de, di, dh = state[pid]
                bigger = [s for s in catalogue(_material(p), _pn(p), des) if s.DE_mm > de]
                if not bigger or dh <= 0:
                    continue
                gain = dh * (1.0 - (di / bigger[0].Di_m) ** n_d)
                if best is None or gain > best[0] + _EPS:
                    best = (gain, pid, bigger[0])
            if best is None:
                break
            gain, pid, nxt = best
            p = project.pipes[pid]
            de, di, dh = state[pid]
            s = make_step(
                f"{PREFIX}.{tag}{k}.{p.name}.DE{nxt.DE_mm:g}",
                f"DE {nxt.DE_mm:g} retenu pour {p.name} : pression au nœud {wname} = {_fr(P)} m "
                f"< {_fr(p_min)} m",
                "dH_2 = dH * (Di / Di_2)^n_d", {"dH": dh, "Di": di, "Di_2": nxt.Di_m, "n_d": n_d},
                dh * (di / nxt.Di_m) ** n_d, "m",
                "network_design.design.p_min_kpa ; m10_reseau.hydraulics.gradient_hazen_williams",
                section=SECTION,
                note=f"DE {de:g} -> {nxt.DE_mm:g} : conduite de plus grand gain de charge à "
                f"l'amont de {wname} (gain estimé {_fr(gain)} m à débit constant, manque "
                f"{_fr(deficit)} m) ; vérifié par le calcul EPANET suivant",
            )  # fmt: skip
            steps.append(s)
            rows.append(UpsizeRow(
                pass_no=k, pipe_id=pid, pipe=p.name, de_before_mm=de, de_after_mm=nxt.DE_mm,
                node=wname, pressure_m=P, p_min_m=p_min, dH_before_m=dh,
                dH_after_m=float(s.value), reason=s.title,  # type: ignore[arg-type]
            ))  # fmt: skip
            state[pid] = (nxt.DE_mm, nxt.Di_m, float(s.value))  # type: ignore[arg-type]
            new[pid] = (nxt.DE_mm, _pn(p))
            gained += gain
        if not new:
            messages.append(f"Nœud {wname} : pression {_fr(P)} m < {_fr(p_min)} m et aucune "
                            "conduite à l'amont ne peut être agrandie (plus grand DE du "
                            "catalogue) : revoir la cote du réservoir ou le tracé")  # fmt: skip
            return project, res, rows, critical, False, messages, steps
        project, s2 = _set(project, new)
        res, _ = _run(project, "peak", opts, c, coefficients)
        if not res.valid:
            messages.append(f"Calcul EPANET invalide après agrandissement : {res.invalid_reason}")
            return project, res, rows, critical, False, messages, steps
    low_left = [nid for nid in demand_nodes(project, res)
                if res.nodes[project.nodes[nid].name].pressure_m < p_min - _EPS]  # fmt: skip
    if low_left:
        messages.append(f"Agrandissements arrêtés après {limit} passes (design_auto."
                        f"upsizing_limit) : {len(low_left)} nœud(s) sous {_fr(p_min)} m")
    return project, res, rows, critical, not low_left, messages, steps


def design_diameters(
    project: m.Project,
    opts: calc.CalcOptions | None = None,
    cfg: Mapping[str, Any] | None = None,
    *,
    coefficients: Mapping[str, tuple[float, str]] | None = None,
) -> tuple[DiameterDesign, list[CalcStep]]:
    """Economic DE of every pipe, iterated with EPANET (peak case) until stable, then upsizing of
    the pipes upstream of the demand nodes below design.p_min_kpa."""
    c = _cfg(cfg)
    opts = opts or calc.options(c)
    rules = _rules(project, c)
    des = [float(d) for d in c["design_auto"]["de_catalogue_mm"]]
    limit = int(rules["iteration_limit"])
    steps: list[CalcStep] = []
    rows: list[IterationRow] = []
    ecos: dict[str, EconomicDiameter] = {}
    messages: list[str] = []
    res, _ = _run(project, "peak", opts, c, coefficients)
    converged = False
    it = 0
    for it in range(1, limit + 1):
        if not res.valid:
            break
        changes, r, ecos, s = _economic_pass(project, res, it, rules, opts.hw_exponent, des)
        rows += r
        steps += s
        if not changes:
            converged = True
            break
        project, s = _set(project, changes)
        res, _ = _run(project, "peak", opts, c, coefficients)
    if not res.valid:
        messages.append(f"Calcul EPANET invalide : {res.invalid_reason} ; dimensionnement "
                        "arrêté")  # fmt: skip
    elif not converged:
        messages.append(f"Diamètres non stabilisés après {limit} itérations (design."
                        "iteration_limit) : la dernière itération est gardée, à revoir")
    steps.append(check(
        f"{PREFIX}.ECO.CONV", "Stabilité des diamètres économiques (itérations EPANET)",
        "n_iter <= n_max", float(it if converged else limit + 1), float(limit), "-", REF,
        lhs_symbol="n_iter", rhs_symbol="n_max", section=SECTION,
        note=f"{it} itération(s) ; stable = aucun DE ne change avec les débits du dernier calcul"
        if converged else "; ".join(messages),
    ))  # fmt: skip
    eco_de = {pid: _de(p) for pid, p in project.pipes.items()}
    up_rows: list[UpsizeRow] = []
    critical: list[str] = []
    ok = False
    if res.valid:
        project, res, up_rows, critical, ok, msg, s = _upsize_loop(
            project, res, opts, c, rules, des, coefficients)  # fmt: skip
        messages += msg
        steps += s
    return DiameterDesign(
        project=project, iterations=rows, n_iterations=it, converged=converged,
        upsizing=up_rows, pressures_ok=ok, critical_nodes=critical, economic=ecos,
        economic_de=eco_de, peak=res, valid=res.valid, messages=messages,
    ), steps  # fmt: skip


# --------------------------------------------------------------------------- #
# Cost of a design (M10 / M11 quantity formulas, config/network_costs.yaml)
# --------------------------------------------------------------------------- #


def cost_per_m(de_mm: float, pn_bar: float, material: str, cover_m: float,
               costs: Mapping[str, Any] | None = None) -> float:  # fmt: skip
    """DEMO cost of one metre of pipe laid: the items of m11_etude_aep.quantities.line (pipe
    mass with the extra length, laying, excavation, backfill, spoil) for L = 1 m."""
    costs = costs or load_config("network_costs")
    q, pr = costs["quantities"], costs["unit_prices"]
    pipe = _section(material, float(pn_bar), float(de_mm))
    if pipe is None:
        raise ValueError(f"DE {de_mm:g} PN {pn_bar:g} absent du catalogue")
    DE, e = pipe.DE_mm / 1000.0, pipe.e_mm / 1000.0
    mass = mass_per_metre(DE, e, q["pe_density_kg_m3"]) * (1.0 + q["length_extra_pct"] / 100.0)
    _, V_d, _, V_r, V_e = m11_qty.trench(DE, 1.0, q["trench_width_m"], cover_m)
    return (mass * pr["pipe_supply_per_kg"] + pr["pipe_laying_per_m"]
            + V_d * pr["excavation_per_m3"] + V_r * pr["backfill_per_m3"]
            + V_e * pr["spoil_per_m3"])  # fmt: skip


def pipes_cost(project: m.Project, sections: Mapping[str, tuple[float, float]] | None = None,
               costs: Mapping[str, Any] | None = None,
               cfg: Mapping[str, Any] | None = None) -> float:  # fmt: skip
    """Sum of L x cost_per_m of every pipe ({id: (DE, PN)} replaces the project's)."""
    c = _cfg(cfg)
    cover = _rules(project, c)["cover_m"]
    total = 0.0
    for pid, p in project.pipes.items():
        de, pn = (sections or {}).get(pid, (_de(p), _pn(p)))
        total += p.length_m * cost_per_m(de, pn, _material(p), cover, costs)
    return total


# --------------------------------------------------------------------------- #
# 2. Cost-optimal option (M12 optimiser machinery)
# --------------------------------------------------------------------------- #


class CostOption(BaseModel):
    rank: int
    key: str
    label: str
    cost: float  # DEMO
    min_margin_m: float  # smallest P - p_min at the demand nodes
    changes: dict[str, tuple[float, float]]  # pipe name -> (designed DE, option DE)
    is_design: bool
    pareto: bool


class Optimisation(BaseModel):
    axes: list[str]  # pipe names varied
    levels: dict[str, list[float]]  # pipe name -> DE tried
    n_evaluated: int
    n_compliant: int
    rejected: dict[str, int]  # first failing criterion -> count
    options: list[CostOption]  # compliant, by cost (top)
    design_cost: float
    best_cost: float | None
    currency: str
    price_label: str


def _axes(project: m.Project, dd: DiameterDesign, res: calc.CaseResult, rules: Mapping[str, float],
          o: Mapping[str, Any], des: Sequence[float]) -> list[tuple[str, list[float]]]:  # fmt: skip
    """Pipes that govern the pressures (upsized ones + those upstream of the critical / lowest
    node) with their DE levels: designed DE - levels_down (never below the economic DE) to
    designed DE + levels_up."""
    nodes = list(dd.critical_nodes)
    dn = demand_nodes(project, res)
    if dn:
        nodes.append(min(dn, key=lambda i: res.nodes[project.nodes[i].name].pressure_m))
    chosen: dict[str, float] = {r.pipe_id: 0.0 for r in dd.upsizing}
    for nid in nodes:
        for pid in upstream_path(project, res, nid):
            chosen.setdefault(pid, 0.0)
    for pid in chosen:
        link = res.links.get(project.pipes[pid].name)
        chosen[pid] = abs(link.headloss_m) if link else 0.0
    keep = sorted(chosen, key=lambda i: (-chosen[i], i))[: int(o["max_axes"])]
    out = []
    for pid in sorted(keep, key=lambda i: topology.natural_key(project.pipes[i].name)):
        p = project.pipes[pid]
        cat = [s.DE_mm for s in catalogue(_material(p), _pn(p), des)]
        i = cat.index(_de(p))
        lo = max(cat.index(dd.economic_de.get(pid, cat[0])) if dd.economic_de.get(pid) in cat
                 else 0, i - int(o["levels_down"]))  # fmt: skip
        hi = min(len(cat) - 1, i + int(o["levels_up"]))
        levels = cat[lo: hi + 1]
        if len(levels) > 1:
            out.append((pid, levels))
    return out


def optimise_cost(
    project: m.Project,
    dd: DiameterDesign,
    opts: calc.CalcOptions | None = None,
    cfg: Mapping[str, Any] | None = None,
    *,
    coefficients: Mapping[str, tuple[float, str]] | None = None,
) -> tuple[Optimisation, list[CalcStep]]:
    """Cheapest compliant DE choices around the design (`project`, designed by `dd`).

    Reused from m12_reservoir.optimise: Variant / VariantResult (key = cache key), latin_hypercube
    (seed of the config), neighbours (local refinement around the best compliant options), rank
    (compliant by cost then margin), pareto_front (cost vs smallest pressure margin),
    first_reason (rejection counts). Each option = one EPANET run (m13_reseau.calc.run_case)."""
    c = _cfg(cfg)
    opts = opts or calc.options(c)
    o = c["design_auto"]["optimiser"]
    rules = _rules(project, c)
    des = [float(d) for d in c["design_auto"]["de_catalogue_mm"]]
    costs = load_config("network_costs")
    gamma = io_inp._gamma_w()
    p_min = rules["p_min_kpa"] / gamma
    base_res, _ = _run(project, "peak", opts, c, coefficients)
    axes = _axes(project, dd, base_res, rules, o, des) if base_res.valid else []
    names = [project.pipes[pid].name for pid, _ in axes]
    n_levels = [len(lv) for _, lv in axes]
    base_index = tuple(lv.index(_de(project.pipes[pid])) for pid, lv in axes)
    infeasible = {pid for pid, e in dd.economic.items() if not e.found}
    cache_: dict[str, m12_opt.VariantResult] = {}

    def sections(index: Sequence[int]) -> dict[str, tuple[float, float]]:
        return {pid: (lv[i], _pn(project.pipes[pid])) for (pid, lv), i in zip(axes, index,
                                                                              strict=True)}

    def variant(index: Sequence[int]) -> m12_opt.Variant:
        return m12_opt.Variant(type="reseau", params={
            project.pipes[pid].name: lv[i] for (pid, lv), i in zip(axes, index, strict=True)})

    def evaluate(index: tuple[int, ...]) -> m12_opt.VariantResult:
        v = variant(index)
        if v.key in cache_:
            return cache_[v.key]
        sec = sections(index)
        proj, _ = _set(project, sec, by="optimiser")
        res = base_res if index == base_index else _run(proj, "peak", opts, c, coefficients)[0]
        failing: list[str] = []
        margin = -math.inf
        if not res.valid:
            failing.append("CALC.invalide")
        else:
            press = [res.nodes[proj.nodes[nid].name].pressure_m for nid in demand_nodes(proj, res)]
            margin = min((P - p_min for P in press), default=math.inf)
            failing += [f"P_MIN.{proj.nodes[nid].name}" for nid in demand_nodes(proj, res)
                        if res.nodes[proj.nodes[nid].name].pressure_m < p_min - _EPS]
            for pid, p in proj.pipes.items():
                link = res.links.get(p.name)
                if link is None:
                    continue
                if abs(link.velocity_m_s) > rules["v_max_m_s"] + _EPS:
                    failing.append(f"V_MAX.{p.name}")
                J = abs(link.headloss_m) / p.length_m if p.length_m > 0 else 0.0
                if pid not in infeasible and J > rules["j_max_m_per_m"] + _EPS:
                    failing.append(f"J_MAX.{p.name}")
        cost = pipes_cost(project, sec, costs, c)
        r = m12_opt.VariantResult(
            variant=v, key=v.key, label=", ".join(f"{k} DE {x:g}" for k, x in v.params.items())
            or "dimensionnement", compliant=not failing,
            reason=m12_opt.first_reason(failing, res.valid, None), failing=failing,
            first_cost=cost, metric=cost,
            min_margin_pct=margin / p_min * 100.0 if math.isfinite(margin) else None,
            converged=res.valid,
        )  # fmt: skip
        cache_[v.key] = r
        return r

    evaluate(base_index)
    if axes:
        rng = np.random.default_rng(int(o["seed"]))
        for index in m12_opt.latin_hypercube(n_levels, int(o["samples"]), rng):
            evaluate(index)
        for _ in range(int(o["refine_rounds"])):
            best = m12_opt.rank(cache_.values())[: int(o["refine_best"])]
            todo: dict[str, tuple[int, ...]] = {}
            for r in best:
                idx = tuple(axes[a][1].index(r.variant.params[names[a]])
                            for a in range(len(axes)))  # fmt: skip
                for nb in m12_opt.neighbours(idx, n_levels):
                    k = variant(nb).key
                    if k not in cache_:
                        todo.setdefault(k, nb)
            plan = sorted(todo.values(), key=lambda ix: (pipes_cost(project, sections(ix), costs,
                                                                    c), ix))  # fmt: skip
            for nb in plan[: int(o["refine_max"])]:
                evaluate(nb)
    allres = list(cache_.values())
    ranked = m12_opt.rank(allres)
    ok_margins = [(r.min_margin_pct if r.min_margin_pct is not None else 0.0) for r in ranked]
    front = set(m12_opt.pareto_front([r.metric for r in ranked], ok_margins))  # type: ignore[misc]
    base_key = variant(base_index).key
    design_cost = cache_[base_key].metric or 0.0
    options = []
    for i, r in enumerate(ranked[: int(o["top"])]):
        params = r.variant.params
        options.append(CostOption(
            rank=i + 1, key=r.key, label=r.label, cost=float(r.metric),  # type: ignore[arg-type]
            min_margin_m=(r.min_margin_pct or 0.0) * p_min / 100.0,
            changes={nm: (_de(project.pipes[pid]), float(params[nm]))
                     for (pid, _), nm in zip(axes, names, strict=True)
                     if float(params[nm]) != _de(project.pipes[pid])},
            is_design=r.key == base_key, pareto=i in front,
        ))  # fmt: skip
    rejected: dict[str, int] = {}
    for r in allres:
        if not r.compliant and r.reason:
            head = r.reason.split(".")[0]
            rejected[head] = rejected.get(head, 0) + 1
    result = Optimisation(
        axes=names, levels={nm: list(lv) for nm, (_, lv) in zip(names, axes, strict=True)},
        n_evaluated=len(allres), n_compliant=len(ranked), rejected=rejected, options=options,
        design_cost=design_cost, best_cost=ranked[0].metric if ranked else None,
        currency=costs["currency"], price_label=costs["price_label"],
    )  # fmt: skip
    steps = [make_step(
        f"{PREFIX}.OPT.best", "Option de coût minimal (variantes conformes seulement)",
        "C_min = min(C_i, variantes conformes)", {"C_dim": design_cost},
        result.best_cost if result.best_cost is not None else "aucune variante conforme",
        costs["currency"], "m12_reservoir.optimise (hypercube latin, voisins, rang) ; "
        "config/network_costs.yaml", section=SECTION,
        note=f"{result.n_evaluated} variantes calculées par EPANET, {result.n_compliant} "
        f"conformes ; axes : {', '.join(names) or 'aucun'} ; "
        + (f"meilleure : {options[0].label}" if options else "")
        + f" ; {costs['price_label']}",
    )]  # fmt: skip
    for opt in options:
        steps.append(make_step(
            f"{PREFIX}.OPT.rang{opt.rank}", f"Option {opt.rank} : {opt.label}",
            "C = somme(L_i * c(DE_i, PN_i))", {}, opt.cost, costs["currency"],
            "m13_reseau.design.cost_per_m ; config/network_costs.yaml", section=SECTION,
            note=(("dimensionnement retenu ; " if opt.is_design else "")
                  + ("front de Pareto coût / marge ; " if opt.pareto else "")
                  + f"marge de pression minimale {_fr(opt.min_margin_m)} m ; "
                  + costs["price_label"]),
        ))  # fmt: skip
    return result, steps


def apply_option(project: m.Project, option: CostOption) -> m.Project:
    """The project with the DE of a cost option (PN kept); history records the changes."""
    by_name = {p.name: pid for pid, p in project.pipes.items()}
    sec = {by_name[nm]: (de, _pn(project.pipes[by_name[nm]]))
           for nm, (_, de) in option.changes.items()}  # fmt: skip
    return _set(project, sec, by="optimiser")[0]


# --------------------------------------------------------------------------- #
# 3-4. Profiles, PN, BC / reducer, M10 per pipe
# --------------------------------------------------------------------------- #


def model_profile(project: m.Project, pipe: m.Pipe, cfg: Mapping[str, Any] | None = None
                  ) -> Profile | None:  # fmt: skip
    """M10 profile of a pipe from the model elevations (end nodes + vertices with z), pipe line
    = ground - cover; None with fewer than two known elevations."""
    c = _cfg(cfg)
    pts = topology.profile(project, pipe)
    if len(pts) < 2:
        return None
    cover = _rules(project, c)["cover_m"]
    label = c["design_auto"]["profile_label"]
    ref = load_config("network_criteria")["profile"]["level_reference"]
    return Profile(points=tuple(
        ProfilePoint(point=k, pk_m=s, tn_m=z, projet_m=z - cover, depth_m=cover, note=label)
        for k, (s, z) in enumerate(pts, start=1)), level_reference=ref)  # fmt: skip


def reverse_profile(profile: Profile) -> Profile:
    """Same line from the other end (PK from the downstream end), points renumbered."""
    L = profile.points[-1].pk_m
    pts = list(reversed(profile.points))
    return profile.model_copy(update={"points": tuple(
        p.model_copy(update={"point": k, "pk_m": L - p.pk_m}) for k, p in enumerate(pts, 1))})


def _xy_at(pipe: m.Pipe, s: float, from_end: str, upstream: str) -> tuple[float, float]:
    """Plan position at chainage s [m, length used] from the upstream end of the flow."""
    xy = [(q.x, q.y) for q in pipe.vertices]
    sv = elevation._chainages(xy)
    scale = sv[-1] / pipe.length_m if pipe.length_m > 0 else 0.0
    g = s * scale if upstream == from_end else sv[-1] - s * scale
    return elevation._along(xy, sv, min(max(g, 0.0), sv[-1]))


class Protection(BaseModel):
    """A proposed break-pressure tank (BC) or pressure reducer."""

    kind: Literal["BC", "RED_P", "RED_SERVICE"]
    pipe: str
    pk_m: float  # from the upstream end of the flow
    x: float
    y: float
    level_m: float  # BC water level; reducer: downstream head setting (highest allowed)
    level_min_m: float | None = None  # reducer: lowest allowed downstream head
    viable: bool
    text: str


class PipeDesign(BaseModel):
    pipe_id: str
    pipe: str
    de_mm: float
    pn_bar: float
    Q_m3_s: float
    V_m_s: float
    J_m_per_m: float
    economic_reason: str
    pn_reason: str
    profile_source: str  # "MNT / levé" | model label | "absent"
    P_stat_max_m: float | None
    rising_main: bool
    n_ventouses: int
    n_vidanges: int
    n_blocks: int
    flat_length_m: float
    water_hammer: str  # summary, "" if not a rising main
    remarks: list[str]


def rising_mains(project: m.Project) -> set[str]:
    """Pipes from a pump (drawn node or in-line device) downstream to the first tank /
    reservoir, through nodes without demand with one pipe leaving (drawn direction)."""
    starts = []
    for nid, n in project.nodes.items():
        if n.kind == "pump":
            starts.append(n.ends[1] if n.ends else nid)
    out: set[str] = set()
    for s in starts:
        stack = [pid for pid, p in project.pipes.items() if p.from_node == s]
        while stack:
            pid = stack.pop()
            if pid in out:
                continue
            out.add(pid)
            nxt = project.nodes[project.pipes[pid].to_node]
            if nxt.kind in SUPPLY_KINDS or nxt.kind in (*m.DEVICE_KINDS, "bc"):
                continue
            dem = nxt.props.get("demand_m3_s")
            leaving = [q for q, p in project.pipes.items() if p.from_node == nxt.id]
            if (dem is None or float(dem.value) == 0.0) and len(leaving) == 1:  # type: ignore[arg-type]
                stack += leaving
    return out


def _prefixed(steps: Sequence[CalcStep], tag: str) -> list[CalcStep]:
    """M10 / M11 steps of one pipe under M13.DESIGN.<tag>. (M10 ids repeat between pipes)."""
    return [s.model_copy(update={"id": f"{PREFIX}.{tag}.{s.id}"}) for s in steps]


def _pn_rule(P_stat_m: float, de: float, material: str, rules: Mapping[str, float],
             c: Mapping[str, Any], gamma: float, sid: str, name: str
             ) -> tuple[float | None, CalcStep]:  # fmt: skip
    """PN of the rule of the config from the static envelope (None: above the highest PN)."""
    classes = pn_classes(material, de)
    if c["design_auto"]["pn_rule"] == "m11":
        r = load_config("etude_aep")["pn_rule"]
        pn: float | None = float(r["pn_above"] if P_stat_m > r["threshold_m"] else r["pn_default"])
        if pn not in classes:
            pn = None
        s = make_step(
            sid, f"PN de {name} (règle de M11, enveloppe statique)",
            "PN = PN_sup si P_stat > P_lim, sinon PN_inf",
            {"P_stat": P_stat_m, "P_lim": float(r["threshold_m"]), "PN_sup": float(r["pn_above"]),
             "PN_inf": float(r["pn_default"])},
            pn if pn is not None else f"> PN {max(classes):g}", "bar", "etude_aep.pn_rule",
            section=SECTION,
        )  # fmt: skip
        return pn, s
    margin = rules["pn_margin_kpa"]
    T = float(rules.get("water_temperature_c", c["design"]["water_temperature_c"]))
    f_T, f_src = m10_pipes.temperature_factor(material, T)  # PFA = f_T x PN (review C3)
    P_kpa = P_stat_m * gamma
    pn = next((x for x in classes if P_kpa + margin <= 100.0 * f_T * x + _EPS), None)
    why = (f"PN {pn:g} retenu : P_stat_max = {_fr(P_kpa, 0)} kPa"
           + (f" + {_frg(margin)} kPa" if margin else "") + f" ≤ {_fr(100 * f_T * pn, 0)} kPa"
           if pn is not None else
           f"P_stat_max = {_fr(P_kpa, 0)} kPa > PN {max(classes):g} (plus haut PN du "
           "catalogue) : PN maximal + brise-charge ou réducteur proposés")  # fmt: skip
    if pn is not None and pn > classes[0]:
        why += (f" ; PN {classes[0]:g} insuffisant ({_fr(100 * f_T * classes[0], 0)} kPa < "
                f"{_fr(P_kpa + margin, 0)} kPa)")
    s = make_step(
        sid, f"PN de {name} (enveloppe statique du profil)",
        "PN = min{PN_i : gamma_w * P_stat_max + m <= 100 * f_T * PN_i}",
        {"gamma_w": gamma, "P_stat_max": P_stat_m, "m": margin, "f_T": f_T},
        pn if pn is not None else f"> PN {max(classes):g}", "bar",
        "network_design.design.pn_margin_kpa ; config/pipes.yaml (PN du catalogue) ; "
        f"déclassement {f_src}",
        section=SECTION, note=f"{why} (f_T = {_fr(f_T, 3)} à {_frg(T)} °C)",
    )  # fmt: skip
    return pn, s


def _m10_configs(rules: Mapping[str, float], c: Mapping[str, Any], n: float, gamma: float
                 ) -> tuple[dict[str, Any], dict[str, Any]]:  # fmt: skip
    """M10 hydraulics config with the M13 rules (V_max, p_min; V_min judged by the economic
    diameter: 0 here), the head loss of the network calculation; hydraulics.yaml with the
    Hazen-Williams exponent of the calculation."""
    da = c["design_auto"]
    hyd = dict(load_config("network_criteria")["hydraulics"])
    s_pct = float(rules.get("minor_loss_pct", c["design"]["minor_loss_pct"]))  # same as EPANET (C5)
    hyd |= {"head_loss_method": da["m10_head_loss_method"], "singular_pct": s_pct,
            "velocity_min_m_s": 0.0, "velocity_max_m_s": rules["v_max_m_s"],
            "pressure_min_service_m": rules["p_min_kpa"] / gamma}  # fmt: skip
    hc = dict(load_config("hydraulics"))
    hc["hazen_williams"] = {**hc["hazen_williams"], "n_q": n}
    return hyd, hc


def _scenario_id(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", name) or "P"


# --------------------------------------------------------------------------- #
# Full design
# --------------------------------------------------------------------------- #


class DesignResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    project: m.Project  # designed network (DE, PN in the model, history by "design")
    diameters: DiameterDesign
    optimisation: Optimisation | None
    pipes: dict[str, PipeDesign]  # pipe id ->
    protections: list[Protection]
    peak: calc.CaseResult
    static: calc.CaseResult
    quantities: list[m11_qty.LineQuantities]  # pipes per DE / PN, equipment and chambers
    total_cost: float  # DEMO
    currency: str
    price_label: str
    ok: bool  # every check of the design passes
    failed: list[str]  # ids of the failed checks
    messages: list[str]


def design(
    project: m.Project,
    *,
    profiles: Mapping[str, Profile] | None = None,
    opts: calc.CalcOptions | None = None,
    cfg: Mapping[str, Any] | None = None,
    coefficients: Mapping[str, tuple[float, str]] | None = None,
    optimise: bool | None = None,
) -> tuple[DesignResult, list[CalcStep]]:
    """Automatic design (spec_M13 §7): diameters, PN, BC / reducers, M10 per pipe, cost-optimal
    option, quantities. profiles: pipe id -> M10 profile from the drawn direction (survey or DEM,
    e.g. m13_reseau.elevation.pipe_profiles); else the model elevations."""
    c = _cfg(cfg)
    opts = opts or calc.options(c)
    rules = _rules(project, c)
    da = c["design_auto"]
    des = [float(d) for d in da["de_catalogue_mm"]]
    gamma = io_inp._gamma_w()
    p_max = rules["p_max_kpa"] / gamma
    dd, steps = design_diameters(project, opts, c, coefficients=coefficients)
    messages = list(dd.messages)
    proj, peak = dd.project, dd.peak
    if not peak.valid:
        raise ValueError("Dimensionnement impossible : " + "; ".join(messages))
    static, _ = _run(proj, "static", opts, c, coefficients)
    if not static.valid:
        raise ValueError(f"Cas statique invalide : {static.invalid_reason}")
    hyd_cfg, hcfg = _m10_configs(rules, c, opts.hw_exponent, gamma)
    rising = rising_mains(proj)
    protections: list[Protection] = []
    pipes_out: dict[str, PipeDesign] = {}
    new_pn: dict[str, tuple[float, float]] = {}
    m10_steps: list[CalcStep] = []
    equip_counts = {"ventouses": 0, "vidanges": 0}
    order = sorted(proj.pipes, key=lambda i: topology.natural_key(proj.pipes[i].name))
    for pid in order:
        p = proj.pipes[pid]
        name, mat, de, pn0 = p.name, _material(p), _de(p), _pn(p)
        up, down = _ends_in_flow(proj, peak, pid)
        prof = (profiles or {}).get(pid)
        source = "levé / MNT" if prof is not None else ""
        if prof is None:
            prof = model_profile(proj, p, c)
            source = da["profile_label"] if prof is not None else "absent"
        if prof is not None and up != p.from_node:
            prof = reverse_profile(prof)
        link = peak.links.get(name)
        Q = abs(_flow(peak, p))
        remarks: list[str] = []
        eco = dd.economic.get(pid)
        if eco is not None and not eco.found and eco.adopted.V_m_s < rules["v_min_m_s"]:
            remarks.append(f"Vitesse lente (V = {_fr(link.velocity_m_s if link else 0.0)} m/s < "
                           f"{_frg(rules['v_min_m_s'])} m/s) : plus petit DE du catalogue")
        tag = f"{_scenario_id(name)}"
        Hs = static.nodes[_end_name(proj, p, up)].head_m
        H0 = peak.nodes[_end_name(proj, p, up)].head_m
        down_node = proj.nodes[down]
        delivery_open = not (down_node.kind in io_inp.JUNCTION_KINDS and peak.nodes.get(
            down_node.name) is not None and peak.nodes[down_node.name].demand_m3_s > 0)
        scn = m10_hyd.Scenario(
            id=tag, title=f"Conduite {name}, cas de pointe",
            Q_m3_s=max(Q, float(da["min_flow_m3_s"])),
            H0_m=H0, Hs_m=Hs, delivery_open=delivery_open,
            note=f"H0 = charge EPANET de pointe au nœud amont {proj.nodes[up].name}, Hs = "
            "charge du "
            f"cas statique ; profil : {source}",
        )  # fmt: skip
        P_stat: float | None = None
        hyd = wh = None
        pn_reason = ""
        n_v = n_d = n_blocks = 0
        flat = 0.0
        wh_text = ""
        pipe_steps: list[CalcStep] = []
        if prof is None:
            ends = [static.nodes[_end_name(proj, p, e)].pressure_m
                    for e in (p.from_node, p.to_node)]  # fmt: skip
            P_stat = max(ends)
            remarks.append("Profil absent (cotes manquantes) : PN sur les nœuds seulement, pas "
                           "d'équipements")  # fmt: skip
        else:
            m10p = _section(mat, pn0, de)
            if m10p is None:
                raise ValueError(f"{name} : DE {de:g} PN {pn0:g} absent du catalogue")
            hyd, _ = m10_hyd.run(prof, m10p, scn, cfg=hyd_cfg, hcfg=hcfg, gamma_w=gamma)
            P_stat = hyd.P_stat_max_m
        pn, s = _pn_rule(P_stat, de, mat, rules, c, gamma, f"{PREFIX}.PN.{name}", name)
        pipe_steps.append(s)
        pn_reason = str(s.note or s.title)
        classes = pn_classes(mat, de)
        exceeded = pn is None
        pn = pn if pn is not None else max(classes)
        if prof is not None and pid in rising:
            m10p = _section(mat, pn, de)
            hyd, _ = m10_hyd.run(prof, m10p, scn, cfg=hyd_cfg, hcfg=hcfg, gamma_w=gamma)  # type: ignore[arg-type]
            wh, _ = m10_wh.run(prof, m10p, hyd, upstream_open=False, hyd_cfg=hyd_cfg, hcfg=hcfg,  # type: ignore[arg-type]
                               gamma_w=gamma, kind="refoulement")  # pump trip (C1, C2)
            if wh.PN_required_bar is not None and wh.PN_required_bar > pn:
                pipe_steps.append(make_step(
                    f"{PREFIX}.PN.{name}.belier", f"PN {wh.PN_required_bar:g} retenu pour {name} : "
                    f"coup de bélier (conduite de refoulement)", "PN = PN_requis(P_stat + dH)",
                    {"dH": wh.dH_m, "P_max": wh.P_max_m}, wh.PN_required_bar, "bar",
                    "m10_reseau.water_hammer ; network_criteria.water_hammer.k_surge",
                    section=SECTION, note=f"PN {pn:g} donnait P_stat + dH > k PN ; {wh.text}",
                ))  # fmt: skip
                pn = wh.PN_required_bar
                pn_reason += f" ; PN {pn:g} pour le coup de bélier"
            elif wh.PN_required_bar is None:
                remarks.append("Coup de bélier : aucune classe du catalogue ne suffit, protection "
                               "anti-bélier à étudier")  # fmt: skip
            wh_text = wh.text
        if prof is not None:
            m10p = _section(mat, pn, de)
            scn_p = scn if pid not in rising else scn.model_copy(update={  # closed valve (C4)
                "shutoff_ratio": float(load_config("network_criteria")["water_hammer"]
                                       ["pump_trip"]["shutoff_ratio"])})  # fmt: skip
            hyd, s_h = m10_hyd.run(prof, m10p, scn_p, cfg=hyd_cfg, hcfg=hcfg, gamma_w=gamma)  # type: ignore[arg-type]
            pipe_steps += _prefixed(s_h, tag)
            if pid in rising:
                wh, s_w = m10_wh.run(prof, m10p, hyd, upstream_open=False, hyd_cfg=hyd_cfg,  # type: ignore[arg-type]
                                     hcfg=hcfg, gamma_w=gamma, kind="refoulement")  # fmt: skip
                pipe_steps += _prefixed(s_w, tag)
                wh_text = wh.text
            slopes, s_s = m10_slopes.run(prof)
            # same threshold rule as M10 (DE); the ends of a pipe are nodes of the network
            eq, s_e = m10_equipment.run(prof, DE_m=m10p.DE_mm / 1000.0, high_end=False)
            pipe_steps += _prefixed(s_s, tag) + _prefixed(s_e, tag)
            n_v = sum(1 for e in eq.proposals if e.type == "ventouse")
            n_d = sum(1 for e in eq.proposals if e.type == "vidange")
            n_blocks, flat = len(slopes.blocks), slopes.flat_length_m
            remarks += slopes.remarks
            if exceeded:
                for opt in hyd.proposal.options:
                    if opt.kind == "PN":
                        continue
                    for k, pk in enumerate(opt.pk_m):
                        x, y = _xy_at(p, pk, p.from_node, up)
                        if opt.kind == "BC":
                            lvl, lvl_min = opt.level_m[k], None
                        else:
                            lvl, lvl_min = opt.level_m[1], opt.level_m[0]
                        protections.append(Protection(
                            kind=opt.kind, pipe=name, pk_m=pk, x=x, y=y, level_m=lvl,
                            level_min_m=lvl_min, viable=opt.viable, text=opt.text,
                        ))  # fmt: skip
                    if not opt.pk_m:
                        remarks.append(opt.text)
        elif exceeded:
            remarks.append(f"PN {pn:g} dépassé en statique sans profil : brise-charge à placer "
                           "sur le levé")  # fmt: skip
        equip_counts["ventouses"] += n_v
        equip_counts["vidanges"] += n_d
        if pn != pn0:
            new_pn[pid] = (de, pn)
        m10_steps += pipe_steps
        pipes_out[pid] = PipeDesign(
            pipe_id=pid, pipe=name, de_mm=de, pn_bar=pn, Q_m3_s=Q,
            V_m_s=abs(link.velocity_m_s) if link else 0.0,
            J_m_per_m=abs(link.headloss_m) / p.length_m if link and p.length_m > 0 else 0.0,
            economic_reason=eco.reason if eco is not None else "",
            pn_reason=pn_reason, profile_source=source, P_stat_max_m=P_stat,
            rising_main=pid in rising, n_ventouses=n_v, n_vidanges=n_d, n_blocks=n_blocks,
            flat_length_m=flat, water_hammer=wh_text, remarks=remarks,
        )  # fmt: skip
    steps += m10_steps
    if new_pn:
        proj, _ = _set(proj, new_pn)
        peak, _ = _run(proj, "peak", opts, c, coefficients)
        if peak.valid:  # the PN changed Di: pressures checked again (upsizing if needed)
            n0 = max((r.pass_no for r in dd.upsizing), default=0) + 1
            proj, peak, rows, _, _, msg, s = _upsize_loop(
                proj, peak, opts, c, rules, des, coefficients, start_pass=n0, tag="UPPN")
            dd.upsizing.extend(rows)
            messages += msg
            steps += s
            for r in rows:
                pd = pipes_out[r.pipe_id]
                pipes_out[r.pipe_id] = pd.model_copy(update={"de_mm": r.de_after_mm})
        static, _ = _run(proj, "static", opts, c, coefficients)
    final_peak, s_peak = _run(proj, "peak", opts, c, coefficients)
    final_static, s_static = _run(proj, "static", opts, c, coefficients)
    steps += s_peak + s_static
    if not (final_peak.valid and final_static.valid):
        raise ValueError("Calcul final invalide : " + (final_peak.invalid_reason
                                                       or final_static.invalid_reason))  # fmt: skip
    # service pressure above p_max: pressure reducer proposals (one per feeding pipe)
    over = [(nid, final_static.nodes[n.name].pressure_m) for nid, n in proj.nodes.items()
            if n.kind in io_inp.JUNCTION_KINDS and n.name in final_static.nodes
            and final_static.nodes[n.name].pressure_m > p_max + _EPS]  # fmt: skip
    done: set[str] = set()
    for nid, P in sorted(over, key=lambda t: -t[1]):
        path = upstream_path(proj, final_peak, nid)
        # first pipe from the supply whose downstream node exceeds p_max
        first = None
        for pid in reversed(path):
            _, dn = _ends_in_flow(proj, final_peak, pid)
            if final_static.nodes[proj.nodes[dn].name].pressure_m > p_max + _EPS:
                first = pid
                break
        if first is None or first in done:
            continue
        done.add(first)
        p = proj.pipes[first]
        up, _ = _ends_in_flow(proj, final_peak, first)
        below = [n2 for n2 in over_nodes_downstream(proj, final_peak, first)]
        z_min = min(float(proj.nodes[x].props["elevation_m"].value) for x in below)  # type: ignore[arg-type]
        x, y = _xy_at(p, 0.0, p.from_node, up)
        s = step(
            f"{PREFIX}.RED.{p.name}", f"Réducteur de pression proposé à l'amont de {p.name} "
            f"(pression statique {_fr(P)} m > {_fr(p_max)} m au nœud {proj.nodes[nid].name})",
            "H_aval = z_min + P_max", {"z_min": z_min, "P_max": p_max},
            lambda z_min, P_max: z_min + P_max, "m", "network_design.design.p_max_kpa",
            section=SECTION, note="Consigne aval maximale : la plus basse des cotes desservies "
            "à l'aval + pression statique maximale ; à vérifier avec les pressions de pointe",
        )  # fmt: skip
        steps.append(s)
        protections.append(Protection(
            kind="RED_SERVICE", pipe=p.name, pk_m=0.0, x=x, y=y, level_m=float(s.value),  # type: ignore[arg-type]
            viable=True, text=s.title,
        ))  # fmt: skip
    steps += _final_checks(proj, final_peak, final_static, dd, rules, gamma)
    # cost-optimal option (on the final project, PN fixed)
    opt_res = None
    do_opt = bool(da["optimiser"]["enabled"]) if optimise is None else optimise
    if do_opt:
        dd_final = dd.model_copy(update={"project": proj, "peak": final_peak})
        opt_res, s = optimise_cost(proj, dd_final, opts, c, coefficients=coefficients)
        steps += s
    # quantities and cost (M11 line + appurtenances)
    lines, s, total, costs = _quantities(proj, equip_counts, rules)
    steps += s
    for pid, pd in pipes_out.items():
        p = proj.pipes[pid]
        link = final_peak.links.get(p.name)
        pipes_out[pid] = pd.model_copy(update={
            "de_mm": _de(p), "pn_bar": _pn(p),
            "V_m_s": abs(link.velocity_m_s) if link else 0.0,
            "J_m_per_m": abs(link.headloss_m) / p.length_m if link and p.length_m > 0 else 0.0,
        })  # fmt: skip
    steps = m.unique_steps(steps)
    failed = [s.id for s in steps if s.check is not None and not s.check.ok]
    dd = dd.model_copy(update={"project": proj})
    return DesignResult(
        project=proj, diameters=dd, optimisation=opt_res, pipes=pipes_out,
        protections=protections, peak=final_peak, static=final_static, quantities=lines,
        total_cost=total, currency=costs["currency"], price_label=costs["price_label"],
        ok=not failed, failed=failed, messages=messages,
    ), steps  # fmt: skip


def over_nodes_downstream(project: m.Project, res: calc.CaseResult, pid: str) -> list[str]:
    """Nodes fed through pipe `pid` (downstream in the flow of `res`), the downstream end
    included; only nodes with an elevation."""
    down_of: dict[str, list[str]] = {}
    for q in project.pipes:
        up, dn = _ends_in_flow(project, res, q)
        down_of.setdefault(up, []).append(dn)
    _, start = _ends_in_flow(project, res, pid)
    seen, stack = {start}, [start]
    while stack:
        cur = stack.pop()
        for nxt in down_of.get(cur, []):
            if nxt not in seen and project.nodes[nxt].kind not in SUPPLY_KINDS:
                seen.add(nxt)
                stack.append(nxt)
    return sorted(n for n in seen if "elevation_m" in project.nodes[n].props)


def _final_checks(project: m.Project, peak: calc.CaseResult, static: calc.CaseResult,
                  dd: DiameterDesign, rules: Mapping[str, float], gamma: float
                  ) -> list[CalcStep]:  # fmt: skip
    """Checks of the designed network: P >= p_min at the demand nodes (peak), P <= p_max at the
    junctions (static), J <= J_max and V <= V_max per pipe (peak); V < V_min = remark."""
    out: list[CalcStep] = []
    p_min, p_max = rules["p_min_kpa"] / gamma, rules["p_max_kpa"] / gamma
    ref = "network_design.design"
    for nid in demand_nodes(project, peak):
        n = project.nodes[nid]
        out.append(check(f"{PREFIX}.CHK.P_MIN.{n.name}", f"Pression de service au nœud {n.name} "
                         "(pointe)", "P >= P_min", peak.nodes[n.name].pressure_m, p_min, "m",
                         f"{ref}.p_min_kpa", sense=">=", lhs_symbol="P", rhs_symbol="P_min",
                         section=SECTION))  # fmt: skip
    for n in project.nodes.values():
        if n.kind in io_inp.JUNCTION_KINDS and n.name in static.nodes:
            out.append(check(f"{PREFIX}.CHK.P_MAX.{n.name}", f"Pression statique au nœud "
                             f"{n.name}", "P_stat <= P_max", static.nodes[n.name].pressure_m,
                             p_max, "m", f"{ref}.p_max_kpa", lhs_symbol="P_stat",
                             rhs_symbol="P_max", section=SECTION,
                             note="Dépassement : réducteur de pression proposé"))  # fmt: skip
    for pid, p in project.pipes.items():
        link = peak.links.get(p.name)
        if link is None:
            continue
        V = abs(link.velocity_m_s)
        J = abs(link.headloss_m) / p.length_m if p.length_m > 0 else 0.0
        eco = dd.economic.get(pid)
        note = eco.reason if eco is not None else ""
        out.append(check(f"{PREFIX}.CHK.J.{p.name}", f"Perte de charge unitaire de {p.name} "
                         f"(DE {_de(p):g} PN {_pn(p):g})", "J <= J_max", J,
                         rules["j_max_m_per_m"], "m/m", f"{ref}.j_max_m_per_m",
                         lhs_symbol="J", rhs_symbol="J_max", section=SECTION,
                         note=note))  # fmt: skip
        out.append(check(f"{PREFIX}.CHK.V.{p.name}", f"Vitesse de {p.name}", "V <= V_max", V,
                         rules["v_max_m_s"], "m/s", f"{ref}.v_max_m_s", lhs_symbol="V",
                         rhs_symbol="V_max", section=SECTION))  # fmt: skip
        if V < rules["v_min_m_s"] - _EPS:
            out.append(make_step(
                f"{PREFIX}.CHK.V_lente.{p.name}", f"Vitesse lente dans {p.name} (remarque)",
                "V < V_min", {"V": V, "V_min": rules["v_min_m_s"]}, V, "m/s",
                f"{ref}.v_min_m_s", section=SECTION,
                note="Aucun DE plus petit au catalogue ou débit trop faible : risque de dépôts, "
                "purges à prévoir ; remarque, pas une vérification",
            ))  # fmt: skip
    return out


def _quantities(project: m.Project, counts: Mapping[str, int], rules: Mapping[str, float]
                ) -> tuple[list[m11_qty.LineQuantities], list[CalcStep], float,
                           dict[str, Any]]:  # fmt: skip
    """Pipes per DE / PN (+ extra length, trench) and equipment with chambers: M11 code."""
    costs = load_config("network_costs")
    aep = load_config("etude_aep")
    lengths = {p.name: p.length_m for p in project.pipes.values()}
    classes = {p.name: (_de(p), _pn(p)) for p in project.pipes.values()}
    groups = m11_qty.group_lengths(lengths, classes)
    designations = {k: classes[next(iter(v))] for k, v in groups.items()}
    line, s1 = m11_qty.line("M13", "Réseau dimensionné", groups, designations,
                            {"quantities": {"cover_m": rules["cover_m"]}}, costs,
                            pn_note="DE et PN : dimensionnement automatique M13")  # fmt: skip
    steps = list(s1)
    lines = [line]
    total = line.total
    n = {k: int(v) for k, v in counts.items() if v}
    if n:
        steps.append(make_step(
            f"{PREFIX}.QTY.equipements", "Équipements proposés sur les profils (M10)",
            "N = somme des propositions par conduite", {f"N_{k}": float(v) for k, v in n.items()},
            float(sum(n.values())), "u", "m10_reseau.equipment", section=SECTION,
            note="Comptes des propositions M10 (non ceux d'une étude) ; un regard par équipement",
        ))  # fmt: skip
        eq, s2 = m11_qty.appurtenances(n, aep, costs)
        steps += s2
        lines.append(eq)
        total += eq.total
    steps.append(make_step(
        f"{PREFIX}.QTY.total", "Montant DEMO du réseau dimensionné", "C = somme(C_lignes)",
        {f"C_{ln.id}": ln.total for ln in lines}, total, costs["currency"],
        "config/network_costs.yaml", section=SECTION, note=costs["price_label"],
    ))  # fmt: skip
    return lines, steps, total, costs
