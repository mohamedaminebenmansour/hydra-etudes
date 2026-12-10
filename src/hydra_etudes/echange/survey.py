"""Survey points (points_topo): CSV / TXT of a topographer -> project file + summary values.

Read: separator found on the first lines (config/exchange.yaml `survey.separators`), header
words or no header (N X Y Z [code]), decimal comma accepted when the separator is not a comma.
Every point is checked (numbers, duplicate numbers); nothing is invented. The file is copied
into inputs/topo/; the project gets `data.topo.<file>_*` values (count, z min / max, extent).
Export: the points of every survey file of the project as CSV, DXF (POINT + label) and GeoJSON
(WGS 84, only when the project gives its EPSG).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ezdxf

from hydra_etudes.echange.base import Adapter, ImportReport, cfg, register
from hydra_etudes.projet import workflow as wf
from hydra_etudes.projet.model import Project
from hydra_etudes.projet.repository import ProjectError, ProjectRepository


@dataclass(frozen=True)
class Point:
    n: str
    x: float
    y: float
    z: float
    code: str = ""


def _plain(word: str) -> str:
    w = unicodedata.normalize("NFKD", word.strip().lower())
    return "".join(ch for ch in w if not unicodedata.combining(ch)).replace("°", "")


def _split(line: str, sep: str) -> list[str]:
    return line.split() if sep == " " else [t.strip() for t in line.split(sep)]


def find_separator(lines: Sequence[str]) -> str:
    seps = cfg()["survey"]["separators"]
    sample = [ln for ln in lines if ln.strip()][:20]
    for sep in seps:
        counts = {len(_split(ln, sep)) for ln in sample}
        if len(counts) == 1 and next(iter(counts)) >= 4:
            return sep
    for sep in seps:  # ragged files (some rows with a code): at least 4 fields everywhere
        if sample and all(len(_split(ln, sep)) >= 4 for ln in sample):
            return sep
    raise ProjectError(
        "séparateur introuvable : attendu N, X, Y, Z par ligne "
        "(point-virgule, virgule, tabulation ou espaces)"
    )


def _num(text: str, sep: str) -> float:
    t = text.strip()
    if sep != "," and cfg()["survey"]["decimal_comma"]:
        t = t.replace(",", ".")
    return float(t)


def parse_points(text: str, name: str = "levé") -> tuple[list[Point], list[str]]:
    """Points of a survey file; ProjectError listing every bad line."""
    sc = cfg()["survey"]
    lines = [ln.rstrip("\r") for ln in text.splitlines()]
    sep = find_separator(lines)
    rows = [(i, _split(ln, sep)) for i, ln in enumerate(lines, start=1) if ln.strip()]
    order = ["n", "x", "y", "z", "code"]
    cols = {k: j for j, k in enumerate(order)}
    notes: list[str] = []
    first = rows[0][1] if rows else []
    try:
        _num(first[1], sep), _num(first[2], sep)
        header = False
    except (ValueError, IndexError):
        header = True
    if header:
        words = [_plain(w) for w in first]
        cols = {}
        for key, names in sc["columns"].items():
            j = next((j for j, w in enumerate(words) if w in names), None)
            if j is not None:
                cols[key] = j
        missing = [k for k in ("x", "y", "z") if k not in cols]
        if missing:
            raise ProjectError(
                f"{name} : colonne(s) {', '.join(missing).upper()} introuvable(s) "
                f"dans l'en-tête {first}"
            )
        rows = rows[1:]
        notes.append(
            f"en-tête lu : {', '.join(f'{k.upper()}={first[j]}' for k, j in cols.items())}"
        )
    if len(rows) > int(sc["max_points"]):
        raise ProjectError(f"{name} : {len(rows)} points, plus que {sc['max_points']}")
    points: list[Point] = []
    errors: list[str] = []
    seen: dict[str, int] = {}
    for i, f in rows:
        try:
            x, y, z = (_num(f[cols[k]], sep) for k in ("x", "y", "z"))
        except (ValueError, IndexError):
            errors.append(f"ligne {i} : X, Y, Z non numériques ({sep.join(f)!r})")
            continue
        n = f[cols["n"]].strip() if "n" in cols and cols["n"] < len(f) else str(len(points) + 1)
        code = f[cols["code"]].strip() if "code" in cols and cols["code"] < len(f) else ""
        if n in seen:
            errors.append(f"ligne {i} : point {n!r} déjà lu ligne {seen[n]}")
            continue
        seen[n] = i
        points.append(Point(n, x, y, z, code))
    if errors:
        raise ProjectError([f"{name} : {e}" for e in errors[:50]])
    if not points:
        raise ProjectError(f"{name} : aucun point")
    return points, notes


def summary(points: Sequence[Point]) -> dict[str, tuple[float, str]]:
    xs, ys, zs = ([getattr(p, a) for p in points] for a in "xyz")
    return {
        "nb_points": (len(points), ""),
        "z_min": (min(zs), "m"),
        "z_max": (max(zs), "m"),
        "emprise_x": (max(xs) - min(xs), "m"),
        "emprise_y": (max(ys) - min(ys), "m"),
    }


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _plain(Path(name).stem)).strip("_")[:30] or "leve"


def survey_files(repo: ProjectRepository, p: Project) -> list[Path]:
    folder = cfg()["survey"]["folder"]
    return [repo.inputs(p.id) / f.path for f in p.files if f.path.startswith(f"{folder}/")]


def read_file(path: Path) -> list[Point]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    return parse_points(text, path.name)[0]


@register
class SurveyPoints(Adapter):
    key = "points_topo"

    def read(self, repo: ProjectRepository, p: Project, path: Path, **options: Any) -> ImportReport:
        sc = cfg()["survey"]
        name = Path(options.get("name") or path.name).name
        raw = Path(path).read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
        points, notes = parse_points(text, name)
        taken = {f.path for f in p.files}
        dest, k = f"{sc['folder']}/{name}", 2
        while dest in taken:  # a new survey of the same name is kept beside the first one
            dest, k = f"{sc['folder']}/{Path(name).stem}-{k}{Path(name).suffix}", k + 1
        p, added = repo.add_file(p, Path(path), dest=dest, kind="survey", source=name)
        name = Path(dest).name
        rep = ImportReport(p, changed=list(added))
        s = slug(name)
        for key, (v, unit) in summary(points).items():
            item = {"value": v, "unit": unit, "origin": "imported", "source": name}
            rep.project = wf.set_value(rep.project, f"data.{sc['block']}.{s}_{key}", item)
            rep.changed.append(f"data.{sc['block']}.{s}_{key}")
        rep.messages += [f"{len(points)} point(s) lu(s) dans {name}", *notes]
        return rep

    def write(
        self, repo: ProjectRepository, p: Project, folder: Path, **options: Any
    ) -> list[Path]:
        sc = cfg()["survey"]
        files = survey_files(repo, p)
        if not files:
            raise ProjectError(
                "aucun levé topographique dans le projet (importer un fichier de points)"
            )
        out: list[Path] = []
        for f in files:
            pts = read_file(f)
            stem = Path(folder) / f"{Path(f).stem}-points"
            csv = stem.with_suffix(".csv")
            csv.write_text(
                "N;X;Y;Z;code\n"
                + "".join(f"{q.n};{q.x:.3f};{q.y:.3f};{q.z:.3f};{q.code}\n" for q in pts),
                encoding="utf-8",
            )
            out.append(csv)
            doc = ezdxf.new("R2010", setup=True)
            doc.layers.add(sc["dxf_layer"])
            msp = doc.modelspace()
            h = float(sc["dxf_text_height_m"])
            for q in pts:
                msp.add_point((q.x, q.y, q.z), dxfattribs={"layer": sc["dxf_layer"]})
                msp.add_text(
                    f"{q.n} {q.z:.2f}",
                    height=h,
                    dxfattribs={
                        "layer": sc["dxf_layer"],
                        "insert": (q.x + h / 2, q.y + h / 2, q.z),
                    },
                )
            dxf = stem.with_suffix(".dxf")
            doc.saveas(dxf)
            out.append(dxf)
            if p.epsg:
                from hydra_etudes.m10_reseau.geo import to_wgs84

                ll = to_wgs84([(q.x, q.y) for q in pts], int(p.epsg))
                gj = {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [lo, la, q.z]},
                            "properties": {"n": q.n, "x": q.x, "y": q.y, "z": q.z, "code": q.code},
                        }
                        for q, (lo, la) in zip(pts, ll, strict=True)
                    ],
                }
                g = stem.with_suffix(".geojson")
                g.write_text(json.dumps(gj, ensure_ascii=False), encoding="utf-8")
                out.append(g)
        return out
