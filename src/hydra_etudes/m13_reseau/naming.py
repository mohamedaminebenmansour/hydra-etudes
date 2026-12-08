"""Automatic names in flow order from the source (spec_M13 §2 « Automatic names », step R3).

Names are never typed by hand: `renumber` gives N1… / P1… (prefixes: config/network_design.yaml
`names`) in flow order, deterministically:

1. Roots = supply nodes (`topology.supply_kinds`, in that kind order, then natural id order).
2. Breadth-first search from all roots at once gives each node its hop distance and its parent
   (flow tree; a node reached at the same distance from two parents keeps the first, neighbours
   visited in natural id order). Components without supply start from their lowest id.
3. Depth-first preorder along that tree, the child with the largest downstream subtree first (the
   main line, then its branches), ties by natural id: node i = i-th visited.
4. A pipe takes the rank of its later end (then of its earlier end, then its id): in a tree, pipe
   Pk feeds node N(k+1); a loop-closing pipe comes right after the last of its two nodes.

Custom prefix per zone: a node inside a zone with `name_prefix` "A" is named A1, A2… (numbered in
the same flow order); a pipe whose later end is in that zone is named P + prefix (PA1…). Names
kept by hand or by an import (`name_auto` False) are kept unless `include_kept`; generated names
skip every name already taken, so there is never a duplicate.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau.topology import adjacency, components, inside, natural_key

BY = "renumérotation automatique"


def flow_order(project: m.Project, cfg: Mapping[str, Any] | None = None) -> list[str]:
    """Node ids in flow order (rule of the module docstring, steps 1-3)."""
    c = cfg or load_config("network_design")
    supply = list(c["topology"]["supply_kinds"])
    adj = adjacency(project)
    roots = sorted((n for n in project.nodes.values() if n.kind in supply),
                   key=lambda n: (supply.index(n.kind), natural_key(n.id)))  # fmt: skip
    parent: dict[str, str | None] = {}
    bfs: list[str] = []
    queue: deque[str] = deque()

    def spread() -> None:
        while queue:
            u = queue.popleft()
            bfs.append(u)
            for v, _ in adj[u]:
                if v not in parent:
                    parent[v] = u
                    queue.append(v)

    starts = [r.id for r in roots]
    for r in starts:
        parent[r] = None
        queue.append(r)
    spread()
    for comp in components(project, adj):
        if comp[0] not in parent:  # component without supply: from its lowest id
            parent[comp[0]] = None
            starts.append(comp[0])
            queue.append(comp[0])
            spread()
    children: dict[str, list[str]] = {u: [] for u in bfs}
    size = dict.fromkeys(bfs, 1)
    for u in reversed(bfs):  # parents before children in `bfs`
        pu = parent[u]
        if pu is not None:
            children[pu].append(u)
            size[pu] += size[u]
    order: list[str] = []
    for r in starts:
        stack = [r]
        while stack:
            u = stack.pop()
            order.append(u)
            kids = sorted(children[u], key=lambda v: (-size[v], natural_key(v)))
            stack.extend(reversed(kids))
    return order


def pipe_order(project: m.Project, nodes: list[str]) -> list[str]:
    rank = {nid: i for i, nid in enumerate(nodes)}

    def key(pid: str) -> tuple[Any, ...]:
        p = project.pipes[pid]
        a, b = rank[p.from_node], rank[p.to_node]
        return max(a, b), min(a, b), natural_key(pid)

    return sorted(project.pipes, key=key)


def _zone_prefix(project: m.Project) -> dict[str, str]:
    """node id -> custom prefix of the first zone (natural id order) that contains it."""
    out: dict[str, str] = {}
    zones = [project.zones[z] for z in sorted(project.zones, key=natural_key)
             if project.zones[z].name_prefix]  # fmt: skip
    for nid, n in project.nodes.items():
        for z in zones:
            if inside(n.point.x, n.point.y, z.polygon):
                out[nid] = str(z.name_prefix)
                break
    return out


def new_names(project: m.Project, *, include_kept: bool = False,
              cfg: Mapping[str, Any] | None = None) -> dict[str, str]:  # fmt: skip
    """Stable id -> automatic name in flow order (nodes and pipes); kept names are not listed."""
    c = cfg or load_config("network_design")
    nodes = flow_order(project, c)
    pipes = pipe_order(project, nodes)
    zone = _zone_prefix(project)
    later: dict[str, str] = {}
    rank = {nid: i for i, nid in enumerate(nodes)}
    for pid in pipes:
        p = project.pipes[pid]
        later[pid] = p.from_node if rank[p.from_node] > rank[p.to_node] else p.to_node
    objects = {**project.nodes, **project.pipes}
    kept = {oid for oid, o in objects.items() if not o.name_auto and not include_kept}
    taken = {objects[oid].name for oid in kept}
    counters: dict[str, int] = {}
    out: dict[str, str] = {}

    def give(oid: str, prefix: str) -> None:
        n = counters.get(prefix, 0)
        while True:
            n += 1
            name = f"{prefix}{n}"
            if name not in taken:
                break
        counters[prefix] = n
        taken.add(name)
        out[oid] = name

    for nid in nodes:
        if nid not in kept:
            give(nid, zone.get(nid, c["names"]["node"]))
    for pid in pipes:
        if pid not in kept:
            give(pid, c["names"]["pipe"] + zone.get(later[pid], ""))
    return out


def renumber(project: m.Project, *, include_kept: bool = False, by: str = BY,
             at: str | None = None, cfg: Mapping[str, Any] | None = None) -> m.Project:  # fmt: skip
    """New project with the automatic names in flow order; every changed name is recorded in the
    history. The name counters go past the highest number given (next drawn object: no clash)."""
    c = cfg or load_config("network_design")
    names = new_names(project, include_kept=include_kept, cfg=c)
    nodes, pipes = dict(project.nodes), dict(project.pipes)
    entries = []
    for oid, name in names.items():
        coll = nodes if oid in nodes else pipes
        obj = coll[oid]
        if obj.name != name or not obj.name_auto:
            entries.append(m._entry(oid, "set", "name", obj.name, name, "calc", by, at))
            coll[oid] = obj.model_copy(update={"name": name, "name_auto": True})  # type: ignore[index]
    counters = dict(project.counters)
    for cls, coll in (("node", nodes), ("pipe", pipes)):
        prefix = c["names"][cls]
        nums = [int(o.name[len(prefix):]) for o in coll.values()
                if o.name.startswith(prefix) and o.name[len(prefix):].isdigit()]  # fmt: skip
        counters[f"name_{cls}"] = max([counters.get(f"name_{cls}", 0), *nums])
    return project.model_copy(update={"nodes": nodes, "pipes": pipes, "counters": counters,
                                      "history": m._log(project, entries)})  # fmt: skip


def duplicates(project: m.Project) -> list[str]:
    """Names used by more than one node or pipe (must stay empty)."""
    seen: dict[str, int] = {}
    for o in (*project.nodes.values(), *project.pipes.values()):
        seen[o.name] = seen.get(o.name, 0) + 1
    return sorted((n for n, k in seen.items() if k > 1), key=natural_key)
