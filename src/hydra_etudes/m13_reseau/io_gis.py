"""Imports / exports of a network with GIS files (spec_M13 §8, step R2).

KML / KMZ (Google Earth: paths -> pipes, placemarks -> nodes), GeoJSON, Shapefile (pyshp),
GeoPackage (sqlite3 + own WKB reader / writer for points and lines) and DXF (read by the M10
importer). EPANET INP: io_inp.py.

- Import -> a new `model.Project`; every value read has the source "import" (values the file
  does not hold keep the DEMO defaults of the model, source "demo"). Field names:
  network_design.yaml `exchange` (written name + accepted names).
- A line becomes a pipe. Its ends are the nodes named by `noeud_am` / `noeud_av` when the file gives
  them, else the node within the snap tolerance (network_design.yaml snap.tolerance_m), else a new
  junction. Interior vertices are kept.
- Coordinates: WGS 84 files (KML, GeoJSON) are projected into the CRS of the project by
  m10_reseau.geo; projected files are read in their own system (.prj, GeoPackage srs_id).
- Export writes the stable ids, names and values; a round trip keeps them (geometry <= 1 cm).
- Pure functions apart from reading / writing the file named by the caller. Errors: French.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import struct
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import dxf_import, geo
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.trace import CalcStep

WGS84 = 4326
XY = tuple[float, float]
BY = "import"


class NetworkFileError(ValueError):
    """The file gives no network. `errors` = French messages."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(" ; ".join(errors))


class Imported(NamedTuple):
    """Result of an import: the new project, the steps calculated, the remarks (French)."""

    project: m.Project
    steps: list[CalcStep]
    warnings: list[str]


@dataclass
class Feature:
    """One object of a file: a point or a line, its coordinates (in `epsg`) and its fields."""

    geom: str  # "point" | "line"
    coords: list[XY]
    attrs: dict[str, Any] = field(default_factory=dict)
    label: str = ""  # where it comes from, for the messages


def _ex(cfg: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return (cfg or load_config("network_design"))["exchange"]


# --------------------------------------------------------------------------- #
# Fields
# --------------------------------------------------------------------------- #


def _empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (
        isinstance(v, float) and math.isnan(v)
    )


def _read_fields(
    attrs: Mapping[str, Any], table: Mapping[str, Sequence[str]], unknown: set[str]
) -> dict[str, Any]:
    """Model key -> value, from the first accepted field name found (case ignored)."""
    lower = {str(k).lower(): v for k, v in attrs.items()}
    used: set[str] = set()
    out: dict[str, Any] = {}
    for key, names in table.items():
        for n in names:
            if n.lower() in lower:
                used.add(n.lower())
                if not _empty(lower[n.lower()]):
                    out[key] = lower[n.lower()]
                    break
    unknown |= {k for k in lower if k not in used and not _all_names(table, k)}
    return out


def _all_names(table: Mapping[str, Sequence[str]], name: str) -> bool:
    return any(name in (n.lower() for n in names) for names in table.values())


def _number(key: str, v: Any, where: str) -> float:
    if isinstance(v, bool):
        raise NetworkFileError([f"{where} : {key} = {v!r} n'est pas un nombre"])
    if isinstance(v, int | float):
        return float(v)
    try:
        return float(str(v).strip().replace(",", "."))
    except ValueError:
        raise NetworkFileError([f"{where} : {key} = {v!r} n'est pas un nombre"]) from None


def _node_value(key: str, v: Any, where: str) -> m.Value:
    if key == "valve_type":
        return str(v).strip()
    if key == "head_curve":
        try:
            pts = json.loads(v) if isinstance(v, str) else v
            return [(float(q), float(h)) for q, h in pts]
        except (ValueError, TypeError) as exc:
            raise NetworkFileError([f"{where} : courbe {v!r} illisible ([[Q, H], ...])"]) from exc
    return _number(key, v, where)


def node_fields(node: m.Node) -> dict[str, Any]:
    """Written fields of a node (exchange names), values in SI."""
    out: dict[str, Any] = {"id": node.id, "name": node.name, "kind": node.kind,
                           "ends": ";".join(node.ends) if node.ends else None}  # fmt: skip
    for key, sv in node.props.items():
        out[key] = json.dumps(sv.value) if key == "head_curve" else sv.value
    return out


def pipe_fields(project: m.Project, pipe: m.Pipe) -> dict[str, Any]:
    out: dict[str, Any] = {"id": pipe.id, "name": pipe.name, "from_node": pipe.from_node,
                           "to_node": pipe.to_node}  # fmt: skip
    for key in m.PIPE_UNITS:
        sv = getattr(pipe, key)
        out[key] = None if sv is None else sv.value
    return out


def _written(table: Mapping[str, Sequence[str]], values: Mapping[str, Any]) -> dict[str, Any]:
    """Model keys -> written field names (first name of each entry), every field present."""
    return {names[0]: values.get(key) for key, names in table.items()}


# --------------------------------------------------------------------------- #
# Coordinates
# --------------------------------------------------------------------------- #


def _looks_lonlat(coords: Iterable[XY]) -> bool:
    pts = list(coords)
    return bool(pts) and all(abs(x) <= 180.0 and abs(y) <= 90.0 for x, y in pts)


def _frame(project: m.Project, features: Sequence[Feature], epsg: int | None,
           what: str, warnings: list[str]) -> str:  # fmt: skip
    """How the coordinates of the file are given to the model: "lonlat", "xy" or "convert"."""
    every = [p for f in features for p in f.coords]
    if epsg is None:
        if project.crs_epsg is not None and _looks_lonlat(every):
            warnings.append(f"{what} : système de coordonnées non indiqué, WGS 84 (lon, lat) "
                            "supposé d'après les valeurs : à confirmer")  # fmt: skip
            return "lonlat"
        if project.crs_epsg is not None:
            warnings.append(f"{what} : système de coordonnées non indiqué, EPSG:"
                            f"{project.crs_epsg} du projet supposé : à confirmer")  # fmt: skip
        return "xy"
    if epsg == WGS84:
        if project.crs_epsg is None:
            raise NetworkFileError([f"{what} en WGS 84 : donner le système du projet "
                                    "(EPSG 22391 ou 22332)"])  # fmt: skip
        return "lonlat"
    if epsg == project.crs_epsg or project.crs_epsg is None:
        return "xy"
    if epsg in load_config("network_dxf")["epsg"]["systems"]:
        return "convert"
    raise NetworkFileError([f"{what} : système EPSG:{epsg} non pris en charge"])


def _project_points(project: m.Project, features: Sequence[Feature], frame: str,
                    epsg: int | None) -> list[list[m.Point]]:  # fmt: skip
    """Points of every feature in the project (one transformation for the whole file)."""
    flat = [p for f in features for p in f.coords]
    if not flat:
        return [[] for _ in features]
    if frame == "convert":
        assert epsg is not None
        pts = m.make_points(project, lonlat=geo.to_wgs84(flat, epsg))
    elif frame == "lonlat":
        pts = m.make_points(project, lonlat=flat)
    else:
        pts = m.make_points(project, xy=flat)
    out, i = [], 0
    for f in features:
        out.append(pts[i : i + len(f.coords)])
        i += len(f.coords)
    return out


class _Grid:
    """Nodes by cell of the snap tolerance: nearest node within the tolerance."""

    def __init__(self, tol: float) -> None:
        self.tol = tol
        self.cells: dict[tuple[int, int], list[tuple[str, float, float]]] = defaultdict(list)

    def _cell(self, x: float, y: float) -> tuple[int, int]:
        return math.floor(x / self.tol), math.floor(y / self.tol)

    def add(self, nid: str, x: float, y: float) -> None:
        self.cells[self._cell(x, y)].append((nid, x, y))

    def near(self, x: float, y: float) -> str | None:
        cx, cy = self._cell(x, y)
        best, dist = None, self.tol
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for nid, a, b in self.cells.get((cx + i, cy + j), ()):
                    d = math.hypot(a - x, b - y)
                    if d <= dist:
                        best, dist = nid, d
        return best


# --------------------------------------------------------------------------- #
# Features -> project (shared by every format)
# --------------------------------------------------------------------------- #


def build_project(
    features: Sequence[Feature],
    *,
    file_epsg: int | None,
    what: str,
    name: str,
    crs_epsg: int | None = None,
    local: bool = False,
    cfg: Mapping[str, Any] | None = None,
) -> Imported:
    """Project from the points and lines of a file. `what` = the file, for the messages."""
    c = cfg or load_config("network_design")
    ex = _ex(c)
    nodes = [f for f in features if f.geom == "point"]
    lines = [f for f in features if f.geom == "line"]
    if not lines and not nodes:
        raise NetworkFileError([f"{what} sans tracé : aucune ligne (conduite) ni point (nœud)"])
    project = m.new_project(name, crs_epsg, local=local, cfg=c)
    warnings: list[str] = []
    frame = _frame(project, [*nodes, *lines], file_epsg, what, warnings)
    node_pts = _project_points(project, nodes, frame, file_epsg)
    line_pts = _project_points(project, lines, frame, file_epsg)
    use_lonlat = frame != "xy"

    def at(p: m.Point) -> dict[str, XY]:
        return {"lonlat": (p.lon, p.lat)} if use_lonlat else {"xy": (p.x, p.y)}  # type: ignore

    unknown: set[str] = set()
    errors: list[str] = []
    grid = _Grid(float(c["snap"]["tolerance_m"]))
    by_file: dict[str, str] = {}  # id or name in the file -> model id
    pending_ends: list[tuple[str, str, str]] = []
    steps: list[CalcStep] = []

    for f, (pt,) in zip(nodes, node_pts, strict=True):
        v = _read_fields(f.attrs, ex["node_fields"], unknown)
        kind = str(v.pop("kind", "junction")).strip().lower()
        where = f"{what}, nœud {v.get('name', f.label)}"
        if kind not in m.NODE_PROPS:
            errors.append(f"{where} : type {kind!r} inconnu ({', '.join(m.NODE_PROPS)})")
            continue
        fid, fname, ends = v.pop("id", None), v.pop("name", None), v.pop("ends", None)
        nid = None if fid is None or str(fid) in project.nodes else str(fid)
        try:
            props = {k: _node_value(k, x, where) for k, x in v.items() if k in m.NODE_PROPS[kind]}
            dropped = sorted(k for k in v if k not in m.NODE_PROPS[kind])
            if dropped:
                warnings.append(f"{where} : {', '.join(dropped)} sans objet pour un nœud {kind}")
            project, nid, _ = m.add_node(
                project, kind, **at(pt), props=props, source="import", by=BY, id=nid,  # type: ignore[arg-type]
                name=None if fname is None else str(fname), cfg=c,
            )  # fmt: skip
        except (NetworkFileError, ValueError) as exc:
            errors.extend(getattr(exc, "errors", [f"{where} : {exc}"]))
            continue
        for key in (fid, fname):
            if key is not None:
                by_file.setdefault(str(key), nid)
        if ends:
            pending_ends.append((nid, str(ends), where))
        grid.add(nid, pt.x, pt.y)

    for nid, text, where in pending_ends:  # in-line devices: their ends exist now
        ends = [by_file.get(e.strip()) for e in text.split(";")]
        if len(ends) != 2 or None in ends:
            errors.append(f"{where} : extrémités {text!r} introuvables")
            continue
        node = project.nodes[nid].model_copy(update={"ends": tuple(ends)})
        project = project.model_copy(update={"nodes": {**project.nodes, nid: node}})

    def end_node(given: Any, p: m.Point) -> str:
        nonlocal project
        if given is not None and str(given) in by_file:
            return by_file[str(given)]
        near = grid.near(p.x, p.y)
        if near is not None:
            return near
        project, nid, _ = m.add_node(project, "junction", **at(p), source="import", by=BY, cfg=c)  # type: ignore[arg-type]
        grid.add(nid, p.x, p.y)
        return nid

    for f, pts in zip(lines, line_pts, strict=True):
        v = _read_fields(f.attrs, ex["pipe_fields"], unknown)
        where = f"{what}, conduite {v.get('name', f.label)}"
        if len(pts) < 2:
            errors.append(f"{where} : moins de 2 sommets")
            continue
        a, b = end_node(v.get("from_node"), pts[0]), end_node(v.get("to_node"), pts[-1])
        if a == b:
            warnings.append(f"{where} : les deux extrémités tombent sur le même nœud, ignorée")
            continue
        fid = v.get("id")
        pid = None if fid is None or str(fid) in {*project.nodes, *project.pipes} else str(fid)
        middle = [at(p) for p in pts[1:-1]]
        try:
            keys = ("de_mm", "pn_bar", "di_m", "roughness_m", "hw_c", "length_study_m")
            num = {k: _number(k, v[k], where) for k in keys if k in v}
            status = str(v["status"]).strip().lower() if "status" in v else None
            project, pid, s = m.add_pipe(
                project, a, b,
                vertices_lonlat=[q["lonlat"] for q in middle] if use_lonlat else None,
                vertices_xy=None if use_lonlat else [q["xy"] for q in middle],
                material=None if "material" not in v else str(v["material"]).strip(),
                status=status, source="import", by=BY, id=pid,  # type: ignore[arg-type]
                name=None if "name" not in v else str(v["name"]), cfg=c, **num,
            )  # fmt: skip
            steps += s
        except (NetworkFileError, ValueError) as exc:
            errors.extend(getattr(exc, "errors", [f"{where} : {exc}"]))
    if errors:
        raise NetworkFileError(errors)
    if unknown:
        warnings.append(f"{what} : champs non lus : {', '.join(sorted(unknown))}")
    return Imported(project, m.unique_steps(steps), warnings)


# --------------------------------------------------------------------------- #
# Export helpers
# --------------------------------------------------------------------------- #


def _need_crs(project: m.Project, what: str) -> None:
    if project.crs_epsg is None:
        raise NetworkFileError([f"Projet sans système de coordonnées : export {what} impossible "
                                "(coordonnées WGS 84 exigées)"])  # fmt: skip


def _lonlat(points: Iterable[m.Point]) -> list[list[float]]:
    return [[p.lon, p.lat] for p in points]  # type: ignore[list-item]


def _node_rows(project: m.Project, cfg: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    table = _ex(cfg)["node_fields"]
    return [_written(table, node_fields(n)) for n in project.nodes.values()]


def _pipe_rows(project: m.Project, cfg: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    table = _ex(cfg)["pipe_fields"]
    return [_written(table, pipe_fields(project, p)) for p in project.pipes.values()]


# --------------------------------------------------------------------------- #
# GeoJSON (RFC 7946: WGS 84 lon, lat; an old-style "crs" member is read)
# --------------------------------------------------------------------------- #


def _crs_member(data: Mapping[str, Any]) -> int | None:
    name = ((data.get("crs") or {}).get("properties") or {}).get("name", "")
    found = re.search(r"EPSG:+(\d+)", str(name))
    if found:
        return int(found[1])
    return WGS84 if "CRS84" in str(name) or not name else None


def _geo_features(
    geom: Mapping[str, Any] | None, attrs: dict[str, Any], label: str
) -> list[Feature]:
    if not geom:
        return []
    t, c = geom.get("type"), geom.get("coordinates")
    if t == "Point":
        return [Feature("point", [(float(c[0]), float(c[1]))], attrs, label)]
    if t == "LineString":
        return [Feature("line", [(float(p[0]), float(p[1])) for p in c], attrs, label)]
    if t == "MultiPoint":
        return [Feature("point", [(float(p[0]), float(p[1]))], attrs, label) for p in c]
    if t == "MultiLineString":
        return [Feature("line", [(float(p[0]), float(p[1])) for p in part], attrs, label)
                for part in c]  # fmt: skip
    if t == "GeometryCollection":
        return [f for g in geom.get("geometries", []) for f in _geo_features(g, attrs, label)]
    return []


def import_geojson(path: str | Path, *, name: str | None = None, crs_epsg: int | None = None,
                   cfg: Mapping[str, Any] | None = None) -> Imported:  # fmt: skip
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise NetworkFileError([f"Fichier GeoJSON illisible ({exc})"]) from exc
    feats = data.get("features") if data.get("type") == "FeatureCollection" else [data]
    out: list[Feature] = []
    for i, f in enumerate(feats or [], start=1):
        geom = f.get("geometry") if f.get("type") == "Feature" else f
        out += _geo_features(geom, dict(f.get("properties") or {}), f"objet {i}")
    return build_project(out, file_epsg=_crs_member(data), what="Fichier GeoJSON",
                         name=name or path.stem, crs_epsg=crs_epsg, cfg=cfg)  # fmt: skip


def export_geojson(project: m.Project, path: str | Path,
                   cfg: Mapping[str, Any] | None = None) -> Path:  # fmt: skip
    _need_crs(project, "GeoJSON")
    feats = [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": _lonlat([n.point])[0]},
         "properties": row}
        for n, row in zip(project.nodes.values(), _node_rows(project, cfg), strict=True)
    ] + [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": _lonlat(p.vertices)},
         "properties": row}
        for p, row in zip(project.pipes.values(), _pipe_rows(project, cfg), strict=True)
    ]  # fmt: skip
    data = {"type": "FeatureCollection", "name": project.name, "features": feats}
    path = Path(path)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


# --------------------------------------------------------------------------- #
# KML / KMZ (Google Earth). Paths -> pipes, placemarks -> nodes, ExtendedData = fields.
# --------------------------------------------------------------------------- #

KML_NS = "http://www.opengis.net/kml/2.2"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _kml_coords(text: str | None) -> list[XY]:
    out = []
    for item in (text or "").split():
        parts = item.split(",")
        if len(parts) >= 2:
            out.append((float(parts[0]), float(parts[1])))
    return out


def _kml_features(root: ET.Element) -> list[Feature]:
    out: list[Feature] = []
    for i, pm in enumerate((e for e in root.iter() if _local(e.tag) == "Placemark"), start=1):
        attrs: dict[str, Any] = {}
        for e in pm.iter():
            tag = _local(e.tag)
            if tag == "Data" and e.get("name"):
                val = next((v.text for v in e if _local(v.tag) == "value"), None)
                attrs[e.get("name")] = val
            elif tag == "SimpleData" and e.get("name"):
                attrs[e.get("name")] = e.text
        title = next((e.text for e in pm if _local(e.tag) == "name"), None)
        if title and not any(k.lower() in ("nom", "name") for k in attrs):
            attrs["nom"] = title.strip()
        label = title or f"repère {i}"
        for e in pm.iter():
            tag = _local(e.tag)
            if tag in ("Point", "LineString"):
                text = next((c.text for c in e if _local(c.tag) == "coordinates"), None)
                coords = _kml_coords(text)
                if coords:
                    out.append(Feature("point" if tag == "Point" else "line", coords, attrs, label))
    return out


def _kml_root(data: bytes, what: str) -> ET.Element:
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise NetworkFileError([f"{what} illisible ({exc})"]) from exc


def import_kml(path: str | Path, *, name: str | None = None, crs_epsg: int | None = None,
               cfg: Mapping[str, Any] | None = None) -> Imported:  # fmt: skip
    """KML or KMZ (zip holding a .kml, doc.kml first)."""
    path = Path(path)
    if path.suffix.lower() == ".kmz" or zipfile.is_zipfile(path):
        what = "Fichier KMZ"
        try:
            with zipfile.ZipFile(path) as z:
                kmls = sorted((n for n in z.namelist() if n.lower().endswith(".kml")),
                              key=lambda n: (n.lower() != "doc.kml", n))  # fmt: skip
                if not kmls:
                    raise NetworkFileError(["Fichier KMZ sans fichier KML à l'intérieur"])
                data = z.read(kmls[0])
        except zipfile.BadZipFile as exc:
            raise NetworkFileError([f"Fichier KMZ illisible ({exc})"]) from exc
    else:
        what, data = "Fichier KML", path.read_bytes()
    feats = _kml_features(_kml_root(data, what))
    if not feats:
        raise NetworkFileError([f"{what} sans tracé : aucun chemin (LineString) ni repère (Point)"])
    return build_project(feats, file_epsg=WGS84, what=what, name=name or path.stem,
                         crs_epsg=crs_epsg, cfg=cfg)  # fmt: skip


def _kml_text(value: Any) -> str:
    return "" if value is None else (repr(value) if isinstance(value, float) else str(value))


def export_kml(project: m.Project, path: str | Path, *, colours: Mapping[str, str] | None = None,
               node_colours: Mapping[str, str] | None = None,
               cfg: Mapping[str, Any] | None = None) -> Path:  # fmt: skip
    """KML (or KMZ if the name ends with .kmz). `colours`: pipe id -> KML colour aabbggrr;
    `node_colours`: node id -> colour (results: m13_reseau.calc.result_colours)."""
    _need_crs(project, "KML")
    layers = _ex(cfg)["layers"]
    ET.register_namespace("", KML_NS)
    q = f"{{{KML_NS}}}"
    root = ET.Element(f"{q}kml")
    doc = ET.SubElement(root, f"{q}Document")
    ET.SubElement(doc, f"{q}name").text = project.name

    def placemark(folder: ET.Element, title: str, row: Mapping[str, Any]) -> ET.Element:
        pm = ET.SubElement(folder, f"{q}Placemark")
        ET.SubElement(pm, f"{q}name").text = title
        ext = ET.SubElement(pm, f"{q}ExtendedData")
        for k, v in row.items():
            d = ET.SubElement(ext, f"{q}Data", name=k)
            ET.SubElement(d, f"{q}value").text = _kml_text(v)
        return pm

    def coords(points: Iterable[m.Point]) -> str:
        return " ".join(f"{p.lon!r},{p.lat!r}" for p in points)

    folder = ET.SubElement(doc, f"{q}Folder")
    ET.SubElement(folder, f"{q}name").text = layers["nodes"]
    for n, row in zip(project.nodes.values(), _node_rows(project, cfg), strict=True):
        pm = placemark(folder, n.name, row)
        if node_colours and n.id in node_colours:
            style = ET.SubElement(ET.SubElement(pm, f"{q}Style"), f"{q}IconStyle")
            ET.SubElement(style, f"{q}color").text = node_colours[n.id]
        pt = ET.SubElement(pm, f"{q}Point")
        ET.SubElement(pt, f"{q}coordinates").text = coords([n.point])
    folder = ET.SubElement(doc, f"{q}Folder")
    ET.SubElement(folder, f"{q}name").text = layers["pipes"]
    for p, row in zip(project.pipes.values(), _pipe_rows(project, cfg), strict=True):
        pm = placemark(folder, p.name, row)
        if colours and p.id in colours:
            style = ET.SubElement(ET.SubElement(pm, f"{q}Style"), f"{q}LineStyle")
            ET.SubElement(style, f"{q}color").text = colours[p.id]
        ls = ET.SubElement(pm, f"{q}LineString")
        ET.SubElement(ls, f"{q}coordinates").text = coords(p.vertices)
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    path = Path(path)
    if path.suffix.lower() == ".kmz":
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("doc.kml", data)
    else:
        path.write_bytes(data)
    return path


# --------------------------------------------------------------------------- #
# Shapefile (pyshp): one file of points (nodes) and / or one file of lines (pipes)
# --------------------------------------------------------------------------- #


def _prj_epsg(shp: Path) -> int | None:
    prj = shp.with_suffix(".prj")
    if not prj.exists():
        return None
    return geo.epsg_of_wkt(prj.read_text(encoding="utf-8", errors="replace"))


def import_shapefile(paths: str | Path | Sequence[str | Path], *, name: str | None = None,
                     crs_epsg: int | None = None,
                     cfg: Mapping[str, Any] | None = None) -> Imported:  # fmt: skip
    """One or more .shp files (points = nodes, lines = pipes), read in the system of their .prj."""
    import shapefile

    files = [Path(paths)] if isinstance(paths, str | Path) else [Path(p) for p in paths]
    feats: list[Feature] = []
    systems = set()
    for shp in files:
        what = f"Fichier Shapefile {shp.name}"
        try:
            reader = shapefile.Reader(str(shp), encoding="utf-8")
        except shapefile.ShapefileException as exc:
            raise NetworkFileError([f"{what} illisible ({exc})"]) from exc
        with reader:
            names = [f[0] for f in reader.fields[1:]]
            for i, sr in enumerate(reader.iterShapeRecords(), start=1):
                shape, attrs = sr.shape, dict(zip(names, sr.record, strict=True))
                pts = [(float(p[0]), float(p[1])) for p in shape.points]
                kind = shape.shapeType % 10  # 1 point, 3 line, 8 multipoint (Z / M variants)
                if kind == 1 and pts:
                    feats.append(Feature("point", pts[:1], attrs, f"objet {i}"))
                elif kind == 8:
                    feats += [Feature("point", [p], attrs, f"objet {i}") for p in pts]
                elif kind == 3:
                    parts = [*shape.parts, len(pts)]
                    feats += [Feature("line", pts[a:b], attrs, f"objet {i}")
                              for a, b in zip(parts, parts[1:], strict=False)]  # fmt: skip
        systems.add(_prj_epsg(shp))
    if len(systems) > 1:
        raise NetworkFileError(["Fichiers Shapefile dans des systèmes de coordonnées différents"])
    stem = files[0].stem
    return build_project(feats, file_epsg=systems.pop(), what="Fichier Shapefile",
                         name=name or stem, crs_epsg=crs_epsg, cfg=cfg)  # fmt: skip


def _shp_fields(rows: Sequence[Mapping[str, Any]]) -> list[tuple[str, str, int, int]]:
    """Text fields for text values, numbers N 24.15 (pyshp writes them in full)."""
    out = []
    for k in rows[0] if rows else ():
        values = [r[k] for r in rows if r[k] is not None]
        numeric = values and all(isinstance(v, int | float) and not isinstance(v, bool)
                                 for v in values)  # fmt: skip
        out.append((k, "N", 24, 15) if numeric else (k, "C", 254, 0))
    return out


def export_shapefile(project: m.Project, stem: str | Path,
                     cfg: Mapping[str, Any] | None = None) -> list[Path]:  # fmt: skip
    """<stem>_noeuds.shp and <stem>_conduites.shp (+ .dbf, .shx, .prj in the CRS of the project)."""
    import shapefile

    layers = _ex(cfg)["layers"]
    stem = Path(stem)
    out = []
    for layer, rows, objs, kind in (
        (layers["nodes"], _node_rows(project, cfg), list(project.nodes.values()), shapefile.POINT),
        (layers["pipes"], _pipe_rows(project, cfg), list(project.pipes.values()),
         shapefile.POLYLINE),
    ):  # fmt: skip
        if not objs:
            continue
        target = stem.with_name(f"{stem.name}_{layer}.shp")
        with shapefile.Writer(str(target), shapeType=kind, encoding="utf-8") as w:
            fields = _shp_fields(rows)
            for f in fields:
                w.field(*f)
            for obj, row in zip(objs, rows, strict=True):
                if kind == shapefile.POINT:
                    w.point(obj.point.x, obj.point.y)
                else:
                    w.line([[[p.x, p.y] for p in obj.vertices]])
                # empty text field = "" (pyshp would write the word None), empty number = blank
                w.record(*[("" if f[1] == "C" else None) if row[f[0]] is None else row[f[0]]
                           for f in fields])  # fmt: skip
        if project.crs_epsg is not None:
            target.with_suffix(".prj").write_text(geo.wkt_of_epsg(project.crs_epsg, esri=True),
                                                  encoding="utf-8")  # fmt: skip
        out.append(target)
    return out


# --------------------------------------------------------------------------- #
# GeoPackage: sqlite3 + GeoPackage binary header + WKB (Point, LineString, multi), own code
# --------------------------------------------------------------------------- #

_ENVELOPE_DOUBLES = {0: 0, 1: 4, 2: 6, 3: 6, 4: 8}


def wkb_read(blob: bytes) -> tuple[str, list[list[XY]]]:
    """("point" | "line", parts) of a WKB geometry (2D, Z, M or ZM; ISO or EWKB type codes)."""
    out: list[list[XY]] = []
    kind = ""

    def geom(pos: int) -> int:
        nonlocal kind
        order = "<" if blob[pos] == 1 else ">"
        (code,) = struct.unpack_from(order + "I", blob, pos + 1)
        pos += 5
        has_z, has_m = bool(code & 0x80000000), bool(code & 0x40000000)
        if code & 0x20000000:  # EWKB with SRID
            pos += 4
        code &= 0x0FFFFFFF
        base, dims = code % 1000, code // 1000
        has_z, has_m = has_z or dims in (1, 3), has_m or dims in (2, 3)
        n_dim = 2 + has_z + has_m

        def points(count: int, at: int) -> tuple[list[XY], int]:
            pts = []
            for _ in range(count):
                x, y = struct.unpack_from(order + "dd", blob, at)
                pts.append((x, y))
                at += 8 * n_dim
            return pts, at

        if base == 1:
            pts, pos = points(1, pos)
            kind = kind or "point"
            out.append(pts)
        elif base == 2:
            (n,) = struct.unpack_from(order + "I", blob, pos)
            pts, pos = points(n, pos + 4)
            kind = kind or "line"
            out.append(pts)
        elif base in (4, 5, 7):  # multipoint, multilinestring, collection
            (n,) = struct.unpack_from(order + "I", blob, pos)
            pos += 4
            for _ in range(n):
                pos = geom(pos)
        else:
            raise NetworkFileError([f"géométrie WKB de type {base} non lue (points et lignes)"])
        return pos

    geom(0)
    return kind, out


def gpkg_read(blob: bytes) -> tuple[int, str, list[list[XY]]]:
    """(srs_id, kind, parts) of a GeoPackage geometry blob."""
    if blob[:2] != b"GP":
        raise NetworkFileError(["géométrie GeoPackage sans en-tête « GP »"])
    flags = blob[3]
    order = "<" if flags & 1 else ">"
    (srs,) = struct.unpack_from(order + "i", blob, 4)
    env = _ENVELOPE_DOUBLES.get((flags >> 1) & 0x07, 0)
    kind, parts = wkb_read(blob[8 + 8 * env :])
    return srs, kind, parts


def gpkg_blob(srs_id: int, kind: str, pts: Sequence[XY]) -> bytes:
    """GeoPackage geometry (little endian, no envelope) of a 2D point or line."""
    head = b"GP" + bytes([0, 0b00000001]) + struct.pack("<i", srs_id)
    if kind == "point":
        (x, y), = pts
        return head + struct.pack("<BIdd", 1, 1, x, y)
    body = struct.pack("<BII", 1, 2, len(pts)) + b"".join(struct.pack("<dd", *p) for p in pts)
    return head + body


def import_geopackage(path: str | Path, *, name: str | None = None, crs_epsg: int | None = None,
                      cfg: Mapping[str, Any] | None = None) -> Imported:  # fmt: skip
    path = Path(path)
    what = "Fichier GeoPackage"
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise NetworkFileError([f"{what} illisible ({exc})"]) from exc
    feats: list[Feature] = []
    systems: set[int | None] = set()
    try:
        try:
            tables = con.execute("SELECT table_name, column_name, srs_id FROM "
                                 "gpkg_geometry_columns").fetchall()  # fmt: skip
        except sqlite3.DatabaseError as exc:
            raise NetworkFileError([f"{what} illisible : pas de table "
                                    "gpkg_geometry_columns"]) from exc  # fmt: skip
        for table, column, srs_id in tables:
            org = con.execute(
                "SELECT organization, organization_coordsys_id, definition FROM "
                "gpkg_spatial_ref_sys WHERE srs_id = ?", (srs_id,)
            ).fetchone()
            if org is None or srs_id in (0, -1):
                systems.add(None)
            elif str(org[0]).upper() == "EPSG":
                systems.add(int(org[1]))
            else:
                systems.add(geo.epsg_of_wkt(org[2]))
            cur = con.execute(f'SELECT * FROM "{table}"')
            cols = [d[0] for d in cur.description]
            for i, row in enumerate(cur, start=1):
                attrs = dict(zip(cols, row, strict=True))
                blob = attrs.pop(column)
                if blob is None:
                    continue
                _, kind, parts = gpkg_read(bytes(blob))
                attrs.pop("fid", None)
                feats += [Feature(kind, part, attrs, f"{table} {i}") for part in parts]
    finally:
        con.close()
    if len(systems) > 1:
        raise NetworkFileError([f"{what} : tables dans des systèmes de coordonnées différents"])
    return build_project(feats, file_epsg=systems.pop() if systems else None, what=what,
                         name=name or path.stem, crs_epsg=crs_epsg, cfg=cfg)  # fmt: skip


_GPKG_SCHEMA = """
CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY,
  organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL,
  description TEXT);
CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL,
  identifier TEXT UNIQUE, description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT
  (strftime('%Y-%m-%dT%H:%M:%fZ','now')), min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE,
  srs_id INTEGER);
CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL,
  geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL,
  m TINYINT NOT NULL, CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));
INSERT INTO gpkg_spatial_ref_sys VALUES
  ('Undefined cartesian SRS', -1, 'NONE', -1, 'undefined', ''),
  ('Undefined geographic SRS', 0, 'NONE', 0, 'undefined', '');
"""


def export_geopackage(project: m.Project, path: str | Path,
                      cfg: Mapping[str, Any] | None = None) -> Path:  # fmt: skip
    """Tables noeuds (POINT) and conduites (LINESTRING) in the CRS of the project."""
    layers = _ex(cfg)["layers"]
    path = Path(path)
    if path.exists():
        path.unlink()
    srs = project.crs_epsg if project.crs_epsg is not None else -1
    con = sqlite3.connect(path)
    try:
        con.execute("PRAGMA application_id = 1196444487")  # "GPKG"
        con.execute("PRAGMA user_version = 10400")
        con.executescript(_GPKG_SCHEMA)
        if project.crs_epsg is not None:
            con.execute("INSERT INTO gpkg_spatial_ref_sys VALUES (?, ?, 'EPSG', ?, ?, '')",
                        (f"EPSG:{srs}", srs, srs, geo.wkt_of_epsg(srs)))  # fmt: skip
        for layer, gtype, rows, objs in (
            (layers["nodes"], "POINT", _node_rows(project, cfg), list(project.nodes.values())),
            (layers["pipes"], "LINESTRING", _pipe_rows(project, cfg), list(project.pipes.values())),
        ):  # fmt: skip
            cols = list(rows[0]) if rows else []
            types = {k: ("REAL" if any(isinstance(r[k], float | int) and not isinstance(r[k], bool)
                                       for r in rows) else "TEXT") for k in cols}  # fmt: skip
            defs = ", ".join(f'"{k}" {types[k]}' for k in cols)
            con.execute(f'CREATE TABLE "{layer}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, '
                        f'geom {gtype}{", " + defs if defs else ""})')  # fmt: skip
            con.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, srs_id) "
                        "VALUES (?, 'features', ?, ?)", (layer, layer, srs))  # fmt: skip
            con.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, ?, 0, 0)",
                        (layer, gtype, srs))  # fmt: skip
            marks = ", ".join("?" for _ in range(len(cols) + 1))
            names = ", ".join(["geom", *(f'"{k}"' for k in cols)])
            for obj, row in zip(objs, rows, strict=True):
                pts = [(obj.point.x, obj.point.y)] if gtype == "POINT" else \
                    [(p.x, p.y) for p in obj.vertices]
                blob = gpkg_blob(srs, "point" if gtype == "POINT" else "line", pts)
                con.execute(f'INSERT INTO "{layer}" ({names}) VALUES ({marks})',
                            [blob, *row.values()])  # fmt: skip
        con.commit()
    finally:
        con.close()
    return path


# --------------------------------------------------------------------------- #
# DXF: read by the M10 importer (polylines, LINE chains, blocks with attributes)
# --------------------------------------------------------------------------- #


def import_dxf(path: str | Path, *, name: str | None = None, crs_epsg: int | None = None,
               local: bool = False, unit: str | None = None,
               cfg: Mapping[str, Any] | None = None) -> Imported:  # fmt: skip
    """Routes of the drawing -> pipes; blocks with NUMERO / TN at a route end -> name and ground
    level of that node (ventouse / vidange symbols -> air valve / drain). Plan coordinates in the
    CRS of the project (or local). Z of a polyline is used only on a TN layer (M10 rule)."""
    path = Path(path)
    what = "Fichier DXF"
    dcfg = load_config("network_dxf")
    try:
        doc = dxf_import.read_document(path)
        plan = dxf_import.read_plan(doc, dcfg)
        epsg = None if local else (crs_epsg or (cfg or load_config("network_design"))["crs"][
            "default_epsg"])  # fmt: skip
        k = dxf_import.metres_per_unit(plan, int(doc.header.get("$INSUNITS", 0) or 0), unit,
                                       epsg, dcfg)  # fmt: skip
        dxf_import.set_levels(plan, k, dcfg, {})
    except dxf_import.DxfError as exc:
        raise NetworkFileError([f"{what} : {e}" for e in exc.errors]) from exc
    if not plan.lines:
        raise NetworkFileError([f"{what} sans tracé : aucune polyligne ni ligne dans l'espace "
                                "objet"])  # fmt: skip
    tol = float(dcfg["geometry"]["point_tolerance_m"])
    feats: list[Feature] = []
    placed: list[dxf_import.Mark] = []
    ends = [(float(x.xyz[i, 0]), float(x.xyz[i, 1]), x, i) for x in plan.lines for i in (0, -1)]
    for mk in plan.marks:
        if any(math.hypot(mk.x - a, mk.y - b) <= tol for a, b, _, _ in ends):
            placed.append(mk)
    seen: set[tuple[int, int]] = set()

    def attrs_at(x: float, y: float, z: float | None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for mk in placed:
            if math.hypot(mk.x - x, mk.y - y) <= tol:
                if mk.number:
                    out["nom"] = mk.number
                if mk.tn is not None:
                    out["z_m"] = mk.tn
                low = mk.name.lower()
                if low.startswith("ventouse"):
                    out["type"] = "air_valve"
                elif low.startswith("vidange"):
                    out["type"] = "drain"
        if "z_m" not in out and z is not None:
            out["z_m"] = z
        return out

    for a, b, line, i in ends:  # one node per place, with what is drawn there
        cell = (round(a / tol), round(b / tol))
        if cell in seen:
            continue
        seen.add(cell)
        z = float(line.xyz[i, 2]) if line.role == "tn" and math.isfinite(line.xyz[i, 2]) else None
        feats.append(Feature("point", [(a, b)], attrs_at(a, b, z), f"extrémité {len(seen)}"))
    for j, line in enumerate(plan.lines, start=1):
        feats.append(Feature("line", [(float(p[0]), float(p[1])) for p in line.xyz], {},
                             f"{line.layer} {j}"))  # fmt: skip
    imp = build_project(feats, file_epsg=epsg, what=what, name=name or path.stem,
                        crs_epsg=crs_epsg, local=local, cfg=cfg)  # fmt: skip
    extra = [f"{what} : {f}" for f in plan.flags]
    others = len(plan.marks) - len(placed)
    if others:
        extra.append(f"{what} : {others} point(s) ou bloc(s) hors des extrémités des tracés, "
                     "non repris")  # fmt: skip
    return imp._replace(warnings=[*imp.warnings, *extra])


def export_dxf(project: m.Project, path: str | Path,
               cfg: Mapping[str, Any] | None = None) -> Path:  # fmt: skip
    """Georeferenced synoptic (1 unit = 1 m, CRS of the project): one polyline per pipe, one block
    per node with its name and ground level as attributes (read back by `import_dxf`)."""
    import ezdxf

    d = _ex(cfg)["dxf"]
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6  # metres
    msp = doc.modelspace()
    for layer in (d["pipes_layer"], d["nodes_layer"]):
        doc.layers.add(layer)
    block = doc.blocks.new(d["node_block"])
    block.add_circle((0, 0), 0.5)
    for tag in d["tags"].values():
        block.add_attdef(tag, (0.6, 0.0), dxfattribs={"height": 0.5})
    for p in project.pipes.values():
        msp.add_lwpolyline([(v.x, v.y) for v in p.vertices], dxfattribs={"layer": d["pipes_layer"]})
    for n in project.nodes.values():
        values = {d["tags"]["name"]: n.name}
        if "elevation_m" in n.props:
            values[d["tags"]["elevation_m"]] = repr(float(n.props["elevation_m"].value))
        ref = msp.add_blockref(d["node_block"], (n.point.x, n.point.y),
                               dxfattribs={"layer": d["nodes_layer"]})  # fmt: skip
        ref.add_auto_attribs(values)
    path = Path(path)
    doc.saveas(path)
    return path


# --------------------------------------------------------------------------- #
# Any file, by its extension
# --------------------------------------------------------------------------- #


def import_file(path: str | Path, **options: Any) -> Imported:
    """Import by extension: .kml .kmz .geojson .json .shp .gpkg .dxf .inp."""
    ext = Path(path).suffix.lower()
    if ext == ".inp":
        from hydra_etudes.m13_reseau import io_inp

        return io_inp.import_inp(path, **options)
    readers = {".kml": import_kml, ".kmz": import_kml, ".geojson": import_geojson,
               ".json": import_geojson, ".shp": import_shapefile, ".gpkg": import_geopackage,
               ".dxf": import_dxf}  # fmt: skip
    if ext not in readers:
        raise NetworkFileError([f"Format {ext or '(sans extension)'} non pris en charge "
                                f"({', '.join([*readers, '.inp'])})"])  # fmt: skip
    return readers[ext](path, **options)
