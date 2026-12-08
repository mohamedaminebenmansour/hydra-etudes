"""Optional elevation check of the placed nodes (spec_M11 §4): ground elevation read on a DEM
(Copernicus GLO-30 from the OpenTopography API) vs the elevation of the study.

Display only, never blocking: the steps carry no Check (like M11.MAP.L), so the check counts of
the study do not change. Settings: config etude_aep.yaml `studio.map.elevation`.

- `parse_aaigrid`: ESRI ASCII grid (outputFormat=AAIGrid of the API), read with numpy only.
- `Grid.sample`: bilinear (4 cell centres around the point) or nearest (closest cell centre).
- `request_bbox`, `cache_name`, `find_cached`: box of the nodes rounded outward = cache key.
- `fetch_dem`: the only outside request (urllib); the API key is never written anywhere:
  `redact` removes it from any text before it can leave this module.
"""

from __future__ import annotations

import io
import math
import os
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, quote_plus, urlencode

import numpy as np

from hydra_etudes.trace import CalcStep, step

REFERENCE = "etude_aep.studio.map.elevation"
GRID_SUFFIX = ".asc"
EPS = 1e-9  # tolerance on the position inside the grid (degrees), float rounding only


@dataclass(frozen=True)
class Grid:
    """Regular lat/lon grid. `z[r, c]`: row 0 = north. Cell centres: lon = x0 + c dx,
    lat = y_top - r dy. NaN = no data."""

    x0: float  # longitude of the centre of column 0
    y_top: float  # latitude of the centre of row 0 (north)
    dx: float
    dy: float
    z: np.ndarray

    @property
    def shape(self) -> tuple[int, int]:
        return self.z.shape  # type: ignore[return-value]

    def _frac(self, lat: float, lon: float) -> tuple[float, float]:
        """(column, row) of the point in cell-centre units."""
        return (lon - self.x0) / self.dx, (self.y_top - lat) / self.dy

    def covers(self, lat: float, lon: float) -> bool:
        """Inside the lattice of the cell centres (the four neighbours of a bilinear read exist)."""
        nr, nc = self.shape
        fc, fr = self._frac(lat, lon)
        return -EPS <= fc <= nc - 1 + EPS and -EPS <= fr <= nr - 1 + EPS

    def sample(self, lat: float, lon: float, method: str) -> dict[str, float] | None:
        """Inputs of the read at (lat, lon): bilinear {z_00, z_10, z_01, z_11, t, u}
        (00 = north-west centre, 10 = east of it, 01 = south of it; t eastward, u southward,
        both 0..1) or nearest {z_ij}. None outside the grid or on a no-data cell."""
        if not self.covers(lat, lon):
            return None
        nr, nc = self.shape
        fc, fr = self._frac(lat, lon)
        fc, fr = min(max(fc, 0.0), nc - 1.0), min(max(fr, 0.0), nr - 1.0)
        if method == "nearest":
            z = float(self.z[int(math.floor(fr + 0.5)), int(math.floor(fc + 0.5))])
            return None if math.isnan(z) else {"z_ij": z}
        if method != "bilinear":
            raise ValueError(f"sampling inconnu : {method!r} (bilinear ou nearest)")
        if nr < 2 or nc < 2:
            return None
        c0, r0 = min(int(math.floor(fc)), nc - 2), min(int(math.floor(fr)), nr - 2)
        z = self.z
        out = {
            "z_00": float(z[r0, c0]),
            "z_10": float(z[r0, c0 + 1]),
            "z_01": float(z[r0 + 1, c0]),
            "z_11": float(z[r0 + 1, c0 + 1]),
        }
        if any(math.isnan(v) for v in out.values()):
            return None
        return {**out, "t": fc - c0, "u": fr - r0}


def parse_aaigrid(text: str) -> Grid:
    """ESRI ASCII grid: header `key value` lines (ncols, nrows, xllcorner | xllcenter,
    yllcorner | yllcenter, cellsize | dx + dy, optional nodata_value), then nrows x ncols values,
    north row first. ValueError when it is not one."""
    lines = text.splitlines()
    head: dict[str, float] = {}
    i = 0
    while i < len(lines):
        parts = lines[i].split()
        if not parts:
            i += 1
            continue
        try:
            float(parts[0])
            break  # first data line
        except ValueError:
            pass
        if len(parts) != 2:
            raise ValueError(f"en-tête AAIGrid illisible, ligne {i + 1}")
        head[parts[0].lower()] = float(parts[1])
        i += 1
    for key in ("ncols", "nrows"):
        if key not in head or head[key] < 1 or head[key] != int(head[key]):
            raise ValueError(f"en-tête AAIGrid : {key} manquant ou invalide")
    nc, nr = int(head["ncols"]), int(head["nrows"])
    if "cellsize" in head:
        dx = dy = head["cellsize"]
    elif "dx" in head and "dy" in head:
        dx, dy = head["dx"], head["dy"]
    else:
        raise ValueError("en-tête AAIGrid : cellsize (ou dx, dy) manquant")
    if not (dx > 0 and dy > 0):
        raise ValueError("en-tête AAIGrid : taille de cellule invalide")
    if "xllcorner" in head:
        x0 = head["xllcorner"] + dx / 2.0
    elif "xllcenter" in head:
        x0 = head["xllcenter"]
    else:
        raise ValueError("en-tête AAIGrid : xllcorner manquant")
    if "yllcorner" in head:
        y_bottom = head["yllcorner"] + dy / 2.0
    elif "yllcenter" in head:
        y_bottom = head["yllcenter"]
    else:
        raise ValueError("en-tête AAIGrid : yllcorner manquant")
    try:
        values = np.array(" ".join(lines[i:]).split(), dtype=float)
    except ValueError:
        raise ValueError("valeurs AAIGrid non numériques") from None
    if values.size != nr * nc:
        raise ValueError(f"AAIGrid : {values.size} valeurs pour {nr} x {nc}")
    z = values.reshape(nr, nc)
    if "nodata_value" in head:
        z = np.where(z == head["nodata_value"], np.nan, z)
    return Grid(x0=x0, y_top=y_bottom + (nr - 1) * dy, dx=dx, dy=dy, z=z)


def grid_text(payload: bytes) -> str:
    """Body of the API -> text of the grid (a zip holding one .asc file is accepted too)."""
    if payload[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(GRID_SUFFIX)]
            if len(names) != 1:
                raise ValueError("archive sans grille .asc unique")
            payload = z.read(names[0])
    return payload.decode("ascii")


def request_bbox(
    points: Sequence[tuple[float, float]], margin_deg: float, round_deg: float
) -> tuple[float, float, float, float]:
    """(south, north, west, east) of the (lat, lon) points + margin, rounded outward to
    `round_deg` (cache key: nearby placements ask for the same box)."""
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]

    def down(x: float) -> float:
        return round(math.floor(round(x / round_deg, 9)) * round_deg, 9)

    def up(x: float) -> float:
        return round(math.ceil(round(x / round_deg, 9)) * round_deg, 9)

    return (
        down(min(lats) - margin_deg),
        up(max(lats) + margin_deg),
        down(min(lons) - margin_deg),
        up(max(lons) + margin_deg),
    )


def cache_name(dataset: str, bbox: tuple[float, float, float, float]) -> str:
    """File name of a grid: dataset + rounded box only (never the key)."""
    s, n, w, e = bbox
    return f"{dataset}_S{s:+.4f}_N{n:+.4f}_W{w:+.4f}_E{e:+.4f}{GRID_SUFFIX}"


def find_cached(
    cache_dir: Path, dataset: str, name: str, points: Sequence[tuple[float, float]]
) -> tuple[Path, Grid] | None:
    """A cached grid of the dataset that covers every point: the file of this box first, then any
    other one (a larger box asked before). Unreadable files are skipped."""
    if not cache_dir.is_dir():
        return None
    files = [cache_dir / name] + sorted(
        p for p in cache_dir.glob(f"{dataset}_*{GRID_SUFFIX}") if p.name != name
    )
    for path in files:
        if not path.is_file():
            continue
        try:
            grid = parse_aaigrid(path.read_text(encoding="ascii"))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if all(grid.covers(lat, lon) for lat, lon in points):
            return path, grid
    return None


def write_cache(path: Path, text: str) -> None:
    """Atomic write (temporary file in the same folder, then os.replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".dem-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="ascii", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def request_url(
    cfg: Mapping[str, object], bbox: tuple[float, float, float, float], key: str
) -> str:
    """Address of the API for the box. Holds the key: never log, store or return it."""
    s, n, w, e = bbox
    query = urlencode({
        "demtype": cfg["dataset"],
        "south": f"{s:.6f}",
        "north": f"{n:.6f}",
        "west": f"{w:.6f}",
        "east": f"{e:.6f}",
        "outputFormat": cfg["output_format"],
        "API_Key": key,
    })  # fmt: skip
    return f"{cfg['api_url']}?{query}"


def fetch_dem(url: str, timeout_s: float, user_agent: str) -> bytes:
    """The outside request (tests replace this function). HTTP status other than 200 = HTTPError."""
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 (https address of the config)
        return resp.read()


def redact(text: str, key: str) -> str:
    """`text` without the key (plain and URL-encoded forms)."""
    if not key:
        return text
    for form in {key, quote(key, safe=""), quote_plus(key)}:
        text = text.replace(form, "***")
    return text


BILINEAR_FORMULA = (
    "z_DEM = (1 - t) * (1 - u) * z_00 + t * (1 - u) * z_10 + (1 - t) * u * z_01 + t * u * z_11"
)
NEAREST_FORMULA = "z_DEM = z_ij"


def bilinear(z_00: float, z_10: float, z_01: float, z_11: float, t: float, u: float) -> float:
    """Bilinear read between the 4 cell centres (inputs of `Grid.sample`)."""
    return (1 - t) * (1 - u) * z_00 + t * (1 - u) * z_10 + (1 - t) * u * z_01 + t * u * z_11


def nearest(z_ij: float) -> float:
    return z_ij


def read_method(method: str) -> tuple[str, Callable[..., float], str]:
    """(formula, function, French note) of a DEM read: shared by M11 and m13_reseau.elevation."""
    if method == "nearest":
        return NEAREST_FORMULA, nearest, "Centre de cellule le plus proche du nœud."
    return (
        BILINEAR_FORMULA,
        bilinear,
        "Interpolation bilinéaire entre les 4 centres de cellule autour du nœud : "
        "00 = nord-ouest, "
        "10 = à l'est, 01 = au sud ; t vers l'est, u vers le sud (0 à 1).",
    )


def dem_steps(
    node: str,
    inputs: Mapping[str, float],
    z_study: float,
    method: str,
    dataset_label: str,
    warn_m: float,
) -> tuple[float, float, list[CalcStep]]:
    """Steps M11.MAP.DEM.N<node> (elevation read on the DEM) and M11.MAP.DEMDIFF.N<node>
    (DEM - study). No Check: display only."""
    formula, func, note = read_method(method)
    s_dem = step(
        f"M11.MAP.DEM.N{node}",
        f"Altitude du sol au nœud {node} lue sur le MNT {dataset_label}",
        formula,
        dict(inputs),
        func,
        "m",
        f"{REFERENCE}.sampling = {method}; {REFERENCE}.dataset",
        section="M11 §4",
        note=note,
    )
    z_dem = float(s_dem.value)
    s_diff = step(
        f"M11.MAP.DEMDIFF.N{node}",
        f"Écart entre l'altitude du MNT et l'altitude de l'étude, nœud {node}",
        "dz = z_DEM - z_etude",
        {"z_DEM": z_dem, "z_etude": z_study},
        lambda z_DEM, z_etude: z_DEM - z_etude,
        "m",
        f"nodes.csv elev_m; {REFERENCE}.elevation_diff_warn_m",
        section="M11 §4",
        note=f"Affichage seulement : orange si |dz| > {warn_m:g} m, aucun résultat n'en dépend.",
    )
    return z_dem, float(s_diff.value), [s_dem, s_diff]
