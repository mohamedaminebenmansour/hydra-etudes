"""Map editor operations (spec_M13 §2, step R9). Pure functions: each returns a new Project.

- `draw_pipe`: a polyline drawn on the map becomes a pipe. Each end is an existing node (given, or
  the nearest one within `snap.tolerance_m`), or a point on an existing pipe (that pipe is split
  there and the new junction ends the drawn pipe: `snap.split_on_pipe`), or a new junction
  (automatic node, automatic name N<k>). Interior vertices are kept as drawn.
- `place_node`: a node object (standpipe, reservoir, valve ...) placed on the map; on a pipe within
  the tolerance, the pipe is split at it.
- `move_node`: the node and the ends of its pipes move; the geometric lengths are calculated again
  (step M13.PIPE.<id>.L_geom).
- `delete_object`: a pipe, or a node with the pipes that end on it.
- `set_field`: one value typed in the editor, in the unit shown (m13_reseau.units.to_si).
- `affine_fit` / `apply_affine`: georeferencing of a scanned plan from 2 to 4 control points
  (image pixel -> projected x, y): 2 points = similarity (scale, rotation, translation; image rows
  go down while y goes up), 3 points = exact affine, 4 points = least-squares affine with the RMS
  residual checked against `plan.residual_warn_m`.

Screen snapping in pixels is done by the page (it sends the node or pipe it snapped to); the
tolerance in metres is applied here. Every change is in the project history.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

import numpy as np

from hydra_etudes.config import load_config
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau import topology, units
from hydra_etudes.trace import CalcStep, check, make_step

SECTION = "M13 §2"
REF = "spec_M13 §2 ; config/network_design.yaml snap, plan"
BY = "éditeur carte"
XY = tuple[float, float]


class Edited(NamedTuple):
    """Result of an editor operation."""

    project: m.Project
    ids: list[str]  # objects created or changed (the drawn pipe first)
    steps: list[CalcStep]
    notes: list[str]  # French: what was snapped, split, created


def _cfg(cfg: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return cfg or load_config("network_design")


# --------------------------------------------------------------------------- #
# Points and snapping
# --------------------------------------------------------------------------- #


def point_xy(project: m.Project, spec: Mapping[str, Any]) -> XY:
    """{"xy": [x, y]} (projected metres) or {"lonlat": [lon, lat]} (WGS 84) -> projected x, y."""
    if "xy" in spec and spec["xy"] is not None:
        x, y = spec["xy"]
        return float(x), float(y)
    if "lonlat" in spec and spec["lonlat"] is not None:
        (p,) = m.make_points(project, lonlat=[tuple(float(v) for v in spec["lonlat"])])  # type: ignore[list-item]
        return p.x, p.y
    raise ValueError("Point sans coordonnées (xy ou lonlat attendu)")


def nearest_node(project: m.Project, xy: XY, tol_m: float) -> str | None:
    """Node of the drawing (not an in-line device) nearest to xy, if within tol_m [m]."""
    best: tuple[float, str] | None = None
    for nid, n in project.nodes.items():
        if topology.is_device(n):
            continue
        d = math.hypot(n.point.x - xy[0], n.point.y - xy[1])
        if d <= tol_m and (best is None or (d, topology.natural_key(nid)) < (best[0], topology.natural_key(best[1]))):
            best = (d, nid)
    return None if best is None else best[1]


def nearest_pipe(project: m.Project, xy: XY, tol_m: float | None) -> tuple[str, float] | None:
    """(pipe id, distance [m]) of the pipe whose polyline passes nearest to xy; None when farther
    than tol_m (tol_m None = no limit)."""
    best: tuple[float, str] | None = None
    for pid in sorted(project.pipes, key=topology.natural_key):
        _, _, d = topology._locate(project.pipes[pid], *xy)
        if (tol_m is None or d <= tol_m) and (best is None or d < best[0]):
            best = (d, pid)
    return None if best is None else (best[1], best[0])


def _end(project: m.Project, spec: Mapping[str, Any], tol_m: float, split_on_pipe: bool,
         notes: list[str], steps: list[CalcStep], at: str | None,
         cfg: Mapping[str, Any]) -> tuple[m.Project, str]:  # fmt: skip
    """Node id of one end of a drawn pipe (created, snapped or obtained by splitting a pipe)."""
    if spec.get("node"):
        nid = str(spec["node"])
        if nid not in project.nodes:
            raise ValueError(f"Nœud {nid} absent du projet")
        notes.append(f"extrémité accrochée au nœud {project.nodes[nid].name}")
        return project, nid
    xy = point_xy(project, spec)
    nid = nearest_node(project, xy, tol_m)
    if nid is not None:
        notes.append(f"extrémité accrochée au nœud {project.nodes[nid].name} (à moins de "
                     f"{tol_m:g} m)")  # fmt: skip
        return project, nid
    if split_on_pipe:
        # a pipe chosen on screen (pixels) is cut at the nearest point of the nearest pipe
        hit = nearest_pipe(project, xy, None if spec.get("pipe") else tol_m)
        if hit is not None:
            pid = hit[0]
            name = project.pipes[pid].name
            try:
                fx = topology.split_pipe(project, pid, xy, by=BY, at=at, cfg=cfg)
            except ValueError:  # at the end of that pipe: its end node is the snap
                p = project.pipes[pid]
                ends = [p.from_node, p.to_node]
                nid = min(ends, key=lambda k: math.hypot(project.nodes[k].point.x - xy[0],
                                                         project.nodes[k].point.y - xy[1]))  # fmt: skip
                notes.append(f"extrémité accrochée au nœud {project.nodes[nid].name}")
                return project, nid
            new = next(k for k in fx.project.nodes if k not in project.nodes)
            steps += fx.steps
            notes.append(f"{name} coupée : nouveau nœud {fx.project.nodes[new].name}")
            return fx.project, new
    added = m.add_node(project, "junction", xy=xy, source="user", by=BY, at=at, cfg=cfg)
    notes.append(f"nœud créé : {added.project.nodes[added.id].name}")
    return added.project, added.id


def draw_pipe(
    project: m.Project,
    points: Sequence[Mapping[str, Any]],
    *,
    material: str | None = None,
    de_mm: float | None = None,
    pn_bar: float | None = None,
    at: str | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> Edited:
    """Pipe along `points` (at least 2): ends snapped / split / created (module text), interior
    vertices as drawn. Material, DE, PN not given = DEMO defaults of the config (source demo)."""
    c = _cfg(cfg)
    if len(points) < 2:
        raise ValueError("Une conduite se dessine avec au moins 2 points")
    tol = float(c["snap"]["tolerance_m"])
    split = bool(c["snap"]["split_on_pipe"])
    notes: list[str] = []
    steps: list[CalcStep] = []
    p, a = _end(project, points[0], tol, split, notes, steps, at, c)
    p, b = _end(p, points[-1], tol, split, notes, steps, at, c)
    if a == b:
        raise ValueError("Les deux extrémités tombent sur le même nœud : conduite refusée")
    middle = [point_xy(p, q) for q in points[1:-1]]
    added = m.add_pipe(p, a, b, vertices_xy=middle or None, material=material, de_mm=de_mm,
                       pn_bar=pn_bar, source="user", by=BY, at=at, cfg=c)  # fmt: skip
    notes.insert(0, f"conduite {added.project.pipes[added.id].name} dessinée")
    created = [k for k in added.project.nodes if k not in project.nodes]
    return Edited(added.project, [added.id, *created], steps + added.steps, notes)


def place_node(
    project: m.Project,
    kind: str,
    point: Mapping[str, Any],
    *,
    props: Mapping[str, Any] | None = None,
    at: str | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> Edited:
    """Node object at a point; on a pipe (within the tolerance, or the pipe chosen on screen) the
    pipe is split at the node."""
    c = _cfg(cfg)
    xy = point_xy(project, point)
    added = m.add_node(project, kind, xy=xy, props=props, source="user", by=BY, at=at, cfg=c)  # type: ignore[arg-type]
    p, nid = added.project, added.id
    notes = [f"nœud {p.nodes[nid].name} placé ({kind})"]
    steps: list[CalcStep] = []
    if c["snap"]["split_on_pipe"]:
        hit = nearest_pipe(project, xy, None if point.get("pipe") else float(c["snap"]["tolerance_m"]))
        if hit is not None:
            name = p.pipes[hit[0]].name
            try:
                fx = topology.split_pipe(p, hit[0], node=nid, by=BY, at=at, cfg=c)
                p, steps = fx.project, fx.steps
                notes.append(f"{name} coupée au nœud {p.nodes[nid].name}")
            except ValueError as exc:
                notes.append(str(exc))
    return Edited(p, [nid], steps, notes)


def move_node(project: m.Project, node_id: str, point: Mapping[str, Any], *,
              at: str | None = None) -> Edited:  # fmt: skip
    """Node moved; the end vertex of each of its pipes follows, lengths calculated again."""
    if node_id not in project.nodes:
        raise ValueError(f"Nœud {node_id} absent du projet")
    xy = point_xy(project, point)
    node = project.nodes[node_id]
    (pt,) = m.make_points(project, xy=[xy])
    entries = [m._entry(node_id, "set", "point", f"{node.point.x:.3f};{node.point.y:.3f}",
                        f"{xy[0]:.3f};{xy[1]:.3f}", "user", BY, at)]  # fmt: skip
    nodes = {**project.nodes, node_id: node.model_copy(update={"point": pt})}
    pipes = dict(project.pipes)
    steps: list[CalcStep] = []
    changed = [node_id]
    for pid in sorted(project.pipes, key=topology.natural_key):
        pipe = pipes[pid]
        if node_id not in (pipe.from_node, pipe.to_node):
            continue
        verts = list(pipe.vertices)
        if pipe.from_node == node_id:
            verts[0] = pt
        if pipe.to_node == node_id:
            verts[-1] = pt
        pipes[pid], st = topology._reshape(pipe, pipe.from_node, pipe.to_node, verts, entries,
                                           "user", BY, at)  # fmt: skip
        steps.append(st)
        changed.append(pid)
    new = project.model_copy(update={"nodes": nodes, "pipes": pipes,
                                     "history": m._log(project, entries)})  # fmt: skip
    return Edited(m.Project.model_validate(new.model_dump()), changed, steps,
                  [f"{node.name} déplacé ; {len(changed) - 1} longueur(s) recalculée(s)"])


def split_at(project: m.Project, pipe_id: str, point: Mapping[str, Any], *,
             at: str | None = None, cfg: Mapping[str, Any] | None = None) -> Edited:  # fmt: skip
    """Pipe cut at the point of its polyline nearest to `point` (new junction)."""
    xy = point_xy(project, point)
    name = project.pipes[pipe_id].name if pipe_id in project.pipes else pipe_id
    fx = topology.split_pipe(project, pipe_id, xy, by=BY, at=at, cfg=cfg)
    created = [k for k in (*fx.project.nodes, *fx.project.pipes)
               if k not in project.nodes and k not in project.pipes]  # fmt: skip
    return Edited(fx.project, created, fx.steps, [f"{name} coupée en deux"])


def delete_object(project: m.Project, target: str, *, at: str | None = None) -> Edited:
    """A pipe, or a node and every pipe that ends on it (an in-line device using it refuses)."""
    if target in project.pipes:
        name = project.pipes[target].name
        return Edited(topology.delete_pipe(project, target, by=BY, at=at).project, [target], [],
                      [f"{name} supprimée"])  # fmt: skip
    if target not in project.nodes:
        raise ValueError(f"Objet {target} absent du projet")
    p = project
    gone = []
    for pid in sorted(project.pipes, key=topology.natural_key):
        pipe = project.pipes[pid]
        if target in (pipe.from_node, pipe.to_node):
            p = topology.delete_pipe(p, pid, by=BY, at=at).project
            gone.append(pipe.name)
    name = project.nodes[target].name
    p = topology.delete_node(p, target, by=BY, at=at).project
    extra = f" et {', '.join(gone)}" if gone else ""
    return Edited(p, [target], [], [f"{name}{extra} supprimé(s)"])


def set_field(project: m.Project, target: str, field: str, value: Any, unit: str | None = None,
              *, at: str | None = None) -> Edited:  # fmt: skip
    """One value typed in the editor. DE / PN / material go through the catalogue
    (set_pipe_section); a number typed with its unit is converted to SI (units.to_si)."""
    steps: list[CalcStep] = []
    if target in project.pipes and field in ("de_mm", "pn_bar", "material"):
        pipe = project.pipes[target]
        de = float(value) if field == "de_mm" else float(pipe.de_mm.value)  # type: ignore[arg-type]
        pn = float(value) if field == "pn_bar" else float(pipe.pn_bar.value)  # type: ignore[arg-type]
        mat = str(value) if field == "material" else None
        added = m.set_pipe_section(project, target, de_mm=de, pn_bar=pn, material=mat, by=BY, at=at)
        return Edited(added.project, [target], added.steps, [f"{pipe.name} : {field} = {value}"])
    if isinstance(value, int | float) and not isinstance(value, bool) and unit:
        value = units.to_si(float(value), unit, field)
    p = m.set_value(project, target, field, value, source="user", by=BY, at=at)
    return Edited(p, [target], steps, [f"{target} : {field} modifié"])


# --------------------------------------------------------------------------- #
# Scanned plan: affine transform from control points
# --------------------------------------------------------------------------- #


class Affine(NamedTuple):
    """x = a u + b v + c ; y = d u + e v + f (u, v: image pixel, v downwards; x, y: metres)."""

    matrix: tuple[tuple[float, float, float], tuple[float, float, float]]
    kind: str  # similarity | affine | least_squares
    residuals_m: list[float]  # distance between each control point and its transform
    rms_m: float
    scale_m_per_px: float  # sqrt(|a e - b d|)
    steps: list[CalcStep]


def apply_affine(matrix: Sequence[Sequence[float]], uv: Sequence[float]) -> XY:
    (a, b, c), (d, e, f) = matrix
    u, v = float(uv[0]), float(uv[1])
    return a * u + b * v + c, d * u + e * v + f


def affine_fit(pixels: Sequence[Sequence[float]], ground: Sequence[Sequence[float]],
               cfg: Mapping[str, Any] | None = None) -> Affine:  # fmt: skip
    """Transform image pixel -> projected x, y from 2 to 4 control points (module text)."""
    c = _cfg(cfg)["plan"]
    n = len(pixels)
    if n != len(ground):
        raise ValueError("Autant de points du plan que de points sur la carte")
    if not int(c["min_points"]) <= n <= int(c["max_points"]):
        raise ValueError(f"Points de calage : {c['min_points']} à {c['max_points']} "
                         f"(reçus : {n})")  # fmt: skip
    uv = np.array(pixels, dtype=float)
    xy = np.array(ground, dtype=float)
    if n == 2:
        # x = s cos(t) u + s sin(t) v + c ; y = s sin(t) u - s cos(t) v + f (v down, y up)
        rows = []
        rhs = []
        for (u, v), (x, y) in zip(uv, xy, strict=True):
            rows += [[u, v, 1.0, 0.0], [-v, u, 0.0, 1.0]]
            rhs += [x, y]
        sol = np.linalg.solve(np.array(rows), np.array(rhs))
        p, q, cx, cy = (float(t) for t in sol)
        matrix = ((p, q, cx), (q, -p, cy))
        kind = "similarity"
    else:
        # centred coordinates (projected values are large): same solution, better conditioned
        u0, g0 = uv.mean(axis=0), xy.mean(axis=0)
        A = np.column_stack([uv - u0, np.ones(n)])
        if np.linalg.matrix_rank(A) < 3:
            raise ValueError("Points de calage alignés : choisir des points non alignés")
        rows_out = []
        for k in (0, 1):
            s, *_ = np.linalg.lstsq(A, xy[:, k] - g0[k], rcond=None)
            a_, b_, c_ = (float(t) for t in s)
            rows_out.append((a_, b_, float(g0[k] + c_ - a_ * u0[0] - b_ * u0[1])))
        matrix = (rows_out[0], rows_out[1])  # type: ignore[assignment]
        kind = "affine" if n == 3 else "least_squares"
    det = matrix[0][0] * matrix[1][1] - matrix[0][1] * matrix[1][0]
    if abs(det) < 1e-18:
        raise ValueError("Points de calage confondus : transformation impossible")
    res = [math.hypot(*(np.array(apply_affine(matrix, q)) - g)) for q, g in zip(uv, xy, strict=True)]
    rms = math.sqrt(sum(r * r for r in res) / n)
    scale = math.sqrt(abs(det))
    steps = [
        make_step("M13.PLAN.scale", "Échelle du plan scanné", "s = sqrt(|a e - b d|)",
                  {"a": matrix[0][0], "b": matrix[0][1], "d": matrix[1][0], "e": matrix[1][1]},
                  scale, "m/px", REF, section=SECTION,
                  note=f"{n} points de calage ({kind})"),
        check("M13.PLAN.rms", "Écart des points de calage", "RMS <= RMS_max", rms,
              float(c["residual_warn_m"]), "m", REF, lhs_symbol="RMS", rhs_symbol="RMS_max",
              section=SECTION, note="RMS = sqrt(Σ r_i² / n), r_i = |T(u_i, v_i) - (x_i, y_i)|"),
    ]  # fmt: skip
    return Affine(matrix, kind, res, rms, scale, steps)  # type: ignore[arg-type]
