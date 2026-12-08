"""Topology and data checks of a network project (spec_M13 §5, step R3), and their auto-fixes.

`check(project)` is pure: it returns a list of `Finding`, each a traced check (CalcStep with a
Check, id `M13.TOPO.<code>.<objects>`) carrying a code, a severity (failure / warning / info, from
config/network_design.yaml `topology.severity`), a French message naming the objects, the stable
ids of the objects, a location (x, y), a fix suggestion and, when possible, an auto-fix action.
A failure blocks the calculation; a warning is to be reviewed; info is shown only.

Checks (thresholds: network_design.yaml `snap` and `topology`):
- disconnected_component: nodes of a component without any supply node (source / reservoir /
  tank) — each component must reach one; isolated_node: a node without any link.
- duplicate_node: two nodes not linked by a pipe within duplicate_node_m (auto-fix: merge).
- dangling_end: two nodes not linked by a pipe within the snap tolerance (not snapped, e.g. a pipe
  end 0.4 m from a node with a 0.5 m tolerance) (auto-fix: merge into the better-connected one).
- node_on_pipe: a node within the snap tolerance of the inside of a pipe it does not end
  (auto-fix: split the pipe at the node).
- duplicate_pipe: two pipes between the same nodes along the same polyline (auto-fix: delete);
  overlapping_pipes: collinear segments of two pipes sharing more than the snap tolerance.
- zero_length_pipe (length used < zero_length_m; auto-fix: merge its two nodes), short_pipe.
- crossing_without_node: two pipes crossing away from their nodes (warning only: may be a bridge).
- missing_elevation (a reservoir with a fixed head needs none), missing_de_pn (DE or PN still the
  DEMO default), elevation_jump (|dz| between consecutive points of known elevation: end nodes
  and interior vertices with an elevation, step R4), demand_at_supply,
  units_mismatch (rule in m13_reseau.units), loop_count (info: independent loops = E - V + C).

Auto-fix functions are pure: they return a new Project (history appended: every fix is recorded)
and the CalcSteps of the values they calculate (new lengths, interpolated elevation).
"""

from __future__ import annotations

import math
import re
from collections import defaultdict, deque
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal, NamedTuple

import numpy as np
from pydantic import BaseModel, ConfigDict

from hydra_etudes.config import load_config
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau import units
from hydra_etudes.trace import CalcStep, make_step
from hydra_etudes.trace import check as make_check

SECTION = "M13 §5"
REF = "spec_M13 §5 ; config/network_design.yaml topology"
BY = "correction automatique"
Severity = Literal["failure", "warning", "info"]
FixKind = Literal["merge_nodes", "split_pipe", "delete_pipe", "delete_node"]
SEVERITY_ORDER = {"failure": 0, "warning": 1, "info": 2}


class FixAction(BaseModel):
    """An auto-fix the screen offers as a button (`apply_fix`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: FixKind
    args: dict[str, str]
    label: str  # French button text


class Finding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    severity: Severity
    message: str
    objects: list[str]  # stable ids
    location: tuple[float, float] | None  # projected x, y [m]
    fix: str  # French fix suggestion
    action: FixAction | None = None
    step: CalcStep


class Fixed(NamedTuple):
    project: m.Project
    steps: list[CalcStep]


# --------------------------------------------------------------------------- #
# Helpers shared with naming
# --------------------------------------------------------------------------- #


def natural_key(text: str) -> tuple[Any, ...]:
    """node-2 before node-10 (deterministic tie-break)."""
    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", text))


def is_device(node: m.Node) -> bool:
    """In-line valve / pump between two nodes (EPANET link): no own position on the network."""
    return node.ends is not None


def adjacency(project: m.Project) -> dict[str, list[tuple[str, str]]]:
    """node id -> [(neighbour id, link id)], pipes and in-line devices (device node linked to its
    two ends), neighbours in natural order."""
    adj: dict[str, list[tuple[str, str]]] = {nid: [] for nid in project.nodes}
    for p in project.pipes.values():
        adj[p.from_node].append((p.to_node, p.id))
        adj[p.to_node].append((p.from_node, p.id))
    for n in project.nodes.values():
        for end in n.ends or ():
            adj[n.id].append((end, n.id))
            adj[end].append((n.id, n.id))
    for links in adj.values():
        links.sort(key=lambda t: (natural_key(t[0]), natural_key(t[1])))
    return adj


def components(project: m.Project,
               adj: Mapping[str, Sequence[tuple[str, str]]]) -> list[list[str]]:  # fmt: skip
    """Connected components, each in natural id order, listed by their first node."""
    seen: set[str] = set()
    out: list[list[str]] = []
    for start in sorted(project.nodes, key=natural_key):
        if start in seen:
            continue
        seen.add(start)
        comp, queue = [start], deque([start])
        while queue:
            for nb, _ in adj[queue.popleft()]:
                if nb not in seen:
                    seen.add(nb)
                    comp.append(nb)
                    queue.append(nb)
        out.append(sorted(comp, key=natural_key))
    return out


def inside(x: float, y: float, polygon: Sequence[m.Point]) -> bool:
    """Point in polygon (ray casting, edges half-open)."""
    ok = False
    n = len(polygon)
    for i in range(n):
        a, b = polygon[i], polygon[(i + 1) % n]
        if (a.y > y) != (b.y > y) and x < a.x + (y - a.y) * (b.x - a.x) / (b.y - a.y):
            ok = not ok
    return ok


def nodes_in_zone(project: m.Project, zone: m.Zone) -> list[str]:
    pts = {nid: n.point for nid, n in project.nodes.items()}
    return [nid for nid in sorted(pts, key=natural_key)
            if inside(pts[nid].x, pts[nid].y, zone.polygon)]  # fmt: skip


def _names(project: m.Project, ids: Sequence[str], limit: int) -> str:
    names = [(project.nodes.get(i) or project.pipes.get(i) or project.zones[i]).name for i in ids]
    return ", ".join(names[:limit]) + (f"… (+{len(names) - limit})" if len(names) > limit else "")


def _dist(a: m.Point, b: m.Point) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def _supply_key(project: m.Project, nid: str, degree: Mapping[str, int],
                supply: Sequence[str]) -> tuple[Any, ...]:  # fmt: skip
    """The node kept by a merge: supply node, then most links, then with elevation, then the
    lowest id."""
    n = project.nodes[nid]
    return (n.kind in supply, degree[nid], "elevation_m" in n.props,
            tuple(-k if isinstance(k, int) else 0 for k in natural_key(nid)))  # fmt: skip


def _keep_drop(project: m.Project, a: str, b: str, degree: Mapping[str, int],
               supply: Sequence[str]) -> tuple[str, str]:  # fmt: skip
    keep, drop = sorted((a, b), key=lambda n: _supply_key(project, n, degree, supply))[::-1]
    return keep, drop


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #


class _Ctx:
    def __init__(self, project: m.Project, cfg: Mapping[str, Any]) -> None:
        self.project = project
        self.cfg = cfg
        t = cfg["topology"]
        self.supply = list(t["supply_kinds"])
        self.dup = float(t["duplicate_node_m"])
        self.snap = float(cfg["snap"]["tolerance_m"])
        self.limit = int(t["max_names_in_message"])
        self.severity = t["severity"]
        self.findings: list[Finding] = []
        self.ids: set[str] = set()

    def add(self, code: str, objects: Sequence[str], message: str, fix: str,
            location: m.Point | tuple[float, float] | None, criterion: str, lhs: float,
            rhs: float, unit: str, sense: Literal["<=", ">=", "<", ">"],
            action: FixAction | None = None, inputs_note: str = "") -> None:  # fmt: skip
        sid = f"M13.TOPO.{code}." + "+".join(objects or ["projet"])
        k, base = 2, sid
        while sid in self.ids:
            sid, k = f"{base}#{k}", k + 1
        self.ids.add(sid)
        step = make_check(sid, message, criterion, lhs, rhs, unit, REF, sense=sense,
                          section=SECTION, note=inputs_note or fix)  # fmt: skip
        loc = (location.x, location.y) if isinstance(location, m.Point) else location
        self.findings.append(Finding(code=code, severity=self.severity[code], message=message,
                                     objects=list(objects), location=loc, fix=fix,
                                     action=action, step=step))  # fmt: skip

    def names(self, ids: Sequence[str]) -> str:
        return _names(self.project, ids, self.limit)


def check(project: m.Project, cfg: Mapping[str, Any] | None = None) -> list[Finding]:
    """Every check of spec_M13 §5 on the project; findings ordered failure, warning, info."""
    c = cfg or load_config("network_design")
    ctx = _Ctx(project, c)
    adj = adjacency(project)
    degree = {nid: len(links) for nid, links in adj.items()}
    _check_components(ctx, adj, degree)
    linked = {frozenset((p.from_node, p.to_node)) for p in project.pipes.values()}
    _check_close_nodes(ctx, degree, linked)
    dup_pipes = _check_pipes(ctx, degree)
    _check_segments(ctx, dup_pipes)
    _check_data(ctx)
    _check_units(ctx)
    n_links = len(project.pipes) + sum(len(n.ends or ()) for n in project.nodes.values())
    n_comp = len(components(project, adj)) if project.nodes else 0
    loops = n_links - len(project.nodes) + n_comp
    kind = "maillé" if loops else "ramifié"
    ctx.add("loop_count", [], f"Réseau {kind} : {loops} boucle(s) indépendante(s) "
            f"({n_links} liaisons, {len(project.nodes)} nœuds, {n_comp} composante(s))",
            "Information : un réseau ramifié est calculé aussi par le solveur arborescent.",
            None, "n_boucles = E - V + C >= 0", loops, 0, "-", ">=")  # fmt: skip
    return sorted(ctx.findings, key=lambda f: SEVERITY_ORDER[f.severity])


def failures(findings: Iterable[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity == "failure"]


def counts(findings: Iterable[Finding]) -> dict[str, int]:
    out = {"failure": 0, "warning": 0, "info": 0}
    for f in findings:
        out[f.severity] += 1
    return out


def _check_components(ctx: _Ctx, adj: Mapping[str, Sequence[tuple[str, str]]],
                      degree: Mapping[str, int]) -> None:  # fmt: skip
    p = ctx.project
    for comp in components(p, adj):
        if any(p.nodes[n].kind in ctx.supply for n in comp):
            continue
        first = p.nodes[comp[0]]
        if len(comp) == 1 and degree[comp[0]] == 0:
            ctx.add("isolated_node", comp, f"Nœud isolé {first.name} : aucune conduite ne le "
                    "relie au réseau", "Relier le nœud par une conduite ou le supprimer.",
                    first.point, "n_liaisons >= 1", 0, 1, "-", ">=",
                    FixAction(kind="delete_node", args={"node": first.id},
                              label=f"Supprimer {first.name}"))  # fmt: skip
            continue
        supplies = ", ".join(ctx.supply)
        ctx.add("disconnected_component", comp,
                f"Partie du réseau non alimentée ({len(comp)} nœuds : {ctx.names(comp)}) : "
                f"aucune source, aucun réservoir ni château d'eau ({supplies}) ne l'atteint",
                "Relier ces nœuds au réseau alimenté par une conduite, ou ajouter une source / "
                "un réservoir dans cette partie.", first.point, "n_alimentations >= 1", 0, 1,
                "-", ">=")  # fmt: skip


def _check_close_nodes(ctx: _Ctx, degree: Mapping[str, int],
                       linked: set[frozenset[str]]) -> None:  # fmt: skip
    """Pairs of nodes within the snap tolerance (grid of cells of that size), not linked."""
    p = ctx.project
    cell = max(ctx.snap, ctx.dup)
    grid: dict[tuple[int, int], list[str]] = defaultdict(list)
    ids = [nid for nid in sorted(p.nodes, key=natural_key) if not is_device(p.nodes[nid])]
    for nid in ids:
        pt = p.nodes[nid].point
        grid[(math.floor(pt.x / cell), math.floor(pt.y / cell))].append(nid)
    order = {nid: i for i, nid in enumerate(ids)}
    for a in ids:
        pa = p.nodes[a].point
        cx, cy = math.floor(pa.x / cell), math.floor(pa.y / cell)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for b in grid.get((cx + i, cy + j), ()):
                    if order[b] <= order[a] or frozenset((a, b)) in linked:
                        continue
                    d = _dist(pa, p.nodes[b].point)
                    if d > cell:
                        continue
                    keep, drop = _keep_drop(p, a, b, degree, ctx.supply)
                    kn, dn = p.nodes[keep], p.nodes[drop]
                    action = FixAction(kind="merge_nodes", args={"keep": keep, "drop": drop},
                                       label=f"Fusionner {dn.name} dans {kn.name}")  # fmt: skip
                    if d <= ctx.dup:
                        ctx.add("duplicate_node", [a, b], f"Nœuds en double {p.nodes[a].name} et "
                                f"{p.nodes[b].name} : {d:.3f} m l'un de l'autre",
                                f"Fusionner {dn.name} dans {kn.name}.", pa, "d > d_double",
                                d, ctx.dup, "m", ">", action)  # fmt: skip
                    else:
                        ctx.add("dangling_end", [drop, keep], f"Extrémité non raccordée : "
                                f"{dn.name} est à {d:.2f} m de {kn.name} (tolérance "
                                f"d'accrochage {ctx.snap:g} m) sans être relié",
                                f"Accrocher {dn.name} sur {kn.name} (fusion des deux nœuds).",
                                dn.point, "d > tol_accrochage", d, ctx.snap, "m", ">",
                                action)  # fmt: skip


def _same_line(a: m.Pipe, b: m.Pipe, tol: float) -> bool:
    va, vb = a.vertices, b.vertices
    if len(va) != len(vb):
        return False
    return (all(_dist(x, y) <= tol for x, y in zip(va, vb, strict=True))
            or all(_dist(x, y) <= tol for x, y in zip(va, vb[::-1], strict=True)))  # fmt: skip


def _check_pipes(ctx: _Ctx, degree: Mapping[str, int]) -> set[frozenset[str]]:
    p, t = ctx.project, ctx.cfg["topology"]
    zero, short = float(t["zero_length_m"]), float(t["short_pipe_m"])
    by_ends: dict[frozenset[str], list[str]] = defaultdict(list)
    dup_pairs: set[frozenset[str]] = set()
    for pid in sorted(p.pipes, key=natural_key):
        pipe = p.pipes[pid]
        by_ends[frozenset((pipe.from_node, pipe.to_node))].append(pid)
        L = pipe.length_m
        a, b = p.nodes[pipe.from_node], p.nodes[pipe.to_node]
        if L < zero:
            keep, drop = _keep_drop(p, a.id, b.id, degree, ctx.supply)
            ctx.add("zero_length_pipe", [pid], f"Conduite {pipe.name} de longueur nulle "
                    f"({L:.3f} m) entre {a.name} et {b.name}",
                    "Supprimer la conduite en fusionnant ses deux nœuds.", a.point,
                    "L >= L_nulle", L, zero, "m", ">=",
                    FixAction(kind="merge_nodes", args={"keep": keep, "drop": drop},
                              label=f"Fusionner {p.nodes[drop].name} dans "
                                    f"{p.nodes[keep].name}"))  # fmt: skip
        elif L < short:
            ctx.add("short_pipe", [pid], f"Conduite {pipe.name} très courte ({L:.2f} m < "
                    f"{short:g} m) entre {a.name} et {b.name}",
                    "Vérifier le tracé (double clic ?) ; fusionner les nœuds si la conduite "
                    "n'existe pas.", a.point, "L >= L_courte", L, short, "m", ">=")  # fmt: skip
    for group in by_ends.values():
        for i, first in enumerate(group):
            for other in group[i + 1 :]:
                if _same_line(p.pipes[first], p.pipes[other], ctx.dup):
                    dup_pairs.add(frozenset((first, other)))
                    q, r = p.pipes[first], p.pipes[other]
                    ctx.add("duplicate_pipe", [first, other], f"Conduites en double {q.name} et "
                            f"{r.name} : mêmes nœuds et même tracé",
                            f"Supprimer {r.name}.", q.vertices[0], "n_doubles <= 0", 1, 0, "-",
                            "<=", FixAction(kind="delete_pipe", args={"pipe": other},
                                            label=f"Supprimer {r.name}"))  # fmt: skip
    return dup_pairs


def _segments(project: m.Project) -> tuple[np.ndarray, list[str]]:
    """Array [x1, y1, x2, y2, pipe index] of every segment, and the pipe ids."""
    pids = sorted(project.pipes, key=natural_key)
    rows: list[tuple[float, float, float, float, int]] = []
    for k, pid in enumerate(pids):
        v = project.pipes[pid].vertices
        rows += [(a.x, a.y, b.x, b.y, k) for a, b in zip(v, v[1:], strict=False)]
    return np.array(rows, dtype=float).reshape(-1, 5), pids


def _check_segments(ctx: _Ctx, dup_pipes: set[frozenset[str]]) -> None:
    """Nodes on a pipe, crossings without node, overlapping pipes (numpy, all segment pairs whose
    boxes meet)."""
    p, tol = ctx.project, ctx.snap
    seg, pids = _segments(p)
    if not len(seg):
        return
    x1, y1, x2, y2, k = seg.T
    k = k.astype(int)
    dx, dy = x2 - x1, y2 - y1
    ln2 = dx * dx + dy * dy
    ends = [(p.pipes[q].from_node, p.pipes[q].to_node) for q in pids]
    end_pts = [(p.nodes[a].point, p.nodes[b].point) for a, b in ends]

    # node within the snap tolerance of the inside of a pipe it does not end
    for nid in sorted(p.nodes, key=natural_key):
        node = p.nodes[nid]
        if is_device(node):
            continue
        px, py = node.point.x, node.point.y
        near = ((np.minimum(x1, x2) - tol <= px) & (px <= np.maximum(x1, x2) + tol)
                & (np.minimum(y1, y2) - tol <= py) & (py <= np.maximum(y1, y2) + tol))  # fmt: skip
        idx = np.nonzero(near)[0]
        if not len(idx):
            continue
        t = np.clip(((px - x1[idx]) * dx[idx] + (py - y1[idx]) * dy[idx])
                    / np.where(ln2[idx] > 0, ln2[idx], 1.0), 0.0, 1.0)  # fmt: skip
        d = np.hypot(x1[idx] + t * dx[idx] - px, y1[idx] + t * dy[idx] - py)
        best: dict[int, float] = {}
        for i, ti, dist in zip(idx, t, d, strict=True):
            q = int(k[i])
            if dist <= tol and nid not in ends[q] and dist < best.get(q, math.inf):
                xq = m.Point(x=float(x1[i] + ti * dx[i]), y=float(y1[i] + ti * dy[i]))
                if min(_dist(xq, e) for e in end_pts[q]) > tol:
                    best[q] = float(dist)
        for q, dist in sorted(best.items()):
            pipe = p.pipes[pids[q]]
            ctx.add("node_on_pipe", [nid, pipe.id], f"Nœud {node.name} posé sur la conduite "
                    f"{pipe.name} ({dist:.2f} m) sans la couper", f"Couper {pipe.name} au "
                    f"nœud {node.name}.", node.point, "d > tol_accrochage", dist, tol, "m", ">",
                    FixAction(kind="split_pipe", args={"pipe": pipe.id, "node": nid},
                              label=f"Couper {pipe.name} en {node.name}"))  # fmt: skip

    # crossings and overlaps (all segment pairs whose boxes meet; one finding per pipe pair, an
    # overlap reported rather than the crossing it implies)
    xmin, xmax = np.minimum(x1, x2), np.maximum(x1, x2)
    ymin, ymax = np.minimum(y1, y2), np.maximum(y1, y2)
    crossings: dict[tuple[int, int], m.Point] = {}
    overlaps: dict[tuple[int, int], tuple[float, m.Point]] = {}
    for i in range(len(seg) - 1):
        j = np.arange(i + 1, len(seg))
        j = j[(k[j] != k[i]) & (xmin[j] <= xmax[i] + tol) & (xmax[j] >= xmin[i] - tol)
              & (ymin[j] <= ymax[i] + tol) & (ymax[j] >= ymin[i] - tol)]  # fmt: skip
        if not len(j) or ln2[i] == 0:
            continue
        rx, ry = dx[i], dy[i]
        sx, sy = dx[j], dy[j]
        qx, qy = x1[j] - x1[i], y1[j] - y1[i]
        den = rx * sy - ry * sx
        lr = math.sqrt(ln2[i])
        para = np.abs(den) <= 1e-9 * lr * np.sqrt(ln2[j])
        safe = np.where(para, 1.0, den)
        t = np.where(para, -1.0, (qx * sy - qy * sx) / safe)
        u = np.where(para, -1.0, (qx * ry - qy * rx) / safe)
        hit = (~para) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
        for jj, tt in zip(j[hit], t[hit], strict=True):
            pair = (min(int(k[i]), int(k[jj])), max(int(k[i]), int(k[jj])))
            if pair in crossings:
                continue
            xp = m.Point(x=float(x1[i] + tt * rx), y=float(y1[i] + tt * ry))
            if any(_dist(xp, e) <= tol for q in pair for e in end_pts[q]):
                continue  # shared node, or a node on a pipe / dangling end (checks above)
            crossings[pair] = xp
        for jj in j[para]:
            pair = (min(int(k[i]), int(k[jj])), max(int(k[i]), int(k[jj])))
            if pair in overlaps or frozenset((pids[pair[0]], pids[pair[1]])) in dup_pipes:
                continue
            if abs((x1[jj] - x1[i]) * ry - (y1[jj] - y1[i]) * rx) / lr > ctx.dup:
                continue  # parallel, not on the same line
            t0 = ((x1[jj] - x1[i]) * rx + (y1[jj] - y1[i]) * ry) / ln2[i]
            t1 = ((x2[jj] - x1[i]) * rx + (y2[jj] - y1[i]) * ry) / ln2[i]
            overlap = float((min(1.0, max(t0, t1)) - max(0.0, min(t0, t1))) * lr)
            if overlap > tol:
                at = max(0.0, min(t0, t1))
                overlaps[pair] = (overlap, m.Point(x=float(x1[i] + at * rx),
                                                   y=float(y1[i] + at * ry)))  # fmt: skip
    for (qa, qb), (overlap, xp) in sorted(overlaps.items()):
        a, b = p.pipes[pids[qa]], p.pipes[pids[qb]]
        ctx.add("overlapping_pipes", [a.id, b.id], f"Les conduites {a.name} et {b.name} se "
                f"superposent sur {overlap:.1f} m", "Supprimer la partie en double ou décaler "
                "le tracé de l'une des conduites.", xp, "L_superposée <= tol_accrochage",
                overlap, tol, "m", "<=")  # fmt: skip
    for (qa, qb), xp in sorted(crossings.items()):
        if (qa, qb) in overlaps:
            continue
        a, b = p.pipes[pids[qa]], p.pipes[pids[qb]]
        ctx.add("crossing_without_node", [a.id, b.id], f"Les conduites {a.name} et {b.name} se "
                f"croisent sans nœud en ({xp.x:.1f} ; {xp.y:.1f})", "Si elles sont raccordées, "
                "couper les deux conduites au croisement ; sinon (passage en pont / en dessous) "
                "ignorer cet avertissement.", xp, "n_croisements <= 0", 1, 0, "-",
                "<=")  # fmt: skip


def profile(project: m.Project, pipe: m.Pipe) -> list[tuple[float, float]]:
    """(chainage [m], elevation [m]) of the points of known elevation along the pipe, in order: its
    two end nodes and the interior vertices with an elevation (`Point.z`, step R4: survey, user or
    DEM). Vertex chainage = geometric chainage x length used / geometric length."""
    xy = _xy(pipe.vertices)
    L_geom = m.polyline_length(xy)
    scale = pipe.length_m / L_geom if L_geom > 0 else 0.0
    out: list[tuple[float, float]] = []
    z0 = project.nodes[pipe.from_node].props.get("elevation_m")
    if z0 is not None:
        out.append((0.0, float(z0.value)))  # type: ignore[arg-type]
    s = 0.0
    for i in range(1, len(pipe.vertices) - 1):
        s += math.hypot(xy[i][0] - xy[i - 1][0], xy[i][1] - xy[i - 1][1])
        zv = pipe.vertices[i].z
        if zv is not None:
            out.append((s * scale, float(zv.value)))  # type: ignore[arg-type]
    z1 = project.nodes[pipe.to_node].props.get("elevation_m")
    if z1 is not None:
        out.append((pipe.length_m, float(z1.value)))  # type: ignore[arg-type]
    return out


def _check_data(ctx: _Ctx) -> None:
    p, t = ctx.project, ctx.cfg["topology"]
    jump = float(t["elevation_jump_m"])
    for nid in sorted(p.nodes, key=natural_key):
        n = p.nodes[nid]
        if is_device(n):
            continue
        fixed_head = n.kind == "reservoir" and "head_m" in n.props
        if "elevation_m" not in n.props and not fixed_head:
            ctx.add("missing_elevation", [nid], f"Cote du terrain manquante au nœud {n.name}",
                    "Saisir la cote (levé) ou l'extraire du modèle numérique de terrain.",
                    n.point, "n_cotes_manquantes <= 0", 1, 0, "-", "<=")  # fmt: skip
        if n.kind in ctx.supply:
            demand = [k for k in n.props if k.startswith("demand")]
            if demand:
                ctx.add("demand_at_supply", [nid], f"Demande au nœud d'alimentation {n.name} "
                        f"({n.kind})", "Déplacer la demande sur un nœud de distribution voisin.",
                        n.point, "n_demandes <= 0", len(demand), 0, "-", "<=")  # fmt: skip
    for pid in sorted(p.pipes, key=natural_key):
        pipe = p.pipes[pid]
        demo = [k for k in ("de_mm", "pn_bar") if getattr(pipe, k).source == "demo"]
        if demo:
            ctx.add("missing_de_pn", [pid], f"Conduite {pipe.name} : DE {pipe.de_mm.value} mm / "
                    f"PN {pipe.pn_bar.value} bar par défaut (valeur DEMO non confirmée)",
                    "Saisir le DE et le PN, ou lancer le dimensionnement automatique.",
                    pipe.vertices[0], "n_valeurs_DEMO <= 0", len(demo), 0, "-", "<=")  # fmt: skip
        prof = profile(p, pipe)
        for (s0, z0), (s1, z1) in zip(prof, prof[1:], strict=False):
            if abs(z1 - z0) > jump:
                a, b = p.nodes[pipe.from_node], p.nodes[pipe.to_node]
                ctx.add("elevation_jump", [pid], f"Saut de cote de {abs(z1 - z0):.1f} m sur "
                        f"{s1 - s0:.1f} m le long de {pipe.name} ({a.name} → {b.name})",
                        "Vérifier les cotes (erreur de saisie, cm au lieu de m ?) ou ajouter "
                        "des points de profil.", pipe.vertices[0], "|Δz| <= Δz_max",
                        abs(z1 - z0), jump, "m", "<=")  # fmt: skip


def _check_units(ctx: _Ctx) -> None:
    p = ctx.project
    for zid in sorted(p.zones, key=natural_key):
        z = p.zones[zid]
        if z.demand_m3_s is None:
            continue
        ids = [n for n in nodes_in_zone(p, z) if "demand_m3_s" in p.nodes[n].props]
        total = sum(float(p.nodes[n].props["demand_m3_s"].value) for n in ids)  # type: ignore[arg-type]
        declared = float(z.demand_m3_s.value)  # type: ignore[arg-type]
        mis = units.flow_mismatch(total, declared, ctx.cfg)
        if mis is None:
            continue
        ctx.add("units_mismatch", [zid, *ids], f"Unités incohérentes dans la zone {z.name} : "
                f"somme des demandes des nœuds ({ctx.names(ids)}) = {mis.ratio:.3g} × demande "
                f"déclarée de la zone : valeurs en {mis.typed_unit} saisies comme des "
                f"{mis.read_unit} ?", f"Ressaisir les demandes avec leur unité "
                f"({mis.typed_unit}) : conversion automatique en m3/s.", z.polygon[0],
                "|Σq / Q_zone - 1| <= tol", abs(mis.ratio - 1.0),
                float(ctx.cfg["topology"]["units_ratio_tol"]), "-", "<=",
                inputs_note=f"rapport {mis.ratio:.4g} ≈ {mis.typed_unit} / {mis.read_unit} = "
                            f"{mis.factor:g}")  # fmt: skip


# --------------------------------------------------------------------------- #
# Auto-fixes (pure: new project + history entries)
# --------------------------------------------------------------------------- #


def _xy(points: Sequence[m.Point]) -> list[tuple[float, float]]:
    return [(q.x, q.y) for q in points]


def _reshape(pipe: m.Pipe, from_node: str, to_node: str, vertices: list[m.Point],
             entries: list[dict[str, Any]], source: m.Source, by: str,
             at: str | None) -> tuple[m.Pipe, CalcStep]:  # fmt: skip
    step = m.length_step(pipe.id, vertices)
    new = pipe.model_copy(update={
        "from_node": from_node, "to_node": to_node, "vertices": vertices,
        "length_geom_m": m.Sourced(value=step.value, unit="m", source="calc", note=step.id),
    })  # fmt: skip
    for f in ("from_node", "to_node"):
        if getattr(pipe, f) != getattr(new, f):
            entries.append(m._entry(pipe.id, "set", f, getattr(pipe, f), getattr(new, f), source,
                                    by, at))  # fmt: skip
    entries.append(m._entry(pipe.id, "set", "vertices", _xy(pipe.vertices), _xy(vertices),
                            source, by, at))  # fmt: skip
    entries.append(m._entry(pipe.id, "set", "length_geom_m", pipe.length_geom_m.value,
                            step.value, "calc", by, at))  # fmt: skip
    return new, step


def merge_nodes(project: m.Project, keep: str, drop: str, *, source: m.Source = "user",
                by: str = BY, at: str | None = None) -> Fixed:  # fmt: skip
    """`drop` merged into `keep`: its pipes end on `keep` (end vertex moved), a pipe between the two
    is deleted, its values missing on `keep` are copied, then `drop` is deleted."""
    if keep == drop or keep not in project.nodes or drop not in project.nodes:
        raise ValueError(f"Fusion impossible de {drop} dans {keep}")
    kn, dn = project.nodes[keep], project.nodes[drop]
    if is_device(kn) or is_device(dn):
        raise ValueError("Une vanne ou une pompe en ligne ne se fusionne pas")
    entries: list[dict[str, Any]] = []
    steps: list[CalcStep] = []
    pipes = dict(project.pipes)
    for pid in sorted(project.pipes, key=natural_key):
        pipe = pipes[pid]
        if drop not in (pipe.from_node, pipe.to_node):
            continue
        f = keep if pipe.from_node == drop else pipe.from_node
        t = keep if pipe.to_node == drop else pipe.to_node
        if f == t:
            del pipes[pid]
            entries.append(m._entry(pid, "delete", "*", f"{pipe.from_node} -> {pipe.to_node}",
                                    None, source, by, at))  # fmt: skip
            continue
        verts = list(pipe.vertices)
        verts[0], verts[-1] = project.nodes[f].point, project.nodes[t].point
        pipes[pid], st = _reshape(pipe, f, t, verts, entries, source, by, at)
        steps.append(st)
    nodes = dict(project.nodes)
    for nid in sorted(project.nodes, key=natural_key):
        n = nodes[nid]
        if n.ends and drop in n.ends:
            new_ends = (keep if n.ends[0] == drop else n.ends[0],
                        keep if n.ends[1] == drop else n.ends[1])  # fmt: skip
            if new_ends[0] == new_ends[1]:
                raise ValueError(f"Fusion impossible : {n.name} relierait {kn.name} à lui-même")
            nodes[nid] = n.model_copy(update={"ends": new_ends})
            entries.append(m._entry(nid, "set", "ends", ";".join(n.ends), ";".join(new_ends),
                                    source, by, at))  # fmt: skip
    extra = {k: sv for k, sv in dn.props.items()
             if k not in kn.props and k in m.NODE_PROPS[kn.kind]}  # fmt: skip
    if extra:
        nodes[keep] = kn.model_copy(update={"props": {**kn.props, **extra}})
        entries += [m._entry(keep, "set", k, None, sv.value, sv.source, by, at)
                    for k, sv in extra.items()]  # fmt: skip
    del nodes[drop]
    entries.append(m._entry(drop, "delete", "*", dn.kind, None, source, by, at))
    new = project.model_copy(update={"nodes": nodes, "pipes": pipes,
                                     "history": m._log(project, entries)})  # fmt: skip
    return Fixed(m.Project.model_validate(new.model_dump()), steps)


def _locate(pipe: m.Pipe, x: float, y: float) -> tuple[int, float, float]:
    """Nearest point of the polyline: (segment index, chainage [m], distance [m])."""
    best = (0, 0.0, math.inf)
    s0 = 0.0
    for i, (a, b) in enumerate(zip(pipe.vertices, pipe.vertices[1:], strict=False)):
        dx, dy = b.x - a.x, b.y - a.y
        L = math.hypot(dx, dy)
        t = 0.0 if L == 0 else min(1.0, max(0.0, ((x - a.x) * dx + (y - a.y) * dy) / (L * L)))
        d = math.hypot(a.x + t * dx - x, a.y + t * dy - y)
        if d < best[2]:
            best = (i, s0 + t * L, d)
        s0 += L
    return best


def _clean(points: list[m.Point], tol: float) -> list[m.Point]:
    """Consecutive points closer than `tol` removed; the two ends kept."""
    out = [points[0]]
    for q in points[1:-1]:
        if _dist(q, out[-1]) > tol:
            out.append(q)
    while len(out) > 1 and _dist(out[-1], points[-1]) <= tol:
        out.pop()
    return [*out, points[-1]]


def split_pipe(project: m.Project, pipe_id: str, xy: tuple[float, float] | None = None, *,
               node: str | None = None, source: m.Source = "user", by: str = BY,
               at: str | None = None, cfg: Mapping[str, Any] | None = None) -> Fixed:  # fmt: skip
    """Pipe cut at the point of its polyline nearest to `xy` (a new junction, elevation
    interpolated along the pipe when both ends have one) or at an existing `node` (the pipe is
    bent to it). The pipe keeps its id up to the cut; a new pipe (same section) follows."""
    c = cfg or load_config("network_design")
    tol = float(c["topology"]["duplicate_node_m"])
    if pipe_id not in project.pipes:
        raise ValueError(f"Conduite {pipe_id} absente du projet")
    pipe = project.pipes[pipe_id]
    if node is not None:
        if node not in project.nodes or node in (pipe.from_node, pipe.to_node):
            raise ValueError(f"Nœud {node} : coupure de {pipe.name} impossible")
        xy = (project.nodes[node].point.x, project.nodes[node].point.y)
    if xy is None:
        raise ValueError("Donner le point de coupure ou le nœud")
    seg, s, _ = _locate(pipe, *xy)
    L = m.polyline_length(_xy(pipe.vertices))
    if s <= tol or L - s <= tol:
        raise ValueError(f"Point de coupure à l'extrémité de {pipe.name}")
    steps: list[CalcStep] = []
    if node is None:
        props: dict[str, m.Value | m.Sourced] = {}
        za = project.nodes[pipe.from_node].props.get("elevation_m")
        zb = project.nodes[pipe.to_node].props.get("elevation_m")
        a = pipe.vertices[seg]
        b = pipe.vertices[seg + 1]
        t = (s - m.polyline_length(_xy(pipe.vertices[: seg + 1]))) / max(_dist(a, b), 1e-12)
        cut_xy = (a.x + t * (b.x - a.x), a.y + t * (b.y - a.y))
        if za is not None and zb is not None:
            st = make_step(f"M13.TOPO.split.{pipe_id}.z", "Cote interpolée au point de coupure",
                           "z = z_A + (z_B - z_A) * s / L",
                           {"z_A": za.value, "z_B": zb.value, "s": s, "L": L},  # type: ignore[dict-item]
                           float(za.value) + (float(zb.value) - float(za.value)) * s / L,  # type: ignore[arg-type]
                           "m", REF, section=SECTION)  # fmt: skip
            steps.append(st)
            note = f"{st.id} (à confirmer : levé ou MNT)"
            props["elevation_m"] = m.Sourced(value=st.value, unit="m", source="calc", note=note)
        project, node, _ = m.add_node(project, "junction", xy=cut_xy, props=props,
                                      source=source, by=by, at=at, cfg=c)  # fmt: skip
    cut = project.nodes[node].point
    first = _clean([*pipe.vertices[: seg + 1], cut], tol)
    second = _clean([cut, *pipe.vertices[seg + 1 :]], tol)
    entries: list[dict[str, Any]] = []
    head, st1 = _reshape(pipe, pipe.from_node, node, first, entries, source, by, at)
    counters, new_id, new_name = m._next(project, "pipe", c)
    st2 = m.length_step(new_id, second)
    study: tuple[m.Sourced | None, m.Sourced | None] = (None, None)
    if pipe.length_study_m is not None:
        Ls = float(pipe.length_study_m.value)  # type: ignore[arg-type]
        r = s / L
        note = f"longueur d'étude {Ls:g} m répartie au prorata de la coupure ({r:.4f})"
        study = (m.Sourced(value=Ls * r, unit="m", source="calc", note=note),
                 m.Sourced(value=Ls * (1 - r), unit="m", source="calc", note=note))  # fmt: skip
        head = head.model_copy(update={"length_study_m": study[0]})
        entries.append(m._entry(pipe_id, "set", "length_study_m", Ls, Ls * r, "calc", by, at))
    tail = pipe.model_copy(update={
        "id": new_id, "name": new_name, "name_auto": True, "from_node": node,
        "to_node": pipe.to_node, "vertices": second, "length_study_m": study[1],
        "length_geom_m": m.Sourced(value=st2.value, unit="m", source="calc", note=st2.id),
    })  # fmt: skip
    entries.append(m._entry(new_id, "create", "*", None, f"{node} -> {pipe.to_node}", source, by,
                            at))  # fmt: skip
    for key in m.PIPE_UNITS:
        sv = getattr(tail, key)
        if sv is not None:
            entries.append(m._entry(new_id, "set", key, None, sv.value, sv.source, by, at))
    new = project.model_copy(update={
        "pipes": {**project.pipes, pipe_id: head, new_id: tail}, "counters": counters,
        "history": m._log(project, entries),
    })  # fmt: skip
    return Fixed(m.Project.model_validate(new.model_dump()), [*steps, st1, st2])


def delete_pipe(project: m.Project, pipe_id: str, *, source: m.Source = "user", by: str = BY,
                at: str | None = None) -> Fixed:  # fmt: skip
    if pipe_id not in project.pipes:
        raise ValueError(f"Conduite {pipe_id} absente du projet")
    p = project.pipes[pipe_id]
    pipes = {k: v for k, v in project.pipes.items() if k != pipe_id}
    entry = m._entry(pipe_id, "delete", "*", f"{p.from_node} -> {p.to_node}", None, source, by,
                     at)  # fmt: skip
    return Fixed(project.model_copy(update={"pipes": pipes,
                                            "history": m._log(project, [entry])}), [])  # fmt: skip


def delete_node(project: m.Project, node_id: str, *, source: m.Source = "user", by: str = BY,
                at: str | None = None) -> Fixed:  # fmt: skip
    if node_id not in project.nodes:
        raise ValueError(f"Nœud {node_id} absent du projet")
    used = [p.name for p in project.pipes.values() if node_id in (p.from_node, p.to_node)]
    used += [n.name for n in project.nodes.values() if node_id in (n.ends or ())]
    if used:
        raise ValueError(f"Nœud {project.nodes[node_id].name} relié à {', '.join(used)} : "
                         "suppression refusée")  # fmt: skip
    nodes = {k: v for k, v in project.nodes.items() if k != node_id}
    entry = m._entry(node_id, "delete", "*", project.nodes[node_id].kind, None, source, by, at)
    return Fixed(project.model_copy(update={"nodes": nodes,
                                            "history": m._log(project, [entry])}), [])  # fmt: skip


def apply_fix(project: m.Project, action: FixAction, *, by: str = BY, at: str | None = None,
              cfg: Mapping[str, Any] | None = None) -> Fixed:  # fmt: skip
    """The auto-fix of a finding (button of the screen)."""
    a = action.args
    if action.kind == "merge_nodes":
        return merge_nodes(project, a["keep"], a["drop"], by=by, at=at)
    if action.kind == "split_pipe":
        return split_pipe(project, a["pipe"], node=a.get("node"), by=by, at=at, cfg=cfg)
    if action.kind == "delete_pipe":
        return delete_pipe(project, a["pipe"], by=by, at=at)
    return delete_node(project, a["node"], by=by, at=at)


# --------------------------------------------------------------------------- #
# ref_09 topology_checks: small synthetic networks built in code (no private data)
# --------------------------------------------------------------------------- #

X0, Y0 = 500000.0, 400000.0  # EPSG 22391, metres


def demo_network(*, loop: bool = True) -> m.Project:
    """Clean network: reservoir R (head 120 m) -> A -> B -> C, and C -> A closing one loop;
    elevations given, DE 110 PN 10 PE100 typed by the user, pipes 100 m long."""
    p = m.new_project("ref_09 topology (synthétique)")
    p, r, _ = m.add_node(p, "reservoir", xy=(X0, Y0), props={"elevation_m": 100.0, "head_m": 120.0})
    ids = [r]
    for dx, dy, z in ((100.0, 0.0, 90.0), (200.0, 0.0, 85.0), (200.0, 100.0, 88.0)):
        p, nid, _ = m.add_node(p, "junction", xy=(X0 + dx, Y0 + dy),
                               props={"elevation_m": z, "demand_m3_s": 0.001})  # fmt: skip
        ids.append(nid)
    pairs = list(zip(ids, ids[1:], strict=False)) + ([(ids[3], ids[1])] if loop else [])
    for a, b in pairs:
        p, _, _ = m.add_pipe(p, a, b, de_mm=110, pn_bar=10, material="PE100")
    return p


def _codes(findings: Iterable[Finding]) -> list[str]:
    return [f.code for f in findings if f.severity != "info"]


def reference_cases() -> dict[str, str | None]:
    """ref_09 topology_checks items: None = the expected finding (and only it) is produced."""
    out: dict[str, str | None] = {}
    base = demo_network()
    names = {n.name: nid for nid, n in base.nodes.items()}

    # island: two junctions linked together, not to the reservoir -> 1 failure naming them
    p, a, _ = m.add_node(base, "junction", xy=(X0 + 500, Y0), props={"elevation_m": 80.0})
    p, b, _ = m.add_node(p, "junction", xy=(X0 + 600, Y0), props={"elevation_m": 80.0})
    p, _, _ = m.add_pipe(p, a, b, de_mm=110, pn_bar=10, material="PE100")
    f = check(p)
    fail = failures(f)
    out["disconnected_component_found"] = None if (
        _codes(f) == ["disconnected_component"] and len(fail) == 1
        and all(p.nodes[n].name in fail[0].message for n in (a, b)) and fail[0].objects == [a, b]
    ) else f"{[(x.code, x.message) for x in f]}"  # fmt: skip

    # dangling end: C -> F, then F -> E whose end E is 0.4 m from B (snap tolerance 0.5 m)
    bxy = base.nodes[names["N3"]].point
    p, fn, _ = m.add_node(base, "junction", xy=(X0 + 300, Y0 + 100), props={"elevation_m": 87.0})
    p, e, _ = m.add_node(p, "junction", xy=(bxy.x + 0.4, bxy.y), props={"elevation_m": 85.0})
    p, _, _ = m.add_pipe(p, names["N4"], fn, de_mm=110, pn_bar=10, material="PE100")
    p, _, _ = m.add_pipe(p, fn, e, de_mm=110, pn_bar=10, material="PE100")
    f = check(p)
    dang = [x for x in f if x.code == "dangling_end"]
    reason = None
    if _codes(f) != ["dangling_end"] or dang[0].severity != "warning" or dang[0].action is None:
        reason = f"{[(x.code, x.message) for x in f]}"
    else:
        fixed = apply_fix(p, dang[0].action).project
        ok = (e not in fixed.nodes and _codes(check(fixed)) == []
              and any(c.target == e and c.action == "delete" for c in fixed.history))  # fmt: skip
        reason = None if ok else f"correction : {_codes(check(fixed))}"
    out["dangling_end_found"] = reason

    # duplicate nodes: a junction 5 mm from A, linked to C (not to A)
    axy = base.nodes[names["N2"]].point
    p, d, _ = m.add_node(base, "junction", xy=(axy.x + 0.005, axy.y), props={"elevation_m": 90.0})
    p, _, _ = m.add_pipe(p, names["N4"], d, de_mm=110, pn_bar=10, material="PE100")
    f = check(p)
    out["duplicate_nodes_found"] = (
        None
        if _codes(f) == ["duplicate_node"] and set(f[0].objects) == {d, names["N2"]}
        else f"{[(x.code, x.message) for x in f]}"
    )

    # zero-length pipe: a junction at the same point as C, linked to C
    cxy = base.nodes[names["N4"]].point
    p, z, _ = m.add_node(base, "junction", xy=(cxy.x, cxy.y), props={"elevation_m": 88.0})
    p, zp, _ = m.add_pipe(p, names["N4"], z, de_mm=110, pn_bar=10, material="PE100")
    f = check(p)
    out["zero_length_pipe_found"] = (
        None
        if _codes(f) == ["zero_length_pipe"] and f[0].objects == [zp]
        else f"{[(x.code, x.message) for x in f]}"
    )

    # missing elevation: a junction drawn without elevation
    p, w, _ = m.add_node(base, "junction", xy=(X0 + 300, Y0))
    p, _, _ = m.add_pipe(p, names["N3"], w, de_mm=110, pn_bar=10, material="PE100")
    f = check(p)
    out["missing_elevation_found"] = (
        None
        if _codes(f) == ["missing_elevation"]
        and f[0].objects == [w]
        and p.nodes[w].name in f[0].message
        else f"{[(x.code, x.message) for x in f]}"
    )

    # clean network: no failure, no warning; info: 1 loop
    f = check(base)
    info = [x for x in f if x.code == "loop_count"]
    out["clean_network_passes"] = (
        None
        if not _codes(f) and len(info) == 1 and "1 boucle" in info[0].message
        else f"{[(x.code, x.message) for x in f]}"
    )
    return out
