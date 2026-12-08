"""Demand allocation to the nodes of a network drawn on the map (spec_M13 §4, step R5).

Four methods, each a pure function returning `Demands` (node id -> m3/s, SI) and its CalcSteps:
1. `point_demands`: delivery points (standpipe, connection, potence): typed value, else the DEMO
   value of config/network_design.yaml `demand.point_l_s`.
2. `zone_demands`: per zone, declared demand, else population x dotation with the M11 formulas
   (m11_etude_aep.demand: domestic need, losses, peak day Kj of config/etude_aep.yaml), split to
   the nodes inside the polygon (equal, or by half the length of their pipes).
3. `demand_along_pipes` (« débit en route »): unit flow q = Q_total / ΣL; each pipe gives q L / 2
   to each end; the half of an end that takes no demand (source, reservoir, tank ...:
   `demand.no_demand_kinds`) goes to the other end, so ΣD = Q_total. L = length used by the
   calculation (study length if given). `allocate_along_pipes` applies it to a project.
4. `from_m11_study`: node demands of an M11 study (nodes.csv of each case, read by
   m11_etude_aep.project) and `m11_total_flow` (peak day flow of m11_etude_aep.demand).
Cases (`case_demands`): peak (dynamic) and static = node demand x coefficient, as in M11 (peak 1,
static 0.01: config `demand.cases`, or project.yaml distribution.design_rules of an M11 study).
`combine` sums methods, `store` writes `demand_m3_s` on the nodes (source + history),
`display_l_s` gives the values in L/s for the screen. Messages in French.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import demand as m11_demand
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau import units
from hydra_etudes.m13_reseau.topology import natural_key
from hydra_etudes.trace import CalcStep, make_step, step

SECTION = "M13 §4"
REF = "spec_M13 §4 ; config/network_design.yaml demand"
FIELD = "demand_m3_s"
XY = tuple[float, float]


class Demands(BaseModel):
    """Node demands of one method (or of a sum / a case), SI."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    method: str
    case: str = "base"
    values_m3_s: dict[str, float]  # node id -> demand
    sources: dict[str, m.Source]  # node id -> source of the value
    notes: list[str] = []

    @property
    def total_m3_s(self) -> float:
        return sum(self.values_m3_s.values())


class AlongPipes(NamedTuple):
    unit_flow_m3_s_per_m: float
    total_length_m: float
    demands_m3_s: dict[str, float]
    moved: dict[str, str]  # node that gave its share -> nodes that received it (text)
    excluded: list[str]  # pipes between two ends without demand
    steps: list[CalcStep]


def _cfg(cfg: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return cfg or load_config("network_design")


def _sorted(ids: Iterable[str]) -> list[str]:
    return sorted(ids, key=natural_key)


def takes_demand(node: m.Node, cfg: Mapping[str, Any] | None = None) -> bool:
    """A node of the drawing whose kind has a demand field and is not in `no_demand_kinds`."""
    c = _cfg(cfg)
    return (node.ends is None and FIELD in m.NODE_PROPS[node.kind]
            and node.kind not in c["demand"]["no_demand_kinds"])  # fmt: skip


def _l_s(value_l_s: float, cfg: Mapping[str, Any]) -> float:
    return units.to_si(value_l_s, "L/s", FIELD, cfg)


# --------------------------------------------------------------------------- #
# 1. Point demands
# --------------------------------------------------------------------------- #


def point_demands(
    project: m.Project,
    *,
    user_m3_s: Mapping[str, float] | None = None,
    potences: Iterable[str] = (),
    cfg: Mapping[str, Any] | None = None,
) -> tuple[Demands, list[CalcStep]]:
    """Demand of every standpipe, connection and potence: value given here (user) > value already
    typed on the node (any source but demo / calc) > DEMO of `demand.point_l_s`."""
    c = _cfg(cfg)
    pt = c["demand"]["point_l_s"]
    user = dict(user_m3_s or {})
    pot = set(potences)
    for nid in [*user, *pot]:
        if nid not in project.nodes:
            raise ValueError(f"Nœud {nid} absent du projet")
        if not takes_demand(project.nodes[nid], c):
            n = project.nodes[nid]
            raise ValueError(f"Nœud {n.name} ({n.kind}) : pas de demande ponctuelle possible")
    points = {nid for nid, n in project.nodes.items()
              if n.ends is None and n.kind in ("standpipe", "connection")}  # fmt: skip
    targets = points | pot | set(user)
    values: dict[str, float] = {}
    sources: dict[str, m.Source] = {}
    steps: list[CalcStep] = []
    for nid in _sorted(targets):
        n = project.nodes[nid]
        kind = "potence" if nid in pot else n.kind
        typed = n.props.get(FIELD)
        sid = f"M13.DEM.PT.{nid}"
        title = f"Demande ponctuelle au nœud {n.name} ({kind})"
        if nid in user:
            q, src, note = float(user[nid]), "user", "valeur saisie"
        elif typed is not None and typed.source not in ("demo", "calc"):
            q, src, note = float(typed.value), typed.source, f"valeur du nœud ({typed.source})"  # type: ignore[arg-type,assignment]
        else:
            if kind not in pt:
                raise ValueError(f"Nœud {n.name} : pas de valeur DEMO pour le type {kind}")
            s = step(sid, title, "q = q_type / 1000", {"q_type": float(pt[kind])},
                     lambda q_type: _l_s(q_type, c), "m3/s",
                     f"{REF}.point_l_s.{kind} (DEMO)", section=SECTION,
                     note="Valeur DEMO à confirmer (L/s convertis en m3/s).")  # fmt: skip
            steps.append(s)
            values[nid], sources[nid] = float(s.value), "demo"
            continue
        steps.append(make_step(sid, title, "q = q_saisi", {"q_saisi": q}, q, "m3/s", REF,
                               section=SECTION, note=note))  # fmt: skip
        values[nid], sources[nid] = q, src  # type: ignore[assignment]
    return Demands(method="point", values_m3_s=values, sources=sources), steps


# --------------------------------------------------------------------------- #
# 2. Zones
# --------------------------------------------------------------------------- #


def point_in_polygon(pt: XY, polygon: Sequence[XY], eps: float = 1e-9) -> bool:
    """Ray casting (even-odd rule); a point on an edge (within eps metres) is inside."""
    x, y = pt
    n = len(polygon)
    inside = False
    for i in range(n):
        (x1, y1), (x2, y2) = polygon[i], polygon[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        seg2 = dx * dx + dy * dy
        if seg2 > 0:
            t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / seg2))
            if (x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2 <= eps * eps:
                return True
        elif (x - x1) ** 2 + (y - y1) ** 2 <= eps * eps:
            return True
        if (y1 > y) != (y2 > y):
            x_cross = x1 + (y - y1) * dx / dy
            if x < x_cross:
                inside = not inside
    return inside


def nodes_in_zone(project: m.Project, zone_id: str, cfg: Mapping[str, Any] | None = None
                  ) -> list[str]:  # fmt: skip
    """Nodes inside the polygon that can take a demand, natural id order."""
    z = project.zones[zone_id]
    poly = [(p.x, p.y) for p in z.polygon]
    return [
        nid
        for nid in _sorted(project.nodes)
        if takes_demand(project.nodes[nid], cfg)
        and point_in_polygon((project.nodes[nid].point.x, project.nodes[nid].point.y), poly)
    ]


def half_lengths(project: m.Project) -> dict[str, float]:
    """Node id -> Σ L / 2 of the pipes connected to it (length used by the calculation)."""
    out: dict[str, float] = {}
    for p in project.pipes.values():
        for end in (p.from_node, p.to_node):
            out[end] = out.get(end, 0.0) + p.length_m / 2.0
    return out


def zone_flow(
    zid: str,
    zone_name: str,
    population: float,
    dotation_l_hab_d: float,
    aep_cfg: Mapping[str, Any],
    cfg: Mapping[str, Any],
) -> tuple[float, list[CalcStep]]:
    """Peak day flow of a zone [m3/s] with the M11 formulas: Q_dom = P d / 1000,
    Q_moy = Q_dom (1 + p / 100), Q_jmax = Kj Q_moy, Q = Q_jmax / 86400."""
    d = aep_cfg["demand"]
    pre = f"M13.DEM.ZONE.{zid}"
    ref_m11 = "m11_etude_aep.demand ; config/etude_aep.yaml demand"
    s1 = step(f"{pre}.Q_dom", f"Besoin domestique de la zone {zone_name}", "Q_dom = P * d / 1000",
              {"P": population, "d": dotation_l_hab_d},
              lambda P, d: m11_demand.domestic_need(P, d), "m3/d", ref_m11,
              section=SECTION)  # fmt: skip
    s2 = step(f"{pre}.Q_moy", f"Besoin moyen (pertes comprises) de la zone {zone_name}",
              "Q_moy = Q_dom * (1 + p / 100)", {"Q_dom": s1.value, "p": d["losses_pct"]},
              lambda Q_dom, p: m11_demand.mean_day(Q_dom, p), "m3/d",
              "etude_aep.demand.losses_pct (DEMO)", section=SECTION)  # fmt: skip
    s3 = step(f"{pre}.Q_jmax", f"Besoin du jour de pointe de la zone {zone_name}",
              "Q_jmax = Kj * Q_moy", {"Kj": d["peak_day_coef"], "Q_moy": s2.value},
              m11_demand.peak_day, "m3/d", "etude_aep.demand.peak_day_coef (DEMO)",
              section=SECTION)  # fmt: skip
    s4 = step(f"{pre}.Q", f"Débit de la zone {zone_name}", "Q = Q_jmax / 86400",
              {"Q_jmax": s3.value}, lambda Q_jmax: units.to_si(Q_jmax, "m3/j", FIELD, cfg),
              "m3/s", "network_design.units.flow_per_m3_s", section=SECTION)  # fmt: skip
    return float(s4.value), [s1, s2, s3, s4]


def zone_demands(
    project: m.Project,
    *,
    zone_ids: Iterable[str] | None = None,
    dotation_l_hab_d: float | None = None,
    split: str | None = None,
    cfg: Mapping[str, Any] | None = None,
    aep_cfg: Mapping[str, Any] | None = None,
) -> tuple[Demands, list[CalcStep]]:
    """Flow of each zone (declared demand, else population x dotation) split to its nodes."""
    c = _cfg(cfg)
    a = aep_cfg or load_config("etude_aep")
    zc = c["demand"]["zone"]
    how = split or zc["split"]
    if how not in ("equal", "length"):
        raise ValueError(f"Répartition {how!r} inconnue (equal ou length)")
    dot = float(dotation_l_hab_d if dotation_l_hab_d is not None else zc["dotation_l_hab_d"])
    dot_src = "valeur saisie" if dotation_l_hab_d is not None else "valeur DEMO à confirmer"
    hl = half_lengths(project)
    values: dict[str, float] = {}
    sources: dict[str, m.Source] = {}
    notes: list[str] = []
    steps: list[CalcStep] = []
    ids = _sorted(project.zones if zone_ids is None else zone_ids)
    for zid in ids:
        if zid not in project.zones:
            raise ValueError(f"Zone {zid} absente du projet")
        z = project.zones[zid]
        pre = f"M13.DEM.ZONE.{zid}"
        if z.demand_m3_s is not None:
            Q = float(z.demand_m3_s.value)  # type: ignore[arg-type]
            steps.append(make_step(f"{pre}.Q", f"Débit de la zone {z.name}", "Q = Q_zone",
                                   {"Q_zone": Q}, Q, "m3/s", REF, section=SECTION,
                                   note=f"demande déclarée ({z.demand_m3_s.source})"))  # fmt: skip
        elif z.population is not None:
            Q, s = zone_flow(zid, z.name, float(z.population.value), dot, a, c)  # type: ignore[arg-type]
            steps += s
            notes.append(f"Zone {z.name} : dotation {dot:g} L/hab/j ({dot_src})")
        else:
            notes.append(f"Zone {z.name} : ni population ni demande, aucune demande répartie")
            continue
        inside = nodes_in_zone(project, zid, c)
        if not inside:
            notes.append(f"Zone {z.name} : aucun nœud de distribution dans le polygone, "
                         f"{Q * 1000:.3f} L/s non répartis")  # fmt: skip
            continue
        w = {nid: (hl.get(nid, 0.0) if how == "length" else 1.0) for nid in inside}
        rule = how
        if sum(w.values()) <= 0:
            w, rule = dict.fromkeys(inside, 1.0), "equal"
            notes.append(f"Zone {z.name} : nœuds sans conduite, répartition égale")
        W = sum(w.values())
        for nid in inside:
            n = project.nodes[nid]
            formula = "D = Q * w / W" if rule == "length" else "D = Q / n"
            vars_ = {"Q": Q, "w": w[nid], "W": W} if rule == "length" else \
                {"Q": Q, "n": len(inside)}  # fmt: skip
            s = step(f"{pre}.{nid}.D", f"Part de la zone {z.name} au nœud {n.name}", formula,
                     vars_, (lambda Q, w, W: Q * w / W) if rule == "length"
                     else (lambda Q, n: Q / n), "m3/s", f"{REF}.zone.split = {rule}",
                     section=SECTION,
                     note="w = Σ L / 2 des conduites du nœud, W = Σ w des nœuds de la zone"
                     if rule == "length" else "")  # fmt: skip
            steps.append(s)
            values[nid] = values.get(nid, 0.0) + float(s.value)
            sources[nid] = "calc"
    return Demands(method="zone", values_m3_s=values, sources=sources, notes=notes), steps


# --------------------------------------------------------------------------- #
# 3. Distributed along pipes (« débit en route »)
# --------------------------------------------------------------------------- #


def demand_along_pipes(
    pipes: Sequence[tuple[str, str, str, float]],
    total_m3_s: float,
    no_demand: Iterable[str] = (),
    names: Mapping[str, str] | None = None,
    prefix: str = "M13.DEM.ROUTE",
) -> AlongPipes:
    """Pipes (id, from, to, L [m]): q = Q_total / ΣL; each pipe gives q L / 2 to each end; the half
    of an end in `no_demand` goes to the other end. Pipes with both ends in `no_demand` carry no
    demand (not in ΣL). Returns node demands [m3/s] with ΣD = Q_total."""
    nd = set(no_demand)
    nm = dict(names or {})
    label = lambda x: nm.get(x, x)  # noqa: E731
    used = [p for p in pipes if not (p[1] in nd and p[2] in nd)]
    excluded = [p[0] for p in pipes if p[1] in nd and p[2] in nd]
    if total_m3_s < 0:
        raise ValueError("Débit total négatif")
    if not used:
        raise ValueError("Aucune conduite pour répartir le débit en route")
    steps: list[CalcStep] = []
    sL = step(f"{prefix}.L_tot", "Longueur totale des conduites desservies", "L_tot = Σ L_i",
              {f"L_{label(p[0])}": float(p[3]) for p in used},
              lambda **L: float(sum(L.values())), "m", REF, section=SECTION,
              note=("conduites sans demande (deux extrémités sans demande) : "
                    + ", ".join(label(x) for x in excluded)) if excluded else "")  # fmt: skip
    L_tot = float(sL.value)
    if L_tot <= 0:
        raise ValueError("Longueur totale nulle : débit en route impossible")
    sq = step(f"{prefix}.q", "Débit en route unitaire", "q = Q_total / L_tot",
              {"Q_total": total_m3_s, "L_tot": L_tot}, lambda Q_total, L_tot: Q_total / L_tot,
              "m3/s/m",
              REF, section=SECTION)  # fmt: skip
    q = float(sq.value)
    steps += [sL, sq]
    parts: dict[str, list[tuple[str, float, str]]] = {}  # node -> (symbol, value, text)
    moved: dict[str, list[str]] = {}
    for pid, a, b, L in used:
        s = step(f"{prefix}.{pid}.demi", f"Demi-débit en route de la conduite {label(pid)}",
                 "q_L2 = q * L / 2", {"q": q, "L": float(L)}, lambda q, L: q * L / 2.0, "m3/s",
                 REF, section=SECTION)  # fmt: skip
        steps.append(s)
        half = float(s.value)
        for end, other in ((a, b), (b, a)):
            if end in nd:
                parts.setdefault(other, []).append((f"q_{label(pid)}_{label(end)}", half,
                                                    f"part de {label(end)} reportée"))  # fmt: skip
                moved.setdefault(end, []).append(label(other))
            else:
                parts.setdefault(end, []).append((f"q_{label(pid)}", half, ""))
    demands: dict[str, float] = {}
    for nid in _sorted(parts):
        sym = {k: v for k, v, _ in parts[nid]}
        moved_txt = [f"{k} : {t}" for k, _, t in parts[nid] if t]
        s = step(f"{prefix}.{nid}.D", f"Demande en route au nœud {label(nid)}",
                 "D = " + " + ".join(sym), sym, lambda **v: float(sum(v.values())), "m3/s", REF,
                 section=SECTION, note="; ".join(moved_txt))  # fmt: skip
        steps.append(s)
        demands[nid] = float(s.value)
    st = step(f"{prefix}.somme", "Somme des demandes en route (= Q_total)", "ΣD = Σ D_i",
              {f"D_{label(k)}": v for k, v in demands.items()},
              lambda **v: float(sum(v.values())), "m3/s", REF, section=SECTION)  # fmt: skip
    steps.append(st)
    return AlongPipes(q, L_tot, demands, {k: ", ".join(v) for k, v in moved.items()}, excluded,
                      steps)  # fmt: skip


def allocate_along_pipes(
    project: m.Project,
    total_m3_s: float,
    *,
    pipe_ids: Iterable[str] | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> tuple[Demands, list[CalcStep]]:
    """`demand_along_pipes` on the pipes of a project (all, or `pipe_ids`), L = `Pipe.length_m`
    (study length if given)."""
    c = _cfg(cfg)
    ids = _sorted(project.pipes if pipe_ids is None else pipe_ids)
    for pid in ids:
        if pid not in project.pipes:
            raise ValueError(f"Conduite {pid} absente du projet")
    pipes = [(pid, project.pipes[pid].from_node, project.pipes[pid].to_node,
              project.pipes[pid].length_m) for pid in ids]  # fmt: skip
    nd = [nid for nid, n in project.nodes.items() if not takes_demand(n, c)]
    names = {**{k: n.name for k, n in project.nodes.items()},
             **{k: p.name for k, p in project.pipes.items()}}  # fmt: skip
    r = demand_along_pipes(pipes, total_m3_s, nd, names)
    notes = [f"Part de {names[k]} reportée sur {v}" for k, v in r.moved.items()]
    study = [names[pid] for pid in ids if project.pipes[pid].length_is_study]
    if study:
        notes.append("Longueur de l'étude utilisée pour " + ", ".join(study))
    if r.excluded:
        notes.append("Conduites sans demande : " + ", ".join(names[x] for x in r.excluded))
    return Demands(method="route", values_m3_s=r.demands_m3_s,
                   sources=dict.fromkeys(r.demands_m3_s, "calc"), notes=notes), r.steps  # fmt: skip


# --------------------------------------------------------------------------- #
# 4. From an M11 study
# --------------------------------------------------------------------------- #


def _m11_case_cfg(name: str, aep_cfg: Mapping[str, Any]) -> Mapping[str, Any]:
    projects = aep_cfg.get("projects", {})
    if name not in projects:
        raise ValueError(f"Étude {name!r} absente de config/etude_aep.yaml projects")
    return projects[name]["cases"]


def from_m11_study(
    name: str,
    data_dir: str | Path,
    *,
    project: m.Project | None = None,
    cfg: Mapping[str, Any] | None = None,
    aep_cfg: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Demands], list[CalcStep]]:
    """Node demands of each case of an M11 study (nodes.csv read by m11_etude_aep.project), keyed
    by the M13 case (`demand.m11_cases`). With `project`: M11 node id = M13 node name."""
    from hydra_etudes.m11_etude_aep import project as m11_project

    c = _cfg(cfg)
    a = aep_cfg or load_config("etude_aep")
    m11_cases = _m11_case_cfg(name, a)
    mapping = {case: m11 for case, m11 in c["demand"]["m11_cases"].items() if m11 in m11_cases}
    data = m11_project.read_input(Path(data_dir), {m11: m11_cases[m11]
                                                   for m11 in mapping.values()})  # fmt: skip
    by_name = {n.name: nid for nid, n in project.nodes.items()} if project else {}
    if project is not None:
        missing = sorted({k for d in data.demands_l_s.values() for k, v in d.items() if v}
                         - set(by_name), key=natural_key)  # fmt: skip
        if missing:
            raise ValueError("Nœuds de l'étude M11 absents du projet (nom) : " + ", ".join(missing))
    out: dict[str, Demands] = {}
    steps: list[CalcStep] = []
    for case, m11 in mapping.items():
        col = m11_cases[m11]["demand_column"]
        values: dict[str, float] = {}
        for sid in _sorted(data.demands_l_s[m11]):
            v = data.demands_l_s[m11][sid]
            if v == 0:
                continue
            nid = by_name.get(sid, sid)
            s = step(f"M13.DEM.M11.{case}.{nid}", f"Demande de l'étude M11 au nœud {sid} ({case})",
                     "D = D_etude / 1000", {"D_etude": v}, lambda D_etude: _l_s(D_etude, c),
                     "m3/s", f"data/real/{name}/nodes.csv {col} (m11_etude_aep.project)",
                     section=SECTION)  # fmt: skip
            steps.append(s)
            values[nid] = float(s.value)
        out[case] = Demands(method="m11", case=case, values_m3_s=values,
                            sources=dict.fromkeys(values, "import"),
                            notes=[f"Étude M11 {name}, colonne {col} de nodes.csv"])  # fmt: skip
    return out, steps


def m11_total_flow(
    name: str, data_dir: str | Path, year: int | None = None
) -> tuple[float, list[CalcStep]]:
    """Peak day flow of the M11 demand (m11_etude_aep.demand.run_demand) of `year` (default: end
    of the horizon) [m3/s], e.g. the Q_total of `allocate_along_pipes`."""
    res, steps = m11_demand.run_demand(name, Path(data_dir))
    y = max(res.years) if year is None else year
    if y not in res.years:
        raise ValueError(f"Année {y} absente de la demande M11 ({', '.join(map(str, res.years))})")
    s = step("M13.DEM.M11.Q_total", f"Débit total de l'étude M11 {name} ({y})",
             "Q_total = Q_jmax / 1000", {"Q_jmax": res.years[y].Q_jmax_l_s},
             lambda Q_jmax: units.to_si(Q_jmax, "L/s", FIELD), "m3/s",
             f"M11.DEM.{y}.Q_jmax_l_s", section=SECTION)  # fmt: skip
    return float(s.value), [*steps, s]


# --------------------------------------------------------------------------- #
# Cases, sum, storage, display
# --------------------------------------------------------------------------- #


def case_coefficients(
    cfg: Mapping[str, Any] | None = None, study_raw: Mapping[str, Any] | None = None
) -> dict[str, tuple[float, str]]:
    """Case -> (coefficient, origin): project.yaml distribution.design_rules of an M11 study
    (peak_coef_dynamic / peak_coef_static) if given, else config `demand.cases` (DEMO)."""
    c = _cfg(cfg)
    rules = ((study_raw or {}).get("distribution") or {}).get("design_rules") or {}
    keys = {"peak": "peak_coef_dynamic", "static": "peak_coef_static"}
    out: dict[str, tuple[float, str]] = {}
    for case, coef in c["demand"]["cases"].items():
        k = keys.get(case)
        if k and k in rules:
            out[case] = (float(rules[k]), f"project.yaml distribution.design_rules.{k}")
        else:
            out[case] = (float(coef), f"network_design.demand.cases.{case} (DEMO)")
    return out


def case_demands(
    base: Demands,
    case: str,
    *,
    coefficients: Mapping[str, tuple[float, str]] | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> tuple[Demands, list[CalcStep]]:
    """D_case = k_case x D of every node (peak: 1, static: 0.01 as in M11)."""
    coefs = coefficients or case_coefficients(cfg)
    if case not in coefs:
        raise ValueError(f"Cas {case!r} inconnu ({', '.join(coefs)})")
    k, origin = coefs[case]
    values: dict[str, float] = {}
    steps: list[CalcStep] = []
    for nid in _sorted(base.values_m3_s):
        s = step(f"M13.DEM.{case}.{nid}", f"Demande du cas {case} au nœud {nid}", "D_cas = k * D",
                 {"k": k, "D": base.values_m3_s[nid]}, lambda k, D: k * D, "m3/s", origin,
                 section=SECTION)  # fmt: skip
        steps.append(s)
        values[nid] = float(s.value)
    return Demands(method=base.method, case=case, values_m3_s=values,
                   sources=dict.fromkeys(values, "calc"),
                   notes=[*base.notes, f"Cas {case} : k = {k:g} ({origin})"]), steps  # fmt: skip


def combine(*parts: Demands) -> tuple[Demands, list[CalcStep]]:
    """Sum of several methods per node; a node fed by one method keeps its source."""
    contrib: dict[str, list[tuple[str, float, m.Source]]] = {}
    for d in parts:
        for nid, v in d.values_m3_s.items():
            contrib.setdefault(nid, []).append((d.method, v, d.sources[nid]))
    values: dict[str, float] = {}
    sources: dict[str, m.Source] = {}
    steps: list[CalcStep] = []
    for nid in _sorted(contrib):
        items = contrib[nid]
        if len(items) == 1:
            values[nid], sources[nid] = items[0][1], items[0][2]
            continue
        sym = {f"D_{meth}_{i}": v for i, (meth, v, _) in enumerate(items, 1)}
        s = step(f"M13.DEM.SUM.{nid}", f"Demande totale au nœud {nid}", "D = " + " + ".join(sym),
                 sym, lambda **v: float(sum(v.values())), "m3/s", REF, section=SECTION)  # fmt: skip
        steps.append(s)
        values[nid], sources[nid] = float(s.value), "calc"
    method = "+".join(dict.fromkeys(d.method for d in parts))
    cases = {d.case for d in parts}
    return Demands(method=method, case=cases.pop() if len(cases) == 1 else "mixte",
                   values_m3_s=values, sources=sources,
                   notes=[n for d in parts for n in d.notes]), steps  # fmt: skip


def store(
    project: m.Project,
    demands: Demands,
    *,
    by: str = "engine",
    at: str | None = None,
) -> m.Project:
    """Write `demand_m3_s` on the nodes (value, source, note = method / case); every change goes
    to the history. A node outside `demands` keeps its value."""
    nodes = dict(project.nodes)
    entries: list[dict[str, Any]] = []
    for nid in _sorted(demands.values_m3_s):
        if nid not in nodes:
            raise ValueError(f"Nœud {nid} absent du projet")
        n = nodes[nid]
        if FIELD not in m.NODE_PROPS[n.kind]:
            raise ValueError(f"Nœud {n.name} ({n.kind}) : pas de demande possible")
        v = demands.values_m3_s[nid]
        src = demands.sources[nid]
        old = n.props.get(FIELD)
        if old is not None and old.value == v and old.source == src:
            continue
        note = f"demande {demands.method}, cas {demands.case} (m13_reseau.demand)"
        sv = m.Sourced(value=v, unit="m3/s", source=src, note=note)
        nodes[nid] = n.model_copy(update={"props": {**n.props, FIELD: sv}})
        entries.append(m._entry(nid, "set", FIELD, None if old is None else old.value, v, src,
                                by, at))  # fmt: skip
    return project.model_copy(update={"nodes": nodes, "history": m._log(project, entries)})


def display_l_s(demands: Demands, cfg: Mapping[str, Any] | None = None) -> dict[str, float]:
    """Node demands in the display unit of m3/s (L/s), for the screen only."""
    label, factor = _cfg(cfg)["units"]["display"]["m3/s"]
    if label != "L/s":
        raise ValueError(f"Unité d'affichage des débits {label!r} au lieu de 'L/s'")
    return {nid: v * float(factor) for nid, v in demands.values_m3_s.items()}
