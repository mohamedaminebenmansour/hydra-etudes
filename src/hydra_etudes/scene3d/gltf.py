"""glTF 2.0 binary (.glb) of a scene: one node per part, solids as triangles, bars as lines.

For other software (Blender, BIM viewers, three.js). Axes: glTF is Y up, so a scene point
(x, y, z) is written (x, z, -y); 1 unit = 1 m. Each node carries the part label, group and
source steps in `extras`. Flat colours from config/scene3d.yaml `colors`. Drawing only.
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import numpy as np

from hydra_etudes.config import load_config
from hydra_etudes.m12_reservoir.scene.model import Part, Scene, Vec

Tris = tuple[list[Vec], list[tuple[int, int, int]]]


# --------------------------------------------------------------------------- basis helpers
def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _norm(a: Vec) -> Vec:
    n = math.sqrt(sum(c * c for c in a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _basis(axis: Vec) -> tuple[Vec, Vec]:
    """Two unit vectors normal to `axis` (the first horizontal when possible)."""
    u = _norm(axis)
    ref = (0.0, 0.0, 1.0) if abs(u[2]) < 0.99 else (1.0, 0.0, 0.0)
    a = _norm(_cross(u, ref))
    return a, _cross(u, a)


def _at(o: Vec, a: Vec, b: Vec, ka: float, kb: float, u: Vec = (0, 0, 0), ku: float = 0) -> Vec:
    return tuple(o[i] + ka * a[i] + kb * b[i] + ku * u[i] for i in range(3))  # type: ignore[return-value]


# --------------------------------------------------------------------------- solids
def box(lo: Vec, size: Vec) -> Tris:
    x0, y0, z0 = lo
    x1, y1, z1 = x0 + size[0], y0 + size[1], z0 + size[2]
    v = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return v, [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]


def ring_solid(start: Vec, end: Vec, r_out: float, r_in: float, n: int) -> Tris:
    """Cylinder (r_in = 0) or tube between `start` and `end`."""
    axis = _sub(end, start)
    a, b = _basis(axis)
    v: list[Vec] = []
    for k in range(n):
        t = 2 * math.pi * k / n
        c, s = math.cos(t), math.sin(t)
        for r in (r_out, r_in):
            v.append(_at(start, a, b, r * c, r * s))
            v.append(_at(end, a, b, r * c, r * s))
    tris: list[tuple[int, int, int]] = []

    def idx(k: int, outer: bool, top: bool) -> int:
        return 4 * (k % n) + (0 if outer else 2) + (1 if top else 0)

    for k in range(n):
        for outer in (True, False):
            if not outer and r_in <= 0:
                continue
            p, q = idx(k, outer, False), idx(k + 1, outer, False)
            pt, qt = idx(k, outer, True), idx(k + 1, outer, True)
            tris += [(p, q, qt), (p, qt, pt)] if outer else [(p, qt, q), (p, pt, qt)]
        for top in (False, True):  # caps (annulus, or a fan from the axis when r_in = 0)
            o1, o2 = idx(k, True, top), idx(k + 1, True, top)
            i1, i2 = idx(k, False, top), idx(k + 1, False, top)
            quad = [(o1, o2, i2), (o1, i2, i1)]
            tris += quad if top else [(x, z, y) for x, y, z in quad]
    return v, tris


def beam(start: Vec, end: Vec, width: float, height: float) -> Tris:
    u = _norm(_sub(end, start))
    ref = (0.0, 0.0, 1.0) if abs(u[2]) < 0.99 else (1.0, 0.0, 0.0)
    w = _norm(_cross(u, ref))
    h = _cross(w, u)
    length = math.dist(start, end)
    corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    v = [
        _at(start, w, h, cw * width / 2, ch * height / 2, u, t)
        for t in (0.0, length)
        for cw, ch in corners
    ]
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return v, [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]


def dome(base: Vec, r_sphere: float, rise: float, n: int) -> Tris:
    centre = (base[0], base[1], base[2] + rise - r_sphere)
    t_max = math.acos(max(-1.0, min(1.0, (r_sphere - rise) / r_sphere)))
    rows = max(4, n // 6)
    v: list[Vec] = [(centre[0], centre[1], centre[2] + r_sphere)]
    for i in range(1, rows + 1):
        t = t_max * i / rows
        for k in range(n):
            p = 2 * math.pi * k / n
            v.append(
                (
                    centre[0] + r_sphere * math.sin(t) * math.cos(p),
                    centre[1] + r_sphere * math.sin(t) * math.sin(p),
                    centre[2] + r_sphere * math.cos(t),
                )
            )
    tris: list[tuple[int, int, int]] = []
    for k in range(n):
        tris.append((0, 1 + k, 1 + (k + 1) % n))
    for i in range(rows - 1):
        r0, r1 = 1 + i * n, 1 + (i + 1) * n
        for k in range(n):
            a, b = r0 + k, r0 + (k + 1) % n
            c, d = r1 + k, r1 + (k + 1) % n
            tris += [(a, c, d), (a, d, b)]
    return v, tris


# --------------------------------------------------------------------------- lines
def circle(centre: Vec, a: Vec, b: Vec, r: float, n: int) -> list[tuple[Vec, Vec]]:
    pts = [
        _at(centre, a, b, r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n))
        for k in range(n)
    ]
    return [(pts[k], pts[(k + 1) % n]) for k in range(n)]


def part_lines(p: Part, n: int) -> list[tuple[Vec, Vec]]:
    """Segments of a bars, hoops, verticals, mesh or polyline part (same rules as the viewer)."""
    if p.shape == "bars":
        return [(s, tuple(s[i] + p.along[i] for i in range(3))) for s in p.bar_starts()]  # type: ignore[misc]
    if p.shape in ("hoops", "verticals"):
        axis = _sub(p.end, p.start)
        length = math.dist(p.start, p.end)
        u = _norm(axis)
        a, b = _basis(axis)
        if p.shape == "hoops":
            k = int(length / p.spacing + 1e-9) + 1
            out = []
            for i in range(k):
                c = _at(p.start, a, b, 0, 0, u, min(i * p.spacing, length))
                out += circle(c, a, b, p.radius, n)
            return out
        m = max(int(2 * math.pi * p.radius / p.spacing), 3)
        out = []
        for i in range(m):
            t = 2 * math.pi * i / m
            s = _at(p.start, a, b, p.radius * math.cos(t), p.radius * math.sin(t))
            out.append((s, _at(s, a, b, 0, 0, u, length)))
        return out
    if p.shape == "mesh":
        x0, y0, z = p.start
        r, s = p.radius, p.spacing
        out = []
        k = int(r / s)
        for i in range(-k, k + 1):
            off = i * s
            half = math.sqrt(max(r * r - off * off, 0.0))
            out.append(((x0 + off, y0 - half, z), (x0 + off, y0 + half, z)))
            out.append(((x0 - half, y0 + off, z), (x0 + half, y0 + off, z)))
        return out
    pts = p.points or []
    return [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]


def part_solid(p: Part, n: int) -> Tris | None:
    if p.shape == "box":
        return box(p.min, p.size)
    if p.shape == "cylinder":
        return ring_solid(p.start, p.end, p.radius, 0.0, n)
    if p.shape == "tube":
        return ring_solid(p.start, p.end, p.radius, p.inner_radius or 0.0, n)
    if p.shape == "beam":
        return beam(p.start, p.end, p.width, p.height)
    if p.shape == "dome":
        return dome(p.start, p.radius, p.height, n)
    return None


# --------------------------------------------------------------------------- writer
def _y_up(points: list[Vec]) -> np.ndarray:
    a = np.asarray(points, dtype=np.float32).reshape(-1, 3)
    return np.stack([a[:, 0], a[:, 2], -a[:, 1]], axis=1).astype(np.float32)


def write_glb(scene: Scene, path: Path) -> Path:
    c = load_config("scene3d")
    n = int(c["layout"]["segments"])
    colors = c["colors"]
    blob = bytearray()
    views: list[dict] = []
    accessors: list[dict] = []
    meshes: list[dict] = []
    nodes: list[dict] = []
    mat_index: dict[str, int] = {}
    materials: list[dict] = []

    def material(key: str) -> int:
        if key not in mat_index:
            r, g, b, a = colors.get(key, colors["default"])
            m = {
                "name": key,
                "doubleSided": True,
                "pbrMetallicRoughness": {
                    "baseColorFactor": [r, g, b, a],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 1.0,
                },
            }
            if a < 1:
                m["alphaMode"] = "BLEND"
            mat_index[key] = len(materials)
            materials.append(m)
        return mat_index[key]

    def add_view(data: bytes, target: int) -> int:
        while len(blob) % 4:
            blob.append(0)
        views.append(
            {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), "target": target}
        )
        blob.extend(data)
        return len(views) - 1

    def add_positions(pos: np.ndarray) -> int:
        v = add_view(pos.tobytes(), 34962)
        accessors.append(
            {
                "bufferView": v,
                "componentType": 5126,
                "count": len(pos),
                "type": "VEC3",
                "min": pos.min(axis=0).tolist(),
                "max": pos.max(axis=0).tolist(),
            }
        )
        return len(accessors) - 1

    def add_indices(idx: np.ndarray) -> int:
        v = add_view(idx.astype(np.uint32).tobytes(), 34963)
        accessors.append(
            {"bufferView": v, "componentType": 5125, "count": int(idx.size), "type": "SCALAR"}
        )
        return len(accessors) - 1

    for p in scene.parts:
        solid = part_solid(p, n)
        if solid is not None:
            verts, tris = solid
            prim = {
                "attributes": {"POSITION": add_positions(_y_up(verts))},
                "indices": add_indices(np.asarray(tris).ravel()),
                "mode": 4,
            }
        else:
            segs = part_lines(p, n)
            if not segs:
                continue
            pts = [q for s in segs for q in s]
            prim = {
                "attributes": {"POSITION": add_positions(_y_up(pts))},
                "indices": add_indices(np.arange(len(pts))),
                "mode": 1,
            }
        prim["material"] = material(p.material)
        meshes.append({"name": p.id, "primitives": [prim]})
        nodes.append(
            {
                "name": p.label,
                "mesh": len(meshes) - 1,
                "extras": {"id": p.id, "group": p.group, "sources": p.sources},
            }
        )
    gltf = {
        "asset": {"version": "2.0", "generator": "hydra-etudes scene3d (PROTOTYPE)"},
        "scene": 0,
        "scenes": [
            {
                "name": scene.title,
                "nodes": list(range(len(nodes))),
                "extras": {"prototype": scene.prototype},
            }
        ],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    js = json.dumps(gltf, ensure_ascii=False).encode("utf-8")
    js += b" " * (-len(js) % 4)
    while len(blob) % 4:
        blob.append(0)
    total = 12 + 8 + len(js) + 8 + len(blob)
    out = struct.pack("<III", 0x46546C67, 2, total)
    out += struct.pack("<II", len(js), 0x4E4F534A) + js
    out += struct.pack("<II", len(blob), 0x004E4942) + bytes(blob)
    path.write_bytes(out)
    return path
