"""Nodes placed on the map (spec_M11 §4, tool « Placer les nœuds »): drawn length of a pipe and the
file nodes_xy.csv.

- `drawn_length`: great-circle (haversine) distance between the two placed ends of a pipe, compared
  with the length of the study (pipes.csv). Display only: no result of the study depends on it, so
  the steps carry no Check (the orange flag is a warning of the map, threshold from the config).
- `check_placement` / `write_coordinates`: validation of what the Studio sends and atomic writing.
"""

from __future__ import annotations

import csv
import io
import math
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from hydra_etudes.trace import CalcStep, step

COORD_COLUMNS = ("node", "lat", "lon", "placed_by", "date")
LAT_RANGE = (-90.0, 90.0)  # WGS 84 definition, not an engineering coefficient
LON_RANGE = (-180.0, 180.0)
REFERENCE = "etude_aep.studio.map.placement"


class DrawnLength(BaseModel):
    pipe: str
    length_m: float  # drawn on the map (haversine)
    real_m: float  # length of the study (pipes.csv)
    diff_pct: float  # (drawn - real) / real x 100
    warn: bool  # |diff_pct| > threshold


class Placed(BaseModel):
    """One row of nodes_xy.csv."""

    node: str
    lat: float
    lon: float
    placed_by: str
    date: str


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float, radius_m: float) -> float:
    """Great-circle distance (m) between two WGS 84 points in degrees, sphere of `radius_m`."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * radius_m * math.asin(math.sqrt(min(1.0, a)))


def drawn_length(
    pipe: str,
    a: tuple[float, float],
    b: tuple[float, float],
    real_m: float,
    radius_m: float,
    warn_pct: float,
) -> tuple[DrawnLength, list[CalcStep]]:
    """`a`, `b` = (lat, lon) of the two ends; `real_m` = length of the study (> 0)."""
    s_len = step(
        f"M11.MAP.L.P{pipe}",
        f"Longueur dessinée du tronçon {pipe} (grand cercle entre les deux nœuds placés)",
        "L_map = 2 * R * asin(sqrt(sin((phi_2 - phi_1) / 2)^2 + cos(phi_1) * cos(phi_2) "
        "* sin((lambda_2 - lambda_1) / 2)^2))",
        {"R": radius_m, "phi_1": a[0], "lambda_1": a[1], "phi_2": b[0], "lambda_2": b[1]},
        lambda R, phi_1, lambda_1, phi_2, lambda_2: haversine_m(
            phi_1, lambda_1, phi_2, lambda_2, R
        ),
        "m",
        f"{REFERENCE}.earth_radius_m (haversine, angles in degrees)",
        section="M11 §4",
    )
    length = float(s_len.value)
    s_diff = step(
        f"M11.MAP.DIFF.P{pipe}",
        f"Écart entre la longueur dessinée et la longueur de l'étude, tronçon {pipe}",
        "e = (L_map - L) / L * 100",
        {"L_map": length, "L": real_m},
        lambda L_map, L: (L_map - L) / L * 100.0,
        "%",
        f"pipes.csv length_m; {REFERENCE}.length_diff_warn_pct",
        section="M11 §4",
        note=f"Affichage seulement : orange si |e| > {warn_pct:g} %, aucun résultat n'en dépend.",
    )
    diff = float(s_diff.value)
    result = DrawnLength(
        pipe=pipe, length_m=length, real_m=real_m, diff_pct=diff, warn=abs(diff) > warn_pct
    )
    return result, [s_len, s_diff]


def drawn_lengths(
    pipes: Sequence[Any],
    coords: Mapping[str, tuple[float, float]],
    radius_m: float,
    warn_pct: float,
) -> tuple[dict[str, DrawnLength], list[CalcStep]]:
    """Every pipe (id, from_node, to_node, length_m) whose two ends are placed."""
    out: dict[str, DrawnLength] = {}
    steps: list[CalcStep] = []
    for p in pipes:
        if p.from_node in coords and p.to_node in coords and p.length_m > 0:
            r, s = drawn_length(
                p.id, coords[p.from_node], coords[p.to_node], p.length_m, radius_m, warn_pct
            )
            out[p.id] = r
            steps += s
    return out, steps


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def check_placement(
    payload: Any,
    node_ids: Sequence[str],
    texts: Mapping[str, str],
    placed_by_default: str,
    max_chars: int,
) -> tuple[list[tuple[str, float, float]], str]:
    """Body of POST /nodes_xy -> ([(node, lat, lon)], placed_by); ValueError(list of French
    messages) when anything is wrong (nothing is written then).

    Body: {"nodes": [{"node": "11", "lat": 35.9, "lon": 8.8}, ...], "placed_by": "studio"}."""
    if not isinstance(payload, dict) or not isinstance(payload.get("nodes"), list):
        raise ValueError([texts["body"]])
    errors: list[str] = []
    placed_by = payload.get("placed_by")
    if placed_by is None or (isinstance(placed_by, str) and not placed_by.strip()):
        placed_by = placed_by_default
    elif not isinstance(placed_by, str) or not re.fullmatch(
        rf"\w[\w .'()-]{{0,{max_chars - 1}}}", placed_by.strip()
    ):
        errors.append(texts["placed_by"].format(n=max_chars))
    known = set(node_ids)
    rows: list[tuple[str, float, float]] = []
    seen: set[str] = set()
    for i, item in enumerate(payload["nodes"], start=1):
        if not isinstance(item, dict):
            errors.append(texts["row"].format(i=i))
            continue
        node = item.get("node")
        node = str(node) if _is_number(node) else node
        if not isinstance(node, str) or node not in known:
            errors.append(texts["unknown_node"].format(node=str(node)[:40]))
            continue
        if node in seen:
            errors.append(texts["duplicate_node"].format(node=node))
            continue
        seen.add(node)
        lat, lon = item.get("lat"), item.get("lon")
        bad = False
        for key, value, (lo, hi) in (("lat", lat, LAT_RANGE), ("lon", lon, LON_RANGE)):
            if not _is_number(value):
                errors.append(texts["not_number"].format(node=node, key=key))
                bad = True
            elif not lo <= value <= hi:
                errors.append(texts["out_of_range"].format(node=node, key=key, lo=lo, hi=hi))
                bad = True
        if not bad:
            rows.append((node, float(lat), float(lon)))
    if not errors and not rows:
        errors.append(texts["empty"])
    if errors:
        raise ValueError(errors)
    order = {n: i for i, n in enumerate(node_ids)}
    return sorted(rows, key=lambda r: order[r[0]]), placed_by.strip()


def placed_rows(
    rows: Sequence[tuple[str, float, float]],
    placed_by: str,
    today: str,
    previous: Mapping[str, Placed],
) -> list[Placed]:
    """Rows of the new file: a node at the same place as before keeps its placed_by and date."""
    out = []
    for node, lat, lon in rows:
        old = previous.get(node)
        if old is not None and (old.lat, old.lon) == (lat, lon):
            out.append(old)
        else:
            out.append(Placed(node=node, lat=lat, lon=lon, placed_by=placed_by, date=today))
    return out


def read_placed(path: Path) -> dict[str, Placed]:
    """Rows of an existing nodes_xy.csv that can be read (others are ignored: they are replaced)."""
    if not path.is_file():
        return {}
    out = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            try:
                out[r["node"].strip()] = Placed(
                    node=r["node"].strip(),
                    lat=float(r["lat"]),
                    lon=float(r["lon"]),
                    placed_by=(r.get("placed_by") or "").strip(),
                    date=(r.get("date") or "").strip(),
                )
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
    return out


def write_coordinates(path: Path, rows: Sequence[Placed]) -> None:
    """Write nodes_xy.csv atomically: a temporary file in the same folder, then os.replace
    (a reader sees the old file or the new one, never half a file)."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COORD_COLUMNS)
    for r in rows:
        w.writerow([r.node, repr(r.lat), repr(r.lon), r.placed_by, r.date])
    fd, tmp = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(buf.getvalue())
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
