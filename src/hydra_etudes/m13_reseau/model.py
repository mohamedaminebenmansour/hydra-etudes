"""Data model of a network drawn on the map (spec_M13 §1), one JSON file per project.

- Every object has a stable id (`node-1`, never changed, never shown) and an automatic name
  (`N1`, shown; renumbered later in flow order). Prefixes: config/network_design.yaml.
- Every value is `Sourced`: value + SI unit + source (user / survey / dem / import / demo / calc).
- Every change is appended to `Project.history` (sequence number, target, field, old, new, source,
  who, and an optional time given by the caller: the functions stay pure and deterministic).
- Functions never modify their input: they return a new Project (and the CalcSteps of the values
  they calculate: geometric length, internal diameter of the catalogue via m10_reseau.pipes).
- Coordinates: each point keeps (x, y) in the projected CRS of the project and (lon, lat) WGS 84,
  transformed by m10_reseau.geo (pyproj, same datum operation both ways). A project without CRS
  (`crs_epsg` None, e.g. an imported EPANET file) keeps plane coordinates only.
- Units: SI. DE (mm) and PN (bar) are the trade designation of a pipe, as in m10_reseau.pipes.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, model_validator

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import geo, pipes
from hydra_etudes.trace import CalcStep, make_step

SECTION = "M13 §1"
REF = "spec_M13 §1 ; config/network_design.yaml"
FORMAT = "hydra-m13-reseau"
FORMAT_VERSION = 1

Source = Literal["user", "survey", "dem", "import", "demo", "calc"]
NodeKind = Literal[
    "junction", "reservoir", "tank", "source", "standpipe", "connection", "bc", "valve", "pump",
    "air_valve", "drain",
]  # fmt: skip
PipeStatus = Literal["open", "closed", "cv"]
Value = bool | int | float | str | list[tuple[float, float]]
XY = tuple[float, float]

VALVE_TYPES = ("PRV", "PSV", "PBV", "FCV", "TCV", "GPV", "isolation", "check")
DEVICE_KINDS = ("valve", "pump")  # may be in-line devices between two nodes (`Node.ends`)
PIPE_STATUSES = ("open", "closed", "cv")

# Properties of each node type: key -> SI unit. `elevation_m` = ground level of the node.
_LEVEL = {"elevation_m": "m"}
NODE_PROPS: dict[str, dict[str, str]] = {
    "junction": {**_LEVEL, "demand_m3_s": "m3/s"},
    "reservoir": {**_LEVEL, "head_m": "m"},  # fixed head
    "tank": {**_LEVEL, "init_level_m": "m", "min_level_m": "m", "max_level_m": "m",
             "diameter_m": "m", "volume_m3": "m3"},  # levels above the elevation
    "source": {**_LEVEL, "static_level_m": "m", "dynamic_level_m": "m", "yield_m3_s": "m3/s"},
    "standpipe": {**_LEVEL, "demand_m3_s": "m3/s"},  # borne fontaine
    "connection": {**_LEVEL, "demand_m3_s": "m3/s"},  # branchement
    "bc": {**_LEVEL, "overflow_level_m": "m", "volume_m3": "m3"},  # brise-charge
    "valve": {**_LEVEL, "valve_type": "-", "diameter_m": "m", "pressure_setting_kpa": "kPa",
              "flow_setting_m3_s": "m3/s", "loss_coefficient": "-"},
    "pump": {**_LEVEL, "power_w": "W", "head_curve": "m3/s ; m"},  # curve = [(Q, H), ...]
    "air_valve": {**_LEVEL, "diameter_m": "m"},  # ventouse
    "drain": {**_LEVEL, "diameter_m": "m"},  # vidange
}  # fmt: skip
PIPE_UNITS = {
    "material": "-", "de_mm": "mm", "pn_bar": "bar", "di_m": "m", "roughness_m": "m",
    "hw_c": "-", "status": "-", "length_geom_m": "m", "length_study_m": "m",
}  # fmt: skip
# Pipe values changed only through `set_pipe_section` (they set the catalogue diameter) or never
# (the geometric length follows the drawing).
_PIPE_SECTION = ("material", "de_mm", "pn_bar")
_PIPE_COMPUTED = ("length_geom_m",)
ZONE_UNITS = {"population": "hab", "demand_m3_s": "m3/s"}


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class Sourced(BaseModel):
    """One value, its SI unit and where it comes from."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: Value
    unit: str
    source: Source
    note: str = ""


class Point(BaseModel):
    """A point: projected (x, y) [m] and WGS 84 (lon, lat) [deg]; lon / lat None without CRS.

    `z`: ground elevation of an interior pipe vertex with its source (m13_reseau.elevation, step
    R4); None on node points and pipe ends (a node's elevation is `props["elevation_m"]`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    x: float
    y: float
    lon: float | None = None
    lat: float | None = None
    z: Sourced | None = None


class Change(BaseModel):
    """One entry of the append-only history."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seq: int
    target: str  # stable id of the object
    action: Literal["create", "set", "delete"]
    field: str  # "*" for a creation
    old: Value | None = None
    new: Value | None = None
    source: Source
    by: str  # who or what made the change (user, import, dem, engine ...)
    at: str | None = None  # time given by the caller (ISO text), None if not given


class Node(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    name_auto: bool = True
    kind: NodeKind
    point: Point
    props: dict[str, Sourced] = {}
    # in-line device (valve, pump) between these two nodes (EPANET link, e.g. an INP import);
    # None = a node of the drawing
    ends: tuple[str, str] | None = None

    @model_validator(mode="after")
    def _known_props(self) -> Node:
        for key, sv in self.props.items():
            _check_node_prop(self.kind, key, sv)
        if self.ends is not None:
            if self.kind not in DEVICE_KINDS:
                raise ValueError(f"Nœud {self.id} : seule une vanne ou une pompe relie deux "
                                 "nœuds")  # fmt: skip
            if self.ends[0] == self.ends[1] or self.id in self.ends:
                raise ValueError(f"Nœud {self.id} : extrémités {self.ends} invalides")
        return self


class Pipe(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    name_auto: bool = True
    from_node: str
    to_node: str
    vertices: list[Point]  # first = from_node, last = to_node
    material: Sourced
    de_mm: Sourced
    pn_bar: Sourced
    di_m: Sourced
    roughness_m: Sourced  # Darcy-Weisbach (Colebrook) roughness
    hw_c: Sourced  # Hazen-Williams coefficient
    status: Sourced
    length_geom_m: Sourced  # along the polyline, in the projected CRS
    length_study_m: Sourced | None = None  # given by the study: overrides the geometric length

    @model_validator(mode="after")
    def _valid(self) -> Pipe:
        if len(self.vertices) < 2:
            raise ValueError(f"Conduite {self.id} : au moins 2 sommets")
        if self.status.value not in PIPE_STATUSES:
            raise ValueError(f"Conduite {self.id} : état {self.status.value!r} inconnu")
        return self

    @property
    def length_is_study(self) -> bool:
        """True when the study length overrides the geometric one (flag shown with the length)."""
        return self.length_study_m is not None

    @property
    def length_m(self) -> float:
        """Length used by the calculations: study length if given, else geometric length."""
        chosen = self.length_study_m if self.length_study_m is not None else self.length_geom_m
        return float(chosen.value)  # type: ignore[arg-type]


class Zone(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    name_auto: bool = True
    polygon: list[Point]
    name_prefix: str | None = None  # custom prefix of the node names of this zone
    population: Sourced | None = None
    demand_m3_s: Sourced | None = None

    @model_validator(mode="after")
    def _valid(self) -> Zone:
        if len(self.polygon) < 3:
            raise ValueError(f"Zone {self.id} : au moins 3 sommets")
        return self


class Project(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    format: Literal["hydra-m13-reseau"] = FORMAT
    format_version: int = FORMAT_VERSION
    name: str
    crs_epsg: int | None  # None = plane coordinates without geography
    units: Literal["SI"] = "SI"
    rules: dict[str, float | int]  # copy of network_design.yaml `design` at creation
    nodes: dict[str, Node] = {}
    pipes: dict[str, Pipe] = {}
    zones: dict[str, Zone] = {}
    counters: dict[str, int] = {}  # last id / name number per object class
    history: list[Change] = []
    # EPANET data the map model does not hold (options, patterns, curves, controls, per-element
    # extras such as demand patterns or minor losses), kept by an INP import for the export
    epanet: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _links(self) -> Project:
        for p in self.pipes.values():
            for end in (p.from_node, p.to_node):
                if end not in self.nodes:
                    raise ValueError(f"Conduite {p.id} : nœud {end} absent du projet")
        for n in self.nodes.values():
            for end in n.ends or ():
                if end not in self.nodes:
                    raise ValueError(f"Nœud {n.id} : nœud {end} absent du projet")
        ids = [*self.nodes, *self.pipes, *self.zones]
        if len(ids) != len(set(ids)):
            raise ValueError("Identifiants en double dans le projet")
        return self


class Added(NamedTuple):
    """Result of a change: the new project, the id concerned and the steps calculated."""

    project: Project
    id: str
    steps: list[CalcStep]


# --------------------------------------------------------------------------- #
# Pure calculations
# --------------------------------------------------------------------------- #


def polyline_length(xy: Sequence[XY]) -> float:
    """L = sum of sqrt(dx^2 + dy^2) over the segments [m] (plane coordinates)."""
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(xy, xy[1:], strict=False))


def length_step(pipe_id: str, vertices: Sequence[Point]) -> CalcStep:
    xy = [(p.x, p.y) for p in vertices]
    return make_step(
        f"M13.PIPE.{pipe_id}.L_geom",
        "Longueur géométrique de la conduite (plan projeté)",
        "L_geom = Σ sqrt((x_i+1 - x_i)^2 + (y_i+1 - y_i)^2)",
        {"n_segments": len(xy) - 1},
        polyline_length(xy),
        "m",
        REF,
        section=SECTION,
    )


def unique_steps(steps: Iterable[CalcStep]) -> list[CalcStep]:
    """Steps without repeated ids (the catalogue steps are shared by the pipes of one section)."""
    seen: dict[str, CalcStep] = {}
    for s in steps:
        seen.setdefault(s.id, s)
    return list(seen.values())


# --------------------------------------------------------------------------- #
# Project and coordinates
# --------------------------------------------------------------------------- #


def _cfg(cfg: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return cfg or load_config("network_design")


def new_project(
    name: str,
    crs_epsg: int | None = None,
    *,
    local: bool = False,
    cfg: Mapping[str, Any] | None = None,
) -> Project:
    """Empty project. CRS = the given one, else the default of the config; `local` = no CRS."""
    c = _cfg(cfg)
    epsg = None if local else (crs_epsg if crs_epsg is not None else c["crs"]["default_epsg"])
    if epsg is not None and epsg not in c["crs"]["allowed"]:
        known = ", ".join(str(e) for e in c["crs"]["allowed"])
        raise ValueError(f"Système EPSG:{epsg} non accepté (systèmes acceptés : {known})")
    counters = {k: 0 for k in c["ids"]} | {f"name_{k}": 0 for k in c["names"]}
    return Project(name=name, crs_epsg=epsg, rules=dict(c["design"]), counters=counters)


def make_points(
    project: Project,
    *,
    lonlat: Sequence[XY] | None = None,
    xy: Sequence[XY] | None = None,
) -> list[Point]:
    """Points from WGS 84 (lon, lat) or projected (x, y): both are kept."""
    if (lonlat is None) == (xy is None):
        raise ValueError("Donner soit des coordonnées WGS 84 (lon, lat), soit des x, y projetés")
    epsg = project.crs_epsg
    if lonlat is not None:
        if epsg is None:
            raise ValueError("Projet sans système de coordonnées : donner des x, y")
        return [
            Point(x=x, y=y, lon=lo, lat=la)
            for (lo, la), (x, y) in zip(lonlat, geo.from_wgs84(lonlat, epsg), strict=True)
        ]
    assert xy is not None
    if epsg is None:
        return [Point(x=x, y=y) for x, y in xy]
    return [Point(x=x, y=y, lon=lo, lat=la)
            for (x, y), (lo, la) in zip(xy, geo.to_wgs84(xy, epsg), strict=True)]  # fmt: skip


# --------------------------------------------------------------------------- #
# Changes (each returns a new Project)
# --------------------------------------------------------------------------- #


def _check_node_prop(kind: str, key: str, sv: Sourced) -> None:
    schema = NODE_PROPS[kind]
    if key not in schema:
        raise ValueError(f"Propriété {key!r} inconnue pour un nœud {kind} ({', '.join(schema)})")
    if sv.unit != schema[key]:
        raise ValueError(f"Unité de {key} : {sv.unit!r} au lieu de {schema[key]!r}")
    v = sv.value
    if key == "valve_type":
        if v not in VALVE_TYPES:
            raise ValueError(f"Type de vanne {v!r} inconnu ({', '.join(VALVE_TYPES)})")
    elif key == "head_curve":
        if not isinstance(v, list) or not v:
            raise ValueError("Courbe de la pompe : liste de couples (Q m3/s, H m)")
    elif isinstance(v, bool) or not isinstance(v, int | float):
        raise ValueError(f"Valeur de {key} : nombre attendu, reçu {v!r}")


def _log(project: Project, entries: list[dict[str, Any]]) -> list[Change]:
    """History with the new entries appended (sequence numbers continue)."""
    out = list(project.history)
    for args in entries:
        out.append(Change(seq=len(out) + 1, **args))
    return out


def _next(project: Project, cls: str, cfg: Mapping[str, Any]) -> tuple[dict[str, int], str, str]:
    counters = dict(project.counters)
    taken = {*project.nodes, *project.pipes, *project.zones}
    n = counters.get(cls, 0)
    while True:
        n += 1
        new_id = f"{cfg['ids'][cls]}{n}"
        if new_id not in taken:
            break
    counters[cls] = n
    counters[f"name_{cls}"] = counters.get(f"name_{cls}", 0) + 1
    return counters, new_id, f"{cfg['names'][cls]}{counters[f'name_{cls}']}"


def _entry(target: str, action: str, field: str, old: Any, new: Any, source: Source, by: str,
           at: str | None) -> dict[str, Any]:  # fmt: skip
    return {"target": target, "action": action, "field": field, "old": old, "new": new,
            "source": source, "by": by, "at": at}  # fmt: skip


def _identity(project: Project, cls: str, id: str | None, name: str | None,
              cfg: Mapping[str, Any]) -> tuple[dict[str, int], str, str, bool]:  # fmt: skip
    counters, auto_id, auto_name = _next(project, cls, cfg)
    if id is not None:
        if id in {*project.nodes, *project.pipes, *project.zones}:
            raise ValueError(f"Identifiant {id} déjà utilisé")
        auto_id = id
    return counters, auto_id, name if name is not None else auto_name, name is None


def add_node(
    project: Project,
    kind: NodeKind,
    *,
    lonlat: XY | None = None,
    xy: XY | None = None,
    props: Mapping[str, Value | Sourced] | None = None,
    source: Source = "user",
    by: str = "user",
    at: str | None = None,
    id: str | None = None,
    name: str | None = None,
    ends: tuple[str, str] | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> Added:
    """New node; `id` / `name` given only by an import (else automatic). `ends` = the two nodes
    of an in-line valve or pump (EPANET link)."""
    c = _cfg(cfg)
    if kind not in NODE_PROPS:
        raise ValueError(f"Type de nœud {kind!r} inconnu ({', '.join(NODE_PROPS)})")
    (point,) = make_points(project, lonlat=None if lonlat is None else [lonlat],
                           xy=None if xy is None else [xy])  # fmt: skip
    counters, nid, nname, auto = _identity(project, "node", id, name, c)
    sv = {k: _sourced(NODE_PROPS[kind], k, v, source) for k, v in (props or {}).items()}
    for end in ends or ():
        if end not in project.nodes:
            raise ValueError(f"Nœud {end} absent du projet")
    node = Node(id=nid, name=nname, name_auto=auto, kind=kind, point=point, props=sv, ends=ends)
    entries = [_entry(nid, "create", "*", None, kind, source, by, at)]
    entries += [_entry(nid, "set", k, None, s.value, s.source, by, at) for k, s in sv.items()]
    new = project.model_copy(update={
        "nodes": {**project.nodes, nid: node}, "counters": counters,
        "history": _log(project, entries),
    })  # fmt: skip
    return Added(new, nid, [])


def _sourced(schema: Mapping[str, str], key: str, v: Value | Sourced, source: Source) -> Sourced:
    if key not in schema:
        raise ValueError(f"Propriété {key!r} inconnue ({', '.join(schema)})")
    if isinstance(v, Sourced):
        return v.model_copy(update={"unit": schema[key]})
    return Sourced(value=v, unit=schema[key], source=source)


def _section(
    de_mm: float, pn_bar: float, material: str, source: Source, di_m: float | None,
    roughness_m: float | None, hw_c: float | None,
) -> tuple[dict[str, Sourced], list[CalcStep]]:  # fmt: skip
    """Material, DE, PN, Di, roughness, C of a pipe; Di from the catalogue unless given."""
    pcfg = load_config("pipes")
    steps: list[CalcStep] = []
    mat = pcfg["materials"].get(material)
    out = {
        "material": Sourced(value=material, unit="-", source=source),
        "de_mm": Sourced(value=de_mm, unit="mm", source=source),
        "pn_bar": Sourced(value=pn_bar, unit="bar", source=source),
    }
    if di_m is None:
        cat, steps = pipes.select(de_mm, PN_bar=pn_bar, material=material, cfg=pcfg)
        di_step = next(s.id for s in steps if s.id.endswith(".Di"))
        out["di_m"] = Sourced(
            value=cat.Di_m,
            unit="m",
            source="calc",
            note=f"catalogue config/pipes.yaml ({cat.designation}) : {di_step}",
        )
    else:
        out["di_m"] = Sourced(value=di_m, unit="m", source=source)
    for key, given, cat_key in (("roughness_m", roughness_m, "roughness_m"),
                                ("hw_c", hw_c, "hazen_williams_c")):  # fmt: skip
        if given is not None:
            out[key] = Sourced(value=given, unit=PIPE_UNITS[key], source=source)
        elif mat is not None:
            out[key] = Sourced(
                value=mat[cat_key],
                unit=PIPE_UNITS[key],
                source="demo",
                note=f"config/pipes.yaml materials.{material}.{cat_key}",
            )
        else:
            raise ValueError(f"Matériau {material} absent de config/pipes.yaml : donner {key}")
    return out, steps


def add_pipe(
    project: Project,
    from_node: str,
    to_node: str,
    *,
    vertices_lonlat: Sequence[XY] | None = None,
    vertices_xy: Sequence[XY] | None = None,
    material: str | None = None,
    de_mm: float | None = None,
    pn_bar: float | None = None,
    di_m: float | None = None,
    roughness_m: float | None = None,
    hw_c: float | None = None,
    status: PipeStatus | None = None,
    length_study_m: float | None = None,
    source: Source = "user",
    by: str = "user",
    at: str | None = None,
    id: str | None = None,
    name: str | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> Added:
    """New pipe between two nodes, through the intermediate vertices given (if any).

    Material, DE, PN, status not given = DEMO defaults of network_design.yaml (source demo).
    Di = catalogue (config/pipes.yaml) unless given (import of a pipe outside the catalogue).
    """
    c = _cfg(cfg)
    for end in (from_node, to_node):
        if end not in project.nodes:
            raise ValueError(f"Nœud {end} absent du projet")
    if from_node == to_node:
        raise ValueError("Une conduite relie deux nœuds différents")
    if vertices_lonlat is not None and vertices_xy is not None:
        raise ValueError("Donner les sommets en WGS 84 ou en x, y, pas les deux")
    middle: list[Point] = []
    if vertices_lonlat:
        middle = make_points(project, lonlat=vertices_lonlat)
    elif vertices_xy:
        middle = make_points(project, xy=vertices_xy)
    vertices = [project.nodes[from_node].point, *middle, project.nodes[to_node].point]

    d = c["pipe_defaults"]
    given = {"material": material, "de_mm": de_mm, "pn_bar": pn_bar, "status": status}
    src = {k: (source if v is not None else "demo") for k, v in given.items()}
    vals = {k: (v if v is not None else d[k]) for k, v in given.items()}
    section, steps = _section(
        vals["de_mm"], vals["pn_bar"], vals["material"], source, di_m, roughness_m, hw_c
    )
    for k in ("material", "de_mm", "pn_bar"):
        section[k] = section[k].model_copy(update={"source": src[k]})

    counters, pid, pname, auto = _identity(project, "pipe", id, name, c)
    l_step = length_step(pid, vertices)
    pipe = Pipe(
        id=pid, name=pname, name_auto=auto, from_node=from_node, to_node=to_node,
        vertices=vertices, **section,
        status=Sourced(value=vals["status"], unit="-", source=src["status"]),
        length_geom_m=Sourced(value=l_step.value, unit="m", source="calc", note=l_step.id),
        length_study_m=None if length_study_m is None
        else Sourced(value=length_study_m, unit="m", source=source),
    )  # fmt: skip
    entries = [_entry(pid, "create", "*", None, f"{from_node} -> {to_node}", source, by, at)]
    for key in PIPE_UNITS:
        sv = getattr(pipe, key)
        if sv is not None:
            entries.append(_entry(pid, "set", key, None, sv.value, sv.source, by, at))
    new = project.model_copy(update={
        "pipes": {**project.pipes, pid: pipe}, "counters": counters,
        "history": _log(project, entries),
    })  # fmt: skip
    return Added(new, pid, [*steps, l_step])


def set_pipe_section(
    project: Project,
    pipe_id: str,
    *,
    de_mm: float,
    pn_bar: float,
    material: str | None = None,
    source: Source = "user",
    by: str = "user",
    at: str | None = None,
) -> Added:
    """New DE / PN (/ material) of a pipe: Di, roughness and C follow the catalogue again."""
    old = _get(project, pipe_id)
    assert isinstance(old, Pipe)
    mat = material if material is not None else str(old.material.value)
    section, steps = _section(de_mm, pn_bar, mat, source, None, None, None)
    entries = [
        _entry(pipe_id, "set", k, getattr(old, k).value, sv.value, sv.source, by, at)
        for k, sv in section.items()
        if getattr(old, k) != sv
    ]
    pipe = old.model_copy(update=section)
    new = project.model_copy(update={
        "pipes": {**project.pipes, pipe_id: pipe}, "history": _log(project, entries),
    })  # fmt: skip
    return Added(new, pipe_id, steps)


def set_value(
    project: Project,
    target: str,
    field: str,
    value: Value | None,
    *,
    source: Source = "user",
    by: str = "user",
    at: str | None = None,
    note: str = "",
) -> Project:
    """Change one value of a node, pipe or zone, with its source; the change goes to the history.

    `length_study_m` None removes the study length (the geometric length is used again).
    """
    obj = _get(project, target)
    if isinstance(obj, Node):
        old_sv = obj.props.get(field)
        if value is None:
            raise ValueError(f"{field} : valeur attendue")
        sv = Sourced(value=value, unit=NODE_PROPS[obj.kind].get(field, "?"), source=source,
                     note=note)  # fmt: skip
        _check_node_prop(obj.kind, field, sv)
        new_obj: BaseModel = obj.model_copy(update={"props": {**obj.props, field: sv}})
        coll = "nodes"
    elif isinstance(obj, Pipe):
        if field in _PIPE_SECTION:
            raise ValueError(f"{field} : passer par set_pipe_section (le Di suit le catalogue)")
        if field in _PIPE_COMPUTED or field not in PIPE_UNITS:
            raise ValueError(f"{field} : valeur non modifiable de la conduite {target}")
        if field == "status" and value not in PIPE_STATUSES:
            raise ValueError(f"État {value!r} inconnu ({', '.join(PIPE_STATUSES)})")
        if value is None and field != "length_study_m":
            raise ValueError(f"{field} : valeur attendue")
        old_sv = getattr(obj, field)
        sv = None if value is None else Sourced(value=value, unit=PIPE_UNITS[field],
                                                source=source, note=note)  # fmt: skip
        new_obj = obj.model_copy(update={field: sv})
        coll = "pipes"
    else:
        assert isinstance(obj, Zone)
        if field not in ZONE_UNITS:
            raise ValueError(f"{field} : propriété inconnue d'une zone ({', '.join(ZONE_UNITS)})")
        old_sv = getattr(obj, field)
        sv = None if value is None else Sourced(value=value, unit=ZONE_UNITS[field],
                                                source=source, note=note)  # fmt: skip
        new_obj = obj.model_copy(update={field: sv})
        coll = "zones"
    old = None if old_sv is None else old_sv.value
    entry = _entry(target, "set", field, old, value, source, by, at)
    return project.model_copy(update={
        coll: {**getattr(project, coll), target: new_obj}, "history": _log(project, [entry]),
    })  # fmt: skip


def add_zone(
    project: Project,
    *,
    polygon_lonlat: Sequence[XY] | None = None,
    polygon_xy: Sequence[XY] | None = None,
    population: int | None = None,
    demand_m3_s: float | None = None,
    name_prefix: str | None = None,
    source: Source = "user",
    by: str = "user",
    at: str | None = None,
    id: str | None = None,
    name: str | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> Added:
    c = _cfg(cfg)
    polygon = make_points(project, lonlat=polygon_lonlat, xy=polygon_xy)
    counters, zid, zname, auto = _identity(project, "zone", id, name, c)
    vals = {"population": population, "demand_m3_s": demand_m3_s}
    sv = {k: Sourced(value=v, unit=ZONE_UNITS[k], source=source)
          for k, v in vals.items() if v is not None}  # fmt: skip
    zone = Zone(id=zid, name=zname, name_auto=auto, polygon=polygon, name_prefix=name_prefix, **sv)
    entries = [_entry(zid, "create", "*", None, "zone", source, by, at)]
    entries += [_entry(zid, "set", k, None, s.value, s.source, by, at) for k, s in sv.items()]
    new = project.model_copy(update={
        "zones": {**project.zones, zid: zone}, "counters": counters,
        "history": _log(project, entries),
    })  # fmt: skip
    return Added(new, zid, [])


def _get(project: Project, target: str) -> Node | Pipe | Zone:
    for coll in (project.nodes, project.pipes, project.zones):
        if target in coll:
            return coll[target]
    raise ValueError(f"Objet {target} absent du projet")


def history_of(project: Project, target: str, field: str | None = None) -> list[Change]:
    """Changes of one object (and of one of its values if `field` is given), oldest first."""
    return [
        c for c in project.history
        if c.target == target and (field is None or c.field in (field, "*"))
    ]  # fmt: skip


# --------------------------------------------------------------------------- #
# JSON file
# --------------------------------------------------------------------------- #


def to_json(project: Project) -> str:
    return project.model_dump_json(indent=1)


def from_json(text: str) -> Project:
    return Project.model_validate_json(text)


def save(project: Project, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_json(project), encoding="utf-8")
    return path


def load(path: str | Path) -> Project:
    return from_json(Path(path).read_text(encoding="utf-8"))
