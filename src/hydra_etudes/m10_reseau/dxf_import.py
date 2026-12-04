"""Import of a plan drawing (Covadis / AutoCAD, DXF): DXF -> profile CSV + meta.json (spec_M10 §1).

Read in the model space: polylines (3D, 2D, LWPOLYLINE), LINE entities put end to end, POINT, and
blocks with attributes (number, TN, projet, depth, PK). A pipe is a route in plan; the levels come
from the attributes, from the Z of the points and from the Z of the polylines whose meaning (TN or
projet) is known by the layer or by the user. PK = horizontal distance along the route.

Nothing is invented: a Z without meaning, a missing TN or a missing projet stays missing and is
said. A value deduced from two others, or read between two vertices, is written in `source_note`.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import ezdxf
import ezdxf.recover
import numpy as np
from ezdxf.document import Drawing
from ezdxf.units import conversion_factor, unit_name

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import geo
from hydra_etudes.m10_reseau.pdf_import import (
    DISCLAIMER,
    EQUIPMENT,
    INCOMPLETE,
    OK,
    STRUCTURE,
    TO_CHECK,
    ImportResult,
    _ascii,
    _plain,
    safe_name,
    to_csv,
    write_results,
)
from hydra_etudes.m10_reseau.pdf_import import Point as Row
from hydra_etudes.m10_reseau.profile import ProfileError, parse_profile

GENERATOR = "hydra_etudes import-dxf"
SUFFIX = "_dxf"  # end of the profile names: never the name given by import-pl to a PDF
UNITS = {"m": 6, "mm": 4, "cm": 5, "km": 7}  # --unit -> $INSUNITS code of AutoCAD
ROLES = {"tn": "TN", "projet": "altitude projet"}
KINDS = {
    "3D": "polyligne 3D", "2D": "polyligne sans altitude", "LINE": "lignes bout à bout",
    "points": "points",
}  # fmt: skip
DWG_HELP = [
    "c'est un fichier DWG : ce format fermé d'AutoCAD n'est pas lu",
    "le convertir en DXF : dans AutoCAD / Covadis, « Enregistrer sous » puis DXF ; ou avec le "
    "logiciel gratuit ODA File Converter (voir README.md)",
]


class DxfError(ValueError):
    """The drawing gives no profile. `errors` = French messages."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(" ; ".join(errors))


@dataclass
class Line:
    """One route drawn in plan. z = nan: no level at this vertex."""

    layer: str
    kind: str  # key of KINDS
    xyz: np.ndarray
    role: str | None = None  # what Z is: "tn", "projet", None = not known
    stretch: np.ndarray | None = None  # length of the arc / length of the chord, per segment
    s: np.ndarray = field(init=False)  # distance from the first vertex, in plan

    def __post_init__(self) -> None:
        d = np.hypot(*np.diff(self.xyz[:, :2], axis=0).T)
        if self.stretch is not None:
            d = d * self.stretch
        self.s = np.concatenate([[0.0], np.cumsum(d)])

    @property
    def has_z(self) -> bool:
        return bool(np.isfinite(self.xyz[:, 2]).any())

    def reversed(self) -> Line:
        back = None if self.stretch is None else self.stretch[::-1]
        return Line(self.layer, self.kind, self.xyz[::-1], self.role, back)

    def project(self, x: float, y: float) -> tuple[float, float, int, float]:
        """(distance along the line, distance to it, segment, share of the segment)."""
        a, b = self.xyz[:-1, :2], self.xyz[1:, :2]
        v, p = b - a, np.array([x, y])
        t = np.clip(((p - a) * v).sum(1) / (v**2).sum(1), 0.0, 1.0)
        away = np.hypot(*(a + t[:, None] * v - p).T)
        i = int(away.argmin())
        s = self.s[i] + t[i] * (self.s[i + 1] - self.s[i])
        return float(s), float(away[i]), i, float(t[i])

    def level(self, x: float, y: float, tol: float) -> tuple[float | None, bool]:
        """(Z at this place, read between two vertices?). None without a level on both sides."""
        _, _, i, t = self.project(x, y)
        length = self.s[i + 1] - self.s[i]
        for j, gap in ((i, t * length), (i + 1, (1.0 - t) * length)):
            if gap <= tol:
                z = self.xyz[j, 2]
                return (float(z) if math.isfinite(z) else None), False
        z = (1.0 - t) * self.xyz[i, 2] + t * self.xyz[i + 1, 2]
        return (float(z) if math.isfinite(z) else None), True


@dataclass
class Mark:
    """One survey point or symbol. None = not given."""

    layer: str
    x: float
    y: float
    drawn_z: float | None = None  # Z of the entity, drawing units
    z: float | None = None  # level whose meaning is not known, m
    number: str = ""
    tn: float | None = None
    projet: float | None = None
    depth: float | None = None
    pk: float | None = None
    name: str = ""  # Ventouse, OSD-6...
    label: str = ""

    @property
    def surveyed(self) -> bool:
        values = (self.tn, self.projet, self.depth, self.pk, self.z, self.drawn_z)
        return bool(self.number) or any(v is not None for v in values)


@dataclass
class Plan:
    """Content of the model space."""

    lines: list[Line] = field(default_factory=list)
    marks: list[Mark] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    unreadable: Counter[str] = field(default_factory=Counter)  # attribute tag -> values
    ignored: Counter[str] = field(default_factory=Counter)  # SPLINE, ARC, Covadis objects...


@dataclass
class Station:
    """One place of the route with the survey points drawn there."""

    s: float
    x: float
    y: float
    marks: list[Mark] = field(default_factory=list)


@dataclass
class Pipe:
    """One pipe read on the drawing."""

    label: str  # layers
    rows: list[Row]
    stations: list[Station]  # same order as the rows
    route: Line
    flags: list[str]
    incomplete: list[str]

    def pk_at(self, s: float) -> float:
        """PK of a place of the route, from its distance measured along the route."""
        at, pk = [st.s for st in self.stations], [r.pk for r in self.rows]
        beyond = min(s - at[0], 0.0) + max(s - at[-1], 0.0)
        return float(np.interp(s, at, pk)) + beyond


# --------------------------------------------------------------------------- #
# File -> lines and points
# --------------------------------------------------------------------------- #


def read_document(path: str | Path) -> Drawing:
    """DXF document, repaired by ezdxf if needed."""
    path = Path(path)
    with path.open("rb") as f:
        head = f.read(6)
    if path.suffix.lower() == ".dwg" or re.fullmatch(rb"AC\d{4}", head):
        raise DxfError(DWG_HELP)
    try:
        return ezdxf.readfile(path)
    except Exception:  # damaged, or not a DXF: the second reader is tolerant
        pass
    try:
        return ezdxf.recover.readfile(path)[0]
    except Exception as exc:  # whatever the damage, one clear message
        raise DxfError([
            f"ce fichier n'est pas un DXF lisible ({type(exc).__name__})",
            "refaire l'export DXF (« Enregistrer sous » dans AutoCAD, ou ODA File Converter)",
        ]) from exc  # fmt: skip


def _number(text: str) -> float | None:
    """ "102,35 m" -> 102.35; None if it is not one number."""
    m = re.fullmatch(r"\s*([-+]?\d+(?:[.,]\d+)?)\s*m?\s*", text)
    return float(m[1].replace(",", ".")) if m else None


def _given(z: float | None) -> float | None:
    """Z = 0 exactly = level not given (2D drawing, point without level)."""
    return z or None


def role_of(layer: str, cfg: Mapping[str, Any], roles: Mapping[str, str]) -> str | None:
    """ "tn", "projet" or None. `roles` = {layer given by the user, lower case: role}."""
    if layer.lower() in roles:
        return roles[layer.lower()]
    found = [
        r for r in ROLES
        if r not in roles.values() and re.search(cfg["layers"][r], _plain(layer))
    ]  # fmt: skip
    return found[0] if len(found) == 1 else None


def make_line(
    layer: str, kind: str, xyz: Sequence[Sequence[float]], bulges: Sequence[float] = ()
) -> Line | None:
    """None for a line without length. A vertex drawn twice is kept once."""
    pts, stretch = [tuple(xyz[0])] if len(xyz) else [], []
    for i, p in enumerate(xyz[1:]):
        if math.dist(p[:2], pts[-1][:2]) < 1e-6:
            continue
        a = 4.0 * math.atan(abs(bulges[i])) if bulges else 0.0  # angle of the arc
        stretch.append(a / 2.0 / math.sin(a / 2.0) if a else 1.0)
        pts.append(tuple(p))
    if len(pts) < 2:
        return None
    curved = np.array(stretch) if any(k != 1.0 for k in stretch) else None
    return Line(layer, kind, np.array(pts, dtype=float), stretch=curved)


def chain(segments: Sequence[Sequence[Sequence[float]]], tol: float) -> list[list[Any]]:
    """LINE entities of one layer -> routes. A place where 3 lines or more meet ends a route."""
    cells: dict[tuple[int, int], list[int]] = defaultdict(list)
    places: list[Sequence[float]] = []

    def node(p: Sequence[float]) -> int:
        cx, cy = math.floor(p[0] / tol), math.floor(p[1] / tol)
        for cell in ((cx + i, cy + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
            for n in cells.get(cell, ()):
                if math.dist(places[n][:2], p[:2]) <= tol:
                    return n
        places.append(p)
        cells[(cx, cy)].append(len(places) - 1)
        return len(places) - 1

    ends = [(node(a), node(b)) for a, b in segments]
    at: dict[int, list[int]] = defaultdict(list)
    for k, (a, b) in enumerate(ends):
        if a != b:
            at[a].append(k)
            at[b].append(k)
    used: set[int] = set()
    out = []
    for k, (a, b) in enumerate(ends):
        if k in used or a == b:
            continue
        used.add(k)
        path = [a, b]  # direction of the first line drawn
        for forward in (True, False):
            while len(at[end := path[-1 if forward else 0]]) == 2:
                following = [j for j in at[end] if j not in used]
                if not following:
                    break
                used.add(following[0])
                c, d = ends[following[0]]
                path.insert(len(path) if forward else 0, d if c == end else c)
        out.append([places[n] for n in path])
    return out


def read_plan(doc: Drawing, cfg: Mapping[str, Any]) -> Plan:
    """Lines and points of the model space, in drawing units. A closed line is not a pipe."""
    plan = Plan()
    lines: list[Line | None] = []
    segments: dict[str, list[Any]] = defaultdict(list)

    def z_of(p: Any) -> float:
        return _given(p.z) or math.nan

    for e in doc.modelspace():
        kind, layer = e.dxftype(), e.dxf.layer
        if kind == "LWPOLYLINE":
            if not e.closed:  # its elevation is one value for the whole line: not a profile
                xyz = [(p.x, p.y, math.nan) for p in e.vertices_in_wcs()]
                lines.append(make_line(layer, "2D", xyz, [p[4] for p in e.get_points()]))
        elif kind == "POLYLINE" and (e.is_3d_polyline or e.is_2d_polyline) and not e.is_closed:
            points = list(e.points_in_wcs())
            if e.is_3d_polyline:
                xyz = [(p.x, p.y, z_of(p)) for p in points]
                flat = all(math.isnan(p[2]) for p in xyz)
                lines.append(make_line(layer, "2D" if flat else "3D", xyz))
            else:
                xyz = [(p.x, p.y, math.nan) for p in points]
                lines.append(make_line(layer, "2D", xyz, [v.dxf.bulge for v in e.vertices]))
        elif kind == "LINE":
            segments[layer].append([(p.x, p.y, z_of(p)) for p in (e.dxf.start, e.dxf.end)])
        elif kind == "POINT":
            p = e.dxf.location
            plan.marks.append(Mark(layer, p.x, p.y, drawn_z=_given(p.z)))
        elif kind == "INSERT":
            mark = _read_block(e, layer, cfg, plan)
            if mark.name or (e.attribs and mark.surveyed):  # a tree or a title block is no survey
                plan.marks.append(mark)
        elif kind in ("SPLINE", "ARC", "ELLIPSE", "MLINE", "ACAD_PROXY_ENTITY"):
            plan.ignored[kind] += 1
    for layer, pairs in segments.items():
        paths = chain(pairs, cfg["geometry"]["point_tolerance_m"])
        lines += [make_line(layer, "LINE", p) for p in paths]
    plan.lines = [x for x in lines if x is not None]
    plan.flags += [f"attribut {tag} illisible sur {n} bloc(s) : valeur ignorée"
                   for tag, n in plan.unreadable.items()]  # fmt: skip
    return plan


def _read_block(e: Any, layer: str, cfg: Mapping[str, Any], plan: Plan) -> Mark:
    p = e.ocs().to_wcs(e.dxf.insert)
    mark = Mark(layer, p.x, p.y, drawn_z=_given(p.z))
    texts = {
        re.sub(r"[^A-Z0-9]", "", _ascii(a.dxf.tag).upper()): a.dxf.text.strip() for a in e.attribs
    }
    for key, tags in cfg["attributes"].items():
        tag = next((t for t in tags if texts.get(t)), None)
        if tag is None:
            continue
        if key == "number":
            mark.number = texts[tag]
            continue
        value = _number(texts[tag])
        if value is None:
            plan.unreadable[tag] += 1
        elif key in ("depth", "pk"):
            setattr(mark, key, value)
        else:
            setattr(mark, "z" if key == "level" else key, _given(value))
    for text in (e.dxf.name.replace("_", " "), *texts.values()):
        if found := EQUIPMENT.search(text):
            mark.name, mark.label = found[1].capitalize(), text
            break
        if found := STRUCTURE.search(text):
            mark.name, mark.label = found[0], text
            break
    return mark


# --------------------------------------------------------------------------- #
# Units, meaning of the levels, coordinate system
# --------------------------------------------------------------------------- #


def metres_per_unit(
    plan: Plan, code: int, unit: str | None, epsg: int | None, cfg: Mapping[str, Any]
) -> float:
    """Unit of the drawing [m]. `code` = $INSUNITS, often wrong (template in mm, survey in m): the
    place in Tunisia decides when the coordinates have one, else the user."""
    if unit is not None:
        return float(conversion_factor(UNITS[unit], UNITS["m"]))
    if code == UNITS["m"]:
        return 1.0
    xy = [tuple(p[:2]) for x in plan.lines for p in x.xyz] + [(m.x, m.y) for m in plan.marks]
    if not xy:
        return 1.0
    middle = np.median(np.array(xy), axis=0)
    codes = [epsg] if epsg else cfg["epsg"]["candidates"]

    def placed(k: float) -> bool:
        return any(geo.in_area([tuple(middle * k)], c, cfg) for c in codes)

    try:
        name = unit_name(code) if code else ""
        factor = float(conversion_factor(code, UNITS["m"])) if code else 1.0
    except (ValueError, KeyError, IndexError, TypeError, ezdxf.DXFError):  # unknown code
        name, factor, code = "", 1.0, 0
    if placed(1.0):
        if code:
            plan.flags.append(f"l'en-tête du dessin annonce l'unité « {name} », mais les "
                              "coordonnées sont en mètres : mètres retenus")  # fmt: skip
        return 1.0
    if not code:
        plan.flags.append("unité du dessin non précisée : mètres supposés, longueur à vérifier")
        return 1.0
    if placed(factor):
        plan.flags.append(f"dessin en « {name} », converti en mètres")
        return factor
    raise DxfError([
        f"l'en-tête du dessin annonce l'unité « {name} » et les coordonnées ne permettent pas "
        "de la vérifier",
        "préciser l'unité du dessin : --unit m (cas courant avec Covadis), ou mm, cm, km",
    ])  # fmt: skip


def set_levels(plan: Plan, k: float, cfg: Mapping[str, Any], roles: Mapping[str, str]) -> None:
    """Drawing units -> metres (the attributes already are), and what each Z is."""
    for x in plan.lines:
        x.xyz, x.s = x.xyz * k, x.s * k
        x.role = role_of(x.layer, cfg, roles) if x.has_z else None
    for m in plan.marks:
        m.x, m.y = m.x * k, m.y * k
        if m.z is None and m.drawn_z is not None:
            m.z = m.drawn_z * k
        m.drawn_z = None
        role = role_of(m.layer, cfg, roles)
        if role and m.z is not None:
            if getattr(m, role) is None:
                setattr(m, role, m.z)
            m.z = None


def locate(
    xy: Sequence[geo.XY], epsg: int | None, cfg: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, list[str]]:
    """(coordinate system of the route, flags). None: no map, and the flag says why."""
    systems, assumed = cfg["epsg"]["systems"], epsg is None
    if epsg is None:
        fits = [c for c in cfg["epsg"]["candidates"] if geo.in_area(xy, c, cfg)]
        if len(fits) != 1:
            tried = ", ".join(f"EPSG:{c}" for c in cfg["epsg"]["candidates"])
            return None, [f"coordonnées hors de Tunisie dans les systèmes essayés ({tried}) : pas "
                          "de carte (plan en coordonnées locales, ou --epsg à préciser)"]
        epsg = fits[0]
    elif not geo.in_area(xy, epsg, cfg):
        swapped = geo.in_area([(y, x) for x, y in xy], epsg, cfg)
        why = " (X et Y semblent inversés dans le dessin)" if swapped else ""
        return None, [f"coordonnées hors de Tunisie en EPSG:{epsg} {systems[epsg]['label']} : pas "
                      f"de carte{why}"]  # fmt: skip
    where = {
        "epsg": epsg, "system": systems[epsg]["label"], "assumed": assumed,
        "datum_operation": systems[epsg]["datum_operation"],
        "accuracy_m": geo.accuracy_m(epsg, cfg),
    }  # fmt: skip
    flag = (f"système de coordonnées supposé d'après les valeurs : EPSG:{epsg} "
            f"{systems[epsg]['label']}, à confirmer (--epsg)")  # fmt: skip
    return where, [flag] if assumed else []


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #


def same_route(a: Line, b: Line, tol: float) -> bool:
    """The two lines follow the same route in plan (TN and projet of one pipe), either direction."""
    pa, pb = a.xyz[:, :2], b.xyz[:, :2]
    ends = pb[[0, -1]]
    if not any(np.hypot(*(pa[[0, -1]] - e).T).max() <= tol for e in (ends, ends[::-1])):
        return False
    return all(q.project(*p)[1] <= tol for ps, q in ((pa, b), (pb, a)) for p in ps)


def group_lines(lines: Iterable[Line], tol: float) -> list[list[Line]]:
    """Lines of the same route together."""
    groups: list[list[Line]] = []
    cells: dict[tuple[int, int], list[list[Line]]] = defaultdict(list)  # middle of the two ends
    for line in lines:
        mx, my = (line.xyz[0, :2] + line.xyz[-1, :2]) / 2.0
        cx, cy = math.floor(mx / tol), math.floor(my / tol)
        near = [g for i in (-1, 0, 1) for j in (-1, 0, 1) for g in cells.get((cx + i, cy + j), ())]
        group = next((g for g in near if same_route(g[0], line, tol)), None)
        if group is None:
            group = []
            groups.append(group)
            cells[(cx, cy)].append(group)
        group.append(line)
    return groups


def integers(marks: Iterable[Mark | None]) -> list[int | None]:
    """Survey numbers: "P12" -> 12."""
    found = [re.fullmatch(r"\D*(\d+)", m.number) if m else None for m in marks]
    return [int(f[1]) if f else None for f in found]


def route_of_points(marks: Sequence[Mark], cfg: Mapping[str, Any]) -> tuple[Line, list[str]]:
    """Route through points that no polyline links: by number, else in the order of the file."""
    g, flags = cfg["geometry"], []
    places: list[Mark] = []  # the TN point and the projet point of one place are one place
    xy = np.empty((0, 2))
    for m in marks:
        if not len(xy) or np.hypot(*(xy - (m.x, m.y)).T).min() > g["point_tolerance_m"]:
            places.append(m)
            xy = np.vstack([xy, (m.x, m.y)])
    if len(places) < 2:
        raise DxfError(["un seul point avec des altitudes : il en faut au moins deux"])
    numbers = integers(places)
    if None not in numbers:
        if len(set(numbers)) < len(numbers):
            raise DxfError(["des numéros de point sont en double (plusieurs conduites ?) : choisir "
                            "les calques avec --layer, ou tracer une polyligne"])  # fmt: skip
        places = [m for _, m in sorted(zip(numbers, places, strict=True), key=lambda q: q[0])]
    else:
        flags.append("points sans numéro ni polyligne : ordre du fichier retenu, à vérifier")
    line = Line(marks[0].layer, "points", np.array([(m.x, m.y, math.nan) for m in places]))
    d = np.diff(line.xyz[:, :2], axis=0)
    size = np.hypot(*d.T)
    if size.max() > g["gap_max_m"]:
        raise DxfError([f"deux points qui se suivent sont à {size.max():.0f} m l'un de l'autre "
                        "(plusieurs conduites, ou ordre inconnu) : choisir les calques avec "
                        "--layer, ou tracer une polyligne"])  # fmt: skip
    turns = (d[:-1] * d[1:]).sum(1) / (size[:-1] * size[1:])
    if flags and len(turns) and turns.min() < g["turn_back_cos"]:
        raise DxfError(["points sans numéro ni polyligne, et l'ordre du fichier fait des allers et "
                        "retours : ordre inconnu, tracer une polyligne par les points"])
    return line, flags


def stations_of(
    ref: Line, lines: Iterable[Line], marks: Iterable[Mark], tol: float
) -> list[Station]:
    """Vertices of every line of the route and survey points on it, in the direction of `ref`."""
    found = [Station(float(s), *map(float, p[:2])) for s, p in zip(ref.s, ref.xyz, strict=True)]
    for line in lines:
        if line is not ref:
            found += [Station(ref.project(*p[:2])[0], *map(float, p[:2])) for p in line.xyz]
    found += [Station(ref.project(m.x, m.y)[0], m.x, m.y, [m]) for m in marks]
    found.sort(key=lambda q: q.s)
    out: list[Station] = []
    for st in found:
        if out and st.s - out[-1].s <= tol:
            out[-1].marks += st.marks
        else:
            out.append(st)
    return out


# --------------------------------------------------------------------------- #
# One pipe
# --------------------------------------------------------------------------- #


def _first(values: Iterable[float | None]) -> float | None:
    return next((v for v in values if v is not None), None)


def _read_station(
    st: Station, lines: Mapping[str, Line], g: Mapping[str, Any], differences: Counter[str]
) -> tuple[Row, list[str]]:
    """(row of the profile, not rounded, None where nothing is known; roles that are not drawn)."""
    row, absent = Row(x=0.0, page=0, pk=st.s), []
    for role, title in ROLES.items():
        value = _first(getattr(m, role) for m in st.marks)
        if role in lines:
            drawn, between = lines[role].level(st.x, st.y, g["point_tolerance_m"])
            if value is None and drawn is not None and between:
                row.notes.append(f"{title} lu entre deux sommets de la polyligne 3D")
            if value is not None and drawn is not None and not between:
                differences[role] += abs(value - drawn) > g["level_difference_max_m"]
            value = drawn if value is None else value
        if value is None:
            absent.append(role)
        else:
            setattr(row, role, value)
    row.depth = _first(m.depth for m in st.marks)
    if row.depth is not None and absent == ["projet"]:
        row.projet = row.tn - row.depth
        row.notes.append("projet déduit : TN - profondeur")
    elif row.depth is not None and absent == ["tn"]:
        row.tn = row.projet + row.depth
        row.notes.append("TN déduit : projet + profondeur")
    elif row.depth is None and not absent:
        row.depth = round(row.tn, 2) - round(row.projet, 2)  # plain difference: no note
    return row, absent


def build(
    label: str, lines: Sequence[Line], marks: Sequence[Mark], cfg: Mapping[str, Any],
    reverse: bool = False,
) -> Pipe:  # fmt: skip
    """Pipe of one route. DxfError says what is missing if two points do not have TN and projet."""
    g, flags = cfg["geometry"], []
    tol = g["point_tolerance_m"]
    by_role: dict[str, Line] = {}
    for line in lines:
        if line.role in by_role:
            flags.append(f"plusieurs polylignes {ROLES[line.role]} sur le même tracé : la première "
                         "est lue")  # fmt: skip
        elif line.role:
            by_role[line.role] = line
    ref = by_role.get("projet") or by_role.get("tn") or lines[0]
    on = [m for m in marks if m.surveyed]
    numbers = [n for st in stations_of(ref, [], on, tol) if (n := _number_at(st)) is not None]
    if len(numbers) > 1 and numbers == sorted(numbers, reverse=True):
        ref = ref.reversed()  # drawn from the end: the numbers give the direction
    elif len(numbers) < 2 and not reverse and ref.kind != "points":
        flags.append("sens de la conduite = sens du dessin du tracé, à vérifier (--reverse)")
    if reverse:
        ref = ref.reversed()
    if ref.stretch is not None:
        flags.append("tracé avec des arcs : longueur développée, arcs remplacés par des droites "
                     "sur la carte")  # fmt: skip

    rows: list[Row] = []
    kept: list[Station] = []
    missing: Counter[str] = Counter()
    skipped: list[float] = []
    differences: Counter[str] = Counter()
    for st in stations_of(ref, lines, on, tol):
        row, absent = _read_station(st, by_role, g, differences)
        if row.tn is None or row.projet is None:
            missing.update(absent)
            skipped.append(st.s)
        else:
            rows.append(row)
            kept.append(st)
    if len(rows) < 2:
        raise DxfError([_missing_text(lines, on, missing)])
    if all(r.tn <= r.projet for r in rows):
        raise DxfError(["le TN est sous la conduite sur tout le tracé : calques TN et projet "
                        "inversés ?"])  # fmt: skip

    incomplete = []
    if skipped and skipped[0] < rows[0].pk:
        incomplete.append(f"TN ou projet absent sur les {rows[0].pk:.2f} premiers mètres du tracé")
    if skipped and skipped[-1] > rows[-1].pk:
        rest = ref.s[-1] - rows[-1].pk
        incomplete.append(f"TN ou projet absent sur les {rest:.2f} derniers mètres du tracé")
    if skipped:
        flags.append(f"{len(skipped)} point(s) du tracé sans TN ou sans projet : comptés dans les "
                     "distances, absents du profil")  # fmt: skip
    flags += [f"{ROLES[role]} : {n} point(s) où l'attribut et le Z de la polyligne diffèrent, "
              "l'attribut est retenu" for role, n in differences.items() if n]  # fmt: skip
    _set_pks(rows, kept, g, flags)
    _set_numbers(rows, kept, flags)
    flags += [f"aucun point entre les PK {a.pk:.0f} et {b.pk:.0f} m"
              for a, b in zip(rows, rows[1:], strict=False) if b.pk - a.pk > g["gap_max_m"]]
    for text, bad in (
        ("conduite au-dessus du terrain", [r.number for r in rows if r.tn <= r.projet]),
        (f"profondeur de plus de {g['depth_max_m']:g} m",
         [r.number for r in rows if r.tn - r.projet > g["depth_max_m"]]),
    ):  # fmt: skip
        if bad:
            flags.append(f"{text} aux points : {', '.join(map(str, bad))}")
    return Pipe(label, rows, kept, ref, flags, incomplete)


def _number_at(st: Station) -> int | None:
    return next((n for n in integers(st.marks) if n is not None), None)


def _missing_text(lines: Sequence[Line], marks: Sequence[Mark], missing: Counter[str]) -> str:
    text = "absent du dessin : " + " et ".join(ROLES[r] for r in ROLES if missing[r])
    unknown = {x.layer for x in lines if x.has_z and not x.role}
    unknown |= {m.layer for m in marks if m.z is not None}
    if unknown:
        names = ", ".join(f"« {x} »" for x in sorted(unknown))
        text += (f". Les altitudes du calque {names} peuvent être le TN ou le projet : préciser "
                 "--tn-layer ou --projet-layer")  # fmt: skip
    return text


def _set_pks(
    rows: Sequence[Row], kept: Sequence[Station], g: Mapping[str, Any], flags: list[str]
) -> None:
    """PK written on the drawing if every point has one, else the distance along the route."""
    written = [_first(m.pk for m in st.marks) for st in kept]
    if all(p is None for p in written):
        return
    if None in written or any(b <= a for a, b in zip(written, written[1:], strict=False)):
        flags.append("PK du dessin incomplets ou non croissants : distances mesurées sur le tracé")
        return
    gap = max(abs((p - written[0]) - (r.pk - rows[0].pk))
              for p, r in zip(written, rows, strict=True))  # fmt: skip
    if gap > g["pk_difference_max_m"]:
        flags.append(f"PK du dessin retenus : jusqu'à {gap:.2f} m d'écart avec la distance mesurée "
                     "sur le tracé")  # fmt: skip
    for r, p in zip(rows, written, strict=True):
        r.pk = p


def _set_numbers(rows: Sequence[Row], kept: Sequence[Station], flags: list[str]) -> None:
    """Numbers of the drawing if they increase, else 1, 2, 3... and the former in the notes."""
    numbers = [_number_at(st) for st in kept]
    if None not in numbers and all(b > a for a, b in zip(numbers, numbers[1:], strict=False)):
        for r, n in zip(rows, numbers, strict=True):
            r.number = n
        return
    former = [next((m.number for m in st.marks if m.number), "") for st in kept]
    if any(former):
        flags.append("numéros du dessin absents ou non croissants : points renumérotés (numéro du "
                     "dessin dans source_note)")  # fmt: skip
    for i, (r, text) in enumerate(zip(rows, former, strict=True), start=1):
        r.number = i
        if text:
            r.notes.append(f"point {text} du dessin")


# --------------------------------------------------------------------------- #
# One drawing
# --------------------------------------------------------------------------- #


def import_dxf(
    path: str | Path,
    *,
    epsg: int | None = None,
    layers: Sequence[str] = (),
    tn_layer: str | None = None,
    projet_layer: str | None = None,
    unit: str | None = None,
    reverse: bool = False,
    cfg: Mapping[str, Any] | None = None,
) -> tuple[list[ImportResult], list[str]]:
    """(profiles of the drawing, routes left out and why). DxfError if there is no profile.

    layers: only the routes drawn on these layers; their survey points may be on any layer.
    """
    cfg = cfg or load_config("network_dxf")
    path, g = Path(path), cfg["geometry"]
    if epsg is not None and epsg not in cfg["epsg"]["systems"]:
        known = ", ".join(f"{c} ({s['label']})" for c, s in cfg["epsg"]["systems"].items())
        raise DxfError([f"EPSG:{epsg} n'est pas prévu dans config/network_dxf.yaml. Systèmes "
                        f"possibles : {known}"])  # fmt: skip
    asked = {"tn": tn_layer, "projet": projet_layer}
    roles = {name.lower(): role for role, name in asked.items() if name}
    if len(roles) < sum(bool(x) for x in asked.values()):
        raise DxfError(["--tn-layer et --projet-layer donnent le même calque"])

    doc = read_document(path)
    plan = read_plan(doc, cfg)
    k = metres_per_unit(plan, int(doc.header.get("$INSUNITS", 0) or 0), unit, epsg, cfg)
    set_levels(plan, k, cfg, roles)
    present = {x.layer.lower() for x in (*plan.lines, *plan.marks)}
    absent = [x for x in (*layers, tn_layer, projet_layer) if x and x.lower() not in present]
    if absent:
        raise DxfError([f"aucun tracé ni point sur le calque {', '.join(absent)}",
                        *_inventory(plan, cfg)])  # fmt: skip
    points = [m for m in plan.marks if m.surveyed]
    if not plan.lines and not points:
        raise DxfError(["aucun tracé ni point dans l'espace objet du dessin", *_ignored(plan)])
    levels = (v for m in points for v in (m.z, m.tn, m.projet))
    if not any(x.has_z for x in plan.lines) and all(v is None for v in levels):
        raise DxfError([
            "dessin en 2D : aucune altitude (Z = 0 partout, aucun attribut TN ou projet)",
            "exporter le tracé en polylignes 3D, ou les points topographiques avec leurs altitudes "
            "; un profil en long dessiné à plat ne peut pas être lu comme un tracé",
            *_ignored(plan),
        ])  # fmt: skip

    wanted = {x.lower() for x in layers}
    pipes: list[Pipe] = []
    refused: dict[tuple[str, str, str], list[float]] = defaultdict(list)  # same reason: one line
    xy = np.array([(m.x, m.y) for m in points]).reshape(-1, 2)
    for group in group_lines(plan.lines, g["same_route_m"]):
        if wanted and not any(x.layer.lower() in wanted for x in group):
            continue
        label = " + ".join(dict.fromkeys(x.layer for x in group))
        near = _points_on(points, xy, group, g["point_tolerance_m"])
        try:
            pipes.append(build(label, group, near, cfg, reverse))
        except DxfError as exc:
            refused[label, KINDS[group[0].kind], str(exc)].append(float(group[0].s[-1]))
    if not pipes:  # points that no polyline links
        for label, some in _point_groups(points, wanted):
            try:
                line, notes = route_of_points(some, cfg)
                pipes.append(build(label, [line], some, cfg, reverse))
                pipes[-1].flags[:0] = notes
            except DxfError as exc:
                refused[label, f"{len(some)} points", str(exc)].append(math.inf)
    texts = []
    for (label, kind, why), lengths in sorted(refused.items(), key=lambda q: -max(q[1])):
        size = "" if math.inf in lengths else f", {max(lengths):.0f} m"
        if len(lengths) > 1:
            size = f", {len(lengths)} tracés, {max(lengths):.0f} m au plus"
        texts.append(f"« {label} » ({kind}{size}) : {why}")
    if len(texts) > g["listed_max"]:
        texts[g["listed_max"] :] = [f"et {len(texts) - g['listed_max']} autre(s) cas"]
    if not pipes:
        raise DxfError(["aucun tracé n'a à la fois le TN et l'altitude projet", *texts,
                        *_inventory(plan, cfg), *_ignored(plan)])  # fmt: skip

    base = safe_name("_".join([path.stem, *layers]))
    results = []
    for i, pipe in enumerate(pipes, start=1):
        name = base if len(pipes) == 1 else safe_name(f"{base}_{i:02d}_{pipe.label}")
        r = _result(pipe, plan, path.name, name + SUFFIX, epsg, cfg)
        r.meta |= {"profile_in_dxf": f"{i}/{len(pipes)}", "selection": sorted(wanted)}
        results.append(r)
    return results, texts


def _points_on(
    points: Sequence[Mark], xy: np.ndarray, lines: Sequence[Line], tol: float
) -> list[Mark]:
    """Survey points on one of the lines of a route."""
    found: set[int] = set()
    for line in lines:
        low, high = line.xyz[:, :2].min(0) - tol, line.xyz[:, :2].max(0) + tol
        inside = np.flatnonzero(((xy >= low) & (xy <= high)).all(1))
        found |= {int(i) for i in inside if line.project(*xy[i])[1] <= tol}
    return [points[i] for i in sorted(found)]


def _point_groups(points: Sequence[Mark], wanted: set[str]) -> list[tuple[str, list[Mark]]]:
    """Points to be linked: layers that hold TN and projet one by one, else all of them together."""
    by_layer: dict[str, list[Mark]] = {}
    for m in points:
        if not wanted or m.layer.lower() in wanted:
            by_layer.setdefault(m.layer, []).append(m)
    whole = [
        (layer, some) for layer, some in by_layer.items()
        if any(sum(v is not None for v in (m.tn, m.projet, m.depth)) > 1 for m in some)
    ]  # fmt: skip
    if whole or not by_layer:
        return whole
    return [(" + ".join(by_layer), [m for some in by_layer.values() for m in some])]


def _symbols(pipe: Pipe, marks: Iterable[Mark], reach: float) -> tuple[list[Any], list[Any]]:
    """(equipment, structures) drawn near the route, as in the meta.json of import-pl."""
    out: tuple[list[Any], list[Any]] = ([], [])
    for m in marks:
        if not m.name:
            continue
        at, away, *_ = pipe.route.project(m.x, m.y)
        if away > reach:
            continue
        pk = pipe.pk_at(at)
        out[0 if EQUIPMENT.fullmatch(m.name) else 1].append({
            "name": m.name, "label": m.label, "pk_approx_m": round(pk, 1),
            "nearest_point": min(pipe.rows, key=lambda r: abs(r.pk - pk)).number,
        })  # fmt: skip
    for found in out:
        found.sort(key=lambda e: e["pk_approx_m"])
    return out


def _result(
    pipe: Pipe, plan: Plan, source: str, name: str, epsg: int | None, cfg: Mapping[str, Any]
) -> ImportResult:
    """CSV text and meta data of a pipe; same keys as import-pl, and the coordinates."""
    rows, reach = pipe.rows, cfg["geometry"]["equipment_distance_max_m"]
    equipment, structures = _symbols(pipe, plan.marks, reach)
    vertices = [(float(x), float(y)) for x, y in pipe.route.xyz[:, :2]]
    where, notes = locate(vertices, epsg, cfg)
    flags = [*plan.flags, *pipe.flags, *notes,
             "DE et PN absents du dessin : à donner dans config/network_scenarios.yaml (profiles)"]
    if pipe.incomplete:  # the CSV alone must not pass for a whole pipe
        rows[-1].notes.append("ATTENTION profil incomplet : " + " ; ".join(pipe.incomplete))
    text = to_csv(rows)
    try:
        points = parse_profile(text).points
    except ProfileError as exc:  # should not happen: the rows are ordered and complete
        raise DxfError([f"« {pipe.label} » : {e}" for e in exc.errors]) from exc
    coordinates = None
    if where:
        places = [(st.x, st.y) for st in pipe.stations]
        lonlat = geo.to_wgs84(places, where["epsg"], cfg)
        coordinates = where | {
            "columns": ["point", "x_m", "y_m", "lon", "lat"],
            "points": [
                [p.point, round(x, 3), round(y, 3), round(lon, 7), round(lat, 7)]
                for p, (x, y), (lon, lat) in zip(points, places, lonlat, strict=True)
            ],
            # every vertex with its PK: a bend without level is on the map too
            "route_columns": ["pk_m", "lon", "lat"],
            "route": [
                [round(pipe.pk_at(s), 2), round(lon, 7), round(lat, 7)]
                for s, (lon, lat)
                in zip(pipe.route.s, geo.to_wgs84(vertices, where["epsg"], cfg), strict=True)
            ],
        }  # fmt: skip

    def structure_at(pk: float) -> str:
        return next((s["name"] for s in structures if abs(s["pk_approx_m"] - pk) <= reach), "")

    status = INCOMPLETE if pipe.incomplete else TO_CHECK if flags else OK
    meta = {
        "generator": GENERATOR,
        "disclaimer": DISCLAIMER,
        "source_pdf": source,  # same key as import-pl: the drawing the profile was read from
        "status": status,
        "flags": pipe.incomplete + flags,
        "title": "",
        "plan": Path(source).stem,
        "from": structure_at(rows[0].pk),
        "to": structure_at(rows[-1].pk),
        "DE_mm": None,
        "PN_bar": None,
        "pipes": [],
        "layers": pipe.label,
        "route_drawn_as": KINDS[pipe.route.kind],
        "length_m": round(points[-1].pk_m - points[0].pk_m, 2),
        "points_printed": len(rows),
        "counts": {"points": len(rows), "with_note": sum(bool(r.notes) for r in rows)},
        "structures": structures,
        "coordinates": coordinates,
    }
    if equipment:  # no key = "not available": a plan without symbol does not prove there is none
        meta["equipment"] = equipment
    return ImportResult(source, name, status, meta, text)


def _inventory(plan: Plan, cfg: Mapping[str, Any]) -> list[str]:
    """Layers of the drawing with what they hold, the longest first."""
    length: Counter[str] = Counter()
    content: dict[str, Counter[str]] = defaultdict(Counter)
    for x in plan.lines:
        length[x.layer] += float(x.s[-1])
        content[x.layer][KINDS[x.kind]] += 1
    for m in plan.marks:
        content[m.layer]["point ou bloc"] += 1
    order = sorted(content, key=lambda x: (-length[x], x))
    n = cfg["geometry"]["listed_max"]
    out = ["calques lus (à choisir avec --layer, --tn-layer, --projet-layer) :"]
    for x in order[:n]:
        items = ", ".join(f"{k} × {kind}" for kind, k in content[x].items())
        out.append(f"  {x} : {items}" + (f", {length[x]:.0f} m" if length[x] else ""))
    if len(order) > n:
        out.append(f"  et {len(order) - n} autre(s) calque(s)")
    return out


def _ignored(plan: Plan) -> list[str]:
    """What is in the drawing and cannot be read."""
    curves = dict(plan.ignored)
    proxies = curves.pop("ACAD_PROXY_ENTITY", 0)
    out = []
    if proxies:
        out.append(f"{proxies} objet(s) propres à Covadis, illisibles hors de ce logiciel : les "
                   "décomposer ou les exporter en polylignes 3D, puis refaire le DXF")
    if curves:
        names = ", ".join(f"{n} {kind}" for kind, n in curves.items())
        out.append(f"entités non lues : {names} (à convertir en polylignes)")
    return out


def import_file(
    path: str | Path, out: str | Path, **options: Any
) -> tuple[list[ImportResult], list[str]]:
    """Write <name>.csv and <name>.meta.json in `out`.

    Only the files of a former import of the same drawing with the same --layer are replaced.
    """
    source = Path(path).name
    results, refused = import_dxf(path, **options)
    selection = results[0].meta["selection"]

    def former(m: dict[str, Any]) -> bool:
        return (m.get("generator"), m.get("source_pdf"), m.get("selection")) == (
            GENERATOR, source, selection)  # fmt: skip

    write_results(results, out, former)
    return results, refused
