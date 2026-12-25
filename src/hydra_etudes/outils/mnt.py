"""Ground elevations from Copernicus GLO-30 on the AWS open data bucket: no account, no key.

Only the needed blocks of the remote GeoTIFF are read (HTTP Range). The window is written in the
grid cache of the elevation checks (M11 / M13), so the map editor finds it again without Internet.
"""

from __future__ import annotations

import io
import math
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep import elevation as dem
from hydra_etudes.outils.base import Entree, Outil, OutilError, Resultat, Tableau, register
from hydra_etudes.trace import CalcStep, step

Bbox = tuple[float, float, float, float]  # south, north, west, east
Opener = Callable[[str], io.BufferedIOBase]


class HttpFile(io.RawIOBase):
    """Read-only seekable view of a remote file, one HTTP Range request per read."""

    def __init__(self, url: str, timeout_s: float, user_agent: str) -> None:
        self.url, self.timeout, self.pos = url, timeout_s, 0
        self.headers = {"User-Agent": user_agent}
        req = urllib.request.Request(url, headers=self.headers, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout_s) as r:  # noqa: S310 - https of config
            self.size = int(r.headers["Content-Length"])

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        self.pos = {0: 0, 1: self.pos, 2: self.size}[whence] + offset
        return self.pos

    def readinto(self, buffer: Any) -> int:
        end = min(self.pos + len(buffer), self.size) - 1
        if end < self.pos:
            return 0
        req = urllib.request.Request(self.url, headers={**self.headers, "Range": f"bytes={self.pos}-{end}"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:  # noqa: S310
            data = r.read()
        buffer[: len(data)] = data
        self.pos += len(data)
        return len(data)


def tile_name(lat: int, lon: int, pattern: str) -> str:
    """Name of the 1° tile whose south-west corner is (lat, lon)."""
    return pattern.format(ns="N" if lat >= 0 else "S", lat=abs(lat), ew="E" if lon >= 0 else "W",
                          lon=abs(lon))  # fmt: skip


def read_window(f: Any, r0: int, r1: int, c0: int, c1: int) -> np.ndarray:
    """Rows r0..r1-1, columns c0..c1-1 of the first page: only the blocks that hold them."""
    import tifffile

    out = np.full((r1 - r0, c1 - c0), np.nan)
    with tifffile.TiffFile(f) as tif:
        page = tif.pages[0]
        h, w = page.shape
        th, tw = (page.tilelength, page.tilewidth) if page.is_tiled else (page.rowsperstrip, w)
        across = math.ceil(w / tw)
        for br in range(r0 // th, (r1 - 1) // th + 1):
            for bc in range(c0 // tw, (c1 - 1) // tw + 1):
                i = br * across + bc
                f.seek(page.dataoffsets[i])
                block = page.decode(f.read(page.databytecounts[i]), i)[0]
                if block is None:
                    continue
                z = np.asarray(block, dtype=float).reshape(block.shape[-3:-1])
                y, x = br * th, bc * tw
                a, b = max(r0, y), min(r1, y + z.shape[0], h)
                p, q = max(c0, x), min(c1, x + z.shape[1], w)
                if a < b and p < q:
                    out[a - r0 : b - r0, p - c0 : q - c0] = z[a - y : b - y, p - x : q - x]
    return out


def fetch(bbox: Bbox, settings: dict[str, Any], opener: Opener | None = None) -> dem.Grid:
    """Grid of the box, assembled from the 1° tiles it touches. Cell centres are on multiples of
    1/3600° (pixel-is-point), row 0 of a tile on its north edge. NaN where no tile exists (sea)."""
    n = int(settings["cells_per_degree"])
    south, north, west, east = bbox
    if max(abs(south), abs(north)) > settings["lat_max_deg"]:
        raise OutilError(f"latitude au-delà de {settings['lat_max_deg']:g}° : grille non lue")
    # integer coordinates of the centres: row = -lat x n (southward), column = lon x n
    r0, r1 = math.floor(-north * n), math.ceil(-south * n)
    c0, c1 = math.floor(west * n), math.ceil(east * n)
    z = np.full((r1 - r0 + 1, c1 - c0 + 1), np.nan)
    open_ = opener or (lambda url: io.BufferedReader(
        HttpFile(url, settings["timeout_s"], settings["user_agent"]), settings["block_bytes"]))  # fmt: skip
    found = 0
    for tr in range(r0 // n, r1 // n + 1):  # tile rows: north edge at latitude -tr
        for tc in range(c0 // n, c1 // n + 1):
            name = tile_name(-tr - 1, tc, settings["name"])
            a, b = max(r0, tr * n), min(r1 + 1, (tr + 1) * n)
            p, q = max(c0, tc * n), min(c1 + 1, (tc + 1) * n)
            try:
                with open_(settings["url"].format(name=name)) as f:
                    w = read_window(f, a - tr * n, b - tr * n, p - tc * n, q - tc * n)
            except urllib.error.HTTPError as exc:
                exc.close()
                if exc.code in (403, 404):  # no tile: sea, or outside the public coverage
                    continue
                raise OutilError(f"Le service d'altitude a répondu HTTP {exc.code}. Réessayer plus tard.") from None
            except (urllib.error.URLError, TimeoutError, OSError):
                raise OutilError("Le service d'altitude n'a pas pu être joint (pas de connexion Internet ?).") from None
            z[a - r0 : b - r0, p - c0 : q - c0] = w
            found += 1
    if not found:
        raise OutilError("Aucune donnée d'altitude pour cette zone (mer, ou coordonnées inversées ?).")
    return dem.Grid(x0=c0 / n, y_top=-r0 / n, dx=1 / n, dy=1 / n, z=z)


def aaigrid(g: dem.Grid, nodata: float = -9999.0) -> str:
    """ESRI ASCII text of a square-cell grid (format of the elevation cache)."""
    nr, nc = g.shape
    head = (f"ncols {nc}\nnrows {nr}\nxllcenter {g.x0!r}\nyllcenter {g.y_top - (nr - 1) * g.dy!r}\n"
            f"cellsize {g.dx!r}\nNODATA_value {nodata:g}\n")  # fmt: skip
    z = np.where(np.isnan(g.z), nodata, g.z)
    return head + "\n".join(" ".join(f"{v:.3f}" for v in row) for row in z) + "\n"


def grid_for(points: Sequence[tuple[float, float]], cache_dir: Path | None = None,
             opener: Opener | None = None) -> tuple[dem.Grid, bool]:  # fmt: skip
    """(grid covering the (lat, lon) points, read from the cache?)."""
    from hydra_etudes.m11_etude_aep import studio as m11

    if not points:
        raise OutilError("Aucun point : donner au moins une latitude et une longitude")
    e = load_config("etude_aep")["studio"]["map"]["elevation"]
    bbox = dem.request_bbox(points, e["margin_deg"], e["bbox_round_deg"])
    if max(bbox[1] - bbox[0], bbox[3] - bbox[2]) > e["max_bbox_deg"]:
        raise OutilError(f"Zone trop grande (plus de {e['max_bbox_deg']:g}° de côté) : un point est-il très loin des autres ?")
    folder = cache_dir if cache_dir is not None else m11.dem_cache_dir(e)
    name = dem.cache_name(e["dataset"], bbox)
    hit = dem.find_cached(folder, e["dataset"], name, points)
    if hit is not None:
        return hit[1], True
    try:
        grid = fetch(bbox, load_config("outils")["outils"]["mnt"]["settings"], opener)
    except ImportError:
        raise OutilError("Bibliothèques absentes : pip install -e .[outils]") from None
    try:
        dem.write_cache(folder / name, aaigrid(grid))
    except OSError:
        pass  # the grid is used anyway
    return grid, False


def parse_points(text: str) -> list[tuple[str, float, float]]:
    """Lines « lat ; lon » or « nom ; lat ; lon » (decimal comma accepted with ';')."""
    out, errors = [], []
    for i, line in enumerate((x.strip() for x in text.splitlines()), start=1):
        if not line:
            continue
        parts = [p.strip() for p in (line.split(";") if ";" in line else line.replace(",", " ").split())]
        name = parts.pop(0) if len(parts) == 3 else f"point {i}"
        try:
            lat, lon = (float(p.replace(",", ".")) for p in parts)
        except ValueError:
            errors.append(f"ligne {i} : « {line} » n'est pas « latitude ; longitude »")
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            errors.append(f"ligne {i} : latitude ou longitude impossible")
            continue
        out.append((name, lat, lon))
    if errors:
        raise OutilError(errors)
    return out


def _network_points(path: Path) -> list[tuple[str, float, float, float | None]]:
    from hydra_etudes.m13_reseau.outputs import load_input

    try:
        p, _ = load_input(path)
    except (ValueError, FileNotFoundError) as exc:
        raise OutilError(str(exc)) from None
    out = []
    for n in p.nodes.values():
        if n.point.lat is not None and n.point.lon is not None:
            z = n.props.get("elevation_m")
            out.append((n.name, n.point.lat, n.point.lon, None if z is None else float(z.value)))
    if not out:
        raise OutilError("Réseau sans coordonnées géographiques : indiquer son système (EPSG) à l'import")
    return out


@register
class Mnt(Outil):
    id = "mnt"
    cache_dir: Path | None = None  # tests; default = the cache of the elevation checks
    opener: Opener | None = None

    def run(self, e: Entree) -> Resultat:
        text = str(e.values.get("points") or "")
        pts: list[tuple[str, float, float, float | None]] = [(*p, None) for p in parse_points(text)]
        if not pts and e.file is not None:
            pts = _network_points(e.file)
        grid, cached = grid_for([(p[1], p[2]) for p in pts], self.cache_dir, self.opener)
        ecfg = load_config("etude_aep")["studio"]["map"]["elevation"]
        steps: list[CalcStep] = []
        rows, missing = [], []
        for i, (name, lat, lon, known) in enumerate(pts, start=1):
            read = grid.sample(lat, lon, "bilinear")
            if read is None:
                missing.append(name)
                rows.append([name, lat, lon, None, known, None])
                continue
            s = step(f"OUT.MNT.{i}", f"Altitude du terrain, {name}",
                     "z = (1-u) * ((1-t) * z_00 + t * z_10) + u * ((1-t) * z_01 + t * z_11)", read,
                     lambda z_00, z_10, z_01, z_11, t, u: (1 - u) * ((1 - t) * z_00 + t * z_10)
                     + u * ((1 - t) * z_01 + t * z_11), "m", "Copernicus GLO-30 (AWS)",
                     section="Altitudes")  # fmt: skip
            steps.append(s)
            z = float(s.value)
            rows.append([name, lat, lon, round(z, 1), known, None if known is None else round(z - known, 1)])
        got = [r[3] for r in rows if r[3] is not None]
        resume = [f"{len(got)} altitude(s) lue(s)" + (f", de {min(got):.0f} à {max(got):.0f} m." if got else ".")]
        gaps = [abs(r[5]) for r in rows if r[5] is not None]
        if gaps:
            limit = float(ecfg["elevation_diff_warn_m"])
            n = sum(g > limit for g in gaps)
            resume.append(f"Écart moyen avec les cotes du réseau : {sum(gaps) / len(gaps):.1f} m ; {n} nœud(s) à plus de {limit:g} m.")
        notes = [self.settings["note"], ecfg["attribution"].split(", distribué par")[0] + "."]
        if missing:
            notes.insert(0, f"Sans altitude : {', '.join(missing)}")
        if cached:
            notes.append("Grille déjà en cache : aucune demande Internet.")
        cols = ["Point", "Latitude", "Longitude", "Terrain (m)", "Cote du réseau (m)", "Écart (m)"]
        return Resultat(self.id, self.conf["label"], resume, steps, [Tableau("Altitudes", cols, rows)], notes)
