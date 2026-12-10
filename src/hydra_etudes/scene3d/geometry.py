"""Extent of the parts of a scene (bounds, callout anchors, glTF). Drawing only."""

from __future__ import annotations

import math
from collections.abc import Iterable

from hydra_etudes.m12_reservoir.scene.model import Part, Vec


def _vertical(a: Vec, b: Vec) -> bool:
    return abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9


def _around(points: Iterable[Vec], rx: float, rz: float) -> tuple[Vec, Vec]:
    pts = list(points)
    lo = (min(p[0] for p in pts) - rx, min(p[1] for p in pts) - rx, min(p[2] for p in pts) - rz)
    hi = (max(p[0] for p in pts) + rx, max(p[1] for p in pts) + rx, max(p[2] for p in pts) + rz)
    return lo, hi


def dome_base_radius(part: Part) -> float:
    """Radius of the circle a spherical cap of radius R and rise f stands on."""
    r, f = part.radius or 0.0, part.height or 0.0
    return math.sqrt(max(r * r - (r - f) ** 2, 0.0))


def extent(part: Part) -> tuple[Vec, Vec]:
    """Axis-aligned box around a part (exact for vertical solids, safe otherwise)."""
    s = part.shape
    if s == "box":
        lo = part.min
        return lo, (lo[0] + part.size[0], lo[1] + part.size[1], lo[2] + part.size[2])
    if s in ("cylinder", "tube", "hoops", "verticals"):
        r = part.radius or 0.0
        return _around((part.start, part.end), r, 0.0 if _vertical(part.start, part.end) else r)
    if s == "beam":
        w, h = part.width or 0.0, part.height or 0.0
        return _around((part.start, part.end), max(w, h) / 2, h / 2)
    if s == "dome":
        a = dome_base_radius(part)
        x, y, z = part.start
        return (x - a, y - a, z), (x + a, y + a, z + (part.height or 0) + (part.width or 0))
    if s == "mesh":
        return _around((part.start,), part.radius or 0.0, (part.diameter or 0.0) / 2)
    if s == "bars":
        o, al, ac = part.origin, part.along, part.across
        pts = [
            o,
            tuple(o[i] + al[i] for i in range(3)),
            tuple(o[i] + ac[i] for i in range(3)),
            tuple(o[i] + al[i] + ac[i] for i in range(3)),
        ]
        return _around(pts, 0.0, 0.0)
    return _around(part.points or [(0.0, 0.0, 0.0)], part.radius or 0.0, part.radius or 0.0)


def scene_bounds(parts: Iterable[Part]) -> tuple[Vec, Vec]:
    boxes = [extent(p) for p in parts]
    lo = tuple(min(b[0][i] for b in boxes) for i in range(3))
    hi = tuple(max(b[1][i] for b in boxes) for i in range(3))
    return lo, hi  # type: ignore[return-value]
