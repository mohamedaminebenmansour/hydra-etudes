"""Layout of the network scheme of the Studio (spec_M11 §4, view « Réseau – Schéma"): display only.

Tree drawn from the reservoir (left) to the ends (right):
- x = distance along the pipes from the reservoir, as a share 0..1 of the drawing width; each pipe
  takes at least `min_share` of the width (short pipes stay readable), the others are proportional
  to their length with one common scale, chosen so that the farthest end is at x = 1;
- row = one horizontal line per chain: the first child of a node (the one leading to the farthest
  end) stays on its row, the other children start new rows below, after the rows of the subtree
  drawn before them. Each subtree then has its own block of rows: no two boxes share a place.

No engineering value: nothing here feeds a calculation or a check.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel

from hydra_etudes.m11_etude_aep.network import Node, Pipe, orient

BISECTION_STEPS = 60  # scale of the widths found to 1e-18 of its start interval


class NodeSlot(BaseModel):
    x: float  # 0 (reservoir) .. 1 (farthest end)
    row: int  # 0 = row of the reservoir
    distance_m: float  # length of pipe from the reservoir
    parent: str | None  # upstream node in the tree (None = reservoir)
    pipe: str | None  # pipe from the parent


def tree_layout(
    nodes: Sequence[Node], pipes: Sequence[Pipe], reservoir: str, min_share: float
) -> dict[str, NodeSlot]:
    """Place of each node. Raises ValueError (French) if the network is not a tree (orient)."""
    order = orient(nodes, pipes, reservoir)
    children: dict[str, list[tuple[str, float, str]]] = {n.id: [] for n in nodes}
    parent: dict[str, tuple[str, str]] = {}
    for p, up, down in order:
        children[up].append((down, p.length_m, p.id))
        parent[down] = (up, p.id)
    distance = {reservoir: 0.0}
    for p, up, down in order:  # breadth-first: the parent is known first
        distance[down] = distance[up] + p.length_m

    reach: dict[str, float] = {}  # farthest distance below each node
    for _, _, down in reversed(order):
        reach[down] = max([reach[c] for c, _, _ in children[down]], default=distance[down])
    reach[reservoir] = max([reach[c] for c, _, _ in children[reservoir]], default=0.0)
    for kids in children.values():  # main line first, then the shorter branches; stable for ties
        kids.sort(key=lambda c: -reach[c[0]])

    depth = {reservoir: 0}
    for _, up, down in order:
        depth[down] = depth[up] + 1
    share = min(min_share, 1.0 / max(max(depth.values()), 1))

    def width(scale: float) -> dict[str, float]:
        x = {reservoir: 0.0}
        for p, up, down in order:
            x[down] = x[up] + max(p.length_m * scale, share)
        return x

    lo, hi = 0.0, 1.0 / min((p.length_m for p in pipes if p.length_m > 0), default=1.0)
    if max(width(lo).values()) >= 1.0:  # every pipe at its minimum fills the width already
        hi = lo
    for _ in range(BISECTION_STEPS):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if max(width(mid).values()) < 1.0 else (lo, mid)
    x = width(hi)
    top = max(x.values()) or 1.0

    # depth-first, without recursion: a sibling is taken from the stack once the subtree of the
    # sibling before it is placed, so `free` is then below that whole subtree
    row: dict[str, int] = {}
    free = 0  # next unused row
    # (node, row of its parent if it is the first child, else None)
    stack: list[tuple[str, int | None]] = [(reservoir, 0)]
    while stack:
        node, r = stack.pop()
        row[node] = free if r is None else r
        free = max(free, row[node] + 1)
        kids = [(c, row[node] if i == 0 else None) for i, (c, _, _) in enumerate(children[node])]
        stack += reversed(kids)
    return {
        n.id: NodeSlot(
            x=x[n.id] / top,
            row=row[n.id],
            distance_m=distance[n.id],
            parent=parent.get(n.id, (None, None))[0],
            pipe=parent.get(n.id, (None, None))[1],
        )
        for n in nodes
    }
