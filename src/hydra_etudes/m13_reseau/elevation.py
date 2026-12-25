"""Elevations of a network project (spec_M13 §3, step R4).

Priority per node and per interior pipe vertex: survey (profile CSV / DXF of M10) > user > DEM >
missing (ranks: config/network_design.yaml `dem.priority`). A value is never replaced by one of a
lower source; every value keeps its source (`Sourced`) and every change goes to the history.

DEM sources (`DemGrid`):
- a local grid dropped in data/dem/ (`dem.local_dir`): ESRI ASCII grid (AAIGrid, read with numpy by
  m11_etude_aep.elevation.parse_aaigrid, no GDAL), in degrees WGS 84 or in metres in the projected
  CRS of the project (auto-detected, or given); GeoTIFF only when `tifffile` is installed, else a
  French message asks to convert it;
- Copernicus GLO-30 from OpenTopography through the M11 code (key only from the environment
  variable of etude_aep.yaml, file cache data/cache/), asked only when the user asks
  (`allow_fetch`). The key is never printed, logged, returned or written.
Reads: bilinear (or nearest) on the cell centres, the read of M11 (`Grid.sample`, `read_method`).

Pipe profile from the DEM (`pipe_profiles`): a sample every `dem.sample_step_m` along the polyline
-> ground line; pipe line = ground - cover (`design.cover_m`) -> an m10_reseau.profile.Profile
(the structure read by run_profile, slope_blocks, equipment), labelled « profil issu du MNT – à
remplacer par le levé »; `profile_csv` writes it in the M10 CSV format.

Check: a node whose typed elevation (survey / user / import) differs from the DEM by more than
`dem.diff_warn_m` -> warning (traced check). Nodes outside the grid are reported by name and get
no DEM value. Sampling is cached: per grid (memo of the reads), per local file (parsed once) and
per OpenTopography box (file cache of M11).

Functions are pure except the readers of files / the API (`load_local_dem`, `opentopography_dem`).
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, NamedTuple

import numpy as np

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau import geo
from hydra_etudes.m10_reseau.profile import COLUMNS, Profile, ProfilePoint
from hydra_etudes.m11_etude_aep import elevation as dem
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau.topology import Finding, natural_key
from hydra_etudes.trace import CalcStep, make_step, step
from hydra_etudes.trace import check as make_check

SECTION = "M13 §3"
REF = "spec_M13 §3 ; config/network_design.yaml dem"
BY = "MNT"
ROOT = Path(__file__).resolve().parents[3]
GRID_SUFFIXES = (".asc", ".txt")
TIFF_SUFFIXES = (".tif", ".tiff")
END_TOL_M = 1e-3  # profile end: added when farther than 1 mm from the last sample (rounding)

Crs = Literal["wgs84", "project"]
Target = str | tuple[str, int]  # node id, or (pipe id, index of an interior vertex)

GEOTIFF_MISSING = (
    "Fichier GeoTIFF {name} : la bibliothèque tifffile n'est pas installée. Convertir la grille "
    "en ASCII (AAIGrid, .asc), par exemple dans QGIS : Raster > Conversion > Traduire, format "
    "« Arc/Info ASCII Grid », puis la déposer dans {folder}."
)
GEOTIFF_NO_GEO = (
    "Fichier GeoTIFF {name} sans géoréférencement lisible (ModelPixelScale / ModelTiepoint) : "
    "le convertir en ASCII (AAIGrid, .asc)."
)


@dataclass(frozen=True, eq=False)
class DemGrid:
    """A DEM grid and the coordinates it is read with: `wgs84` = (lat, lon) of the points,
    `project` = (y, x) in the projected CRS of the project. `memo` = cache of the reads."""

    grid: dem.Grid
    crs: Crs
    label: str
    method: str = "bilinear"
    memo: dict[tuple[float, float], dict[str, float] | None] = field(
        default_factory=dict, repr=False
    )

    def coords(self, point: m.Point) -> tuple[float, float] | None:
        if self.crs == "wgs84":
            return None if point.lat is None or point.lon is None else (point.lat, point.lon)
        return point.y, point.x

    def read(self, point: m.Point) -> dict[str, float] | None:
        """Inputs of the read at the point ({z_00 ... t, u} or {z_ij}); None outside the grid,
        on a no-data cell or without WGS 84 coordinates for a WGS 84 grid."""
        c = self.coords(point)
        if c is None:
            return None
        if c not in self.memo:
            self.memo[c] = self.grid.sample(c[0], c[1], self.method)
        return self.memo[c]


class Assigned(NamedTuple):
    project: m.Project
    findings: list[Finding]  # dem_mismatch (one per node), outside_dem (one, names listed)
    steps: list[CalcStep]
    outside: list[str]  # names of the nodes (and "P2 sommet 1") outside the grid


class PipeProfile(NamedTuple):
    pipe_id: str
    profile: Profile | None  # None when a sample is outside the grid
    outside: int  # samples outside the grid
    steps: list[CalcStep]
    label: str


def _cfg(cfg: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return cfg or load_config("network_design")


# --------------------------------------------------------------------------- #
# Grids
# --------------------------------------------------------------------------- #


def grid_crs(grid: dem.Grid, cfg: Mapping[str, Any] | None = None) -> Crs:
    """`wgs84` when the cells are small (degrees) and the corners are valid longitudes /
    latitudes, else `project` (metres of the projected CRS of the project)."""
    d = _cfg(cfg)["dem"]
    nr, nc = grid.shape
    west, north = grid.x0 - grid.dx / 2.0, grid.y_top + grid.dy / 2.0
    east, south = west + nc * grid.dx, north - nr * grid.dy
    small = max(grid.dx, grid.dy) <= float(d["wgs84_max_cell_deg"])
    if small and -180.0 <= west and east <= 180.0 and -90.0 <= south and north <= 90.0:
        return "wgs84"
    return "project"


def read_grid(text: str, *, crs: Crs | Literal["auto"] = "auto", label: str = "grille locale",
              cfg: Mapping[str, Any] | None = None) -> DemGrid:  # fmt: skip
    """DemGrid from the text of an AAIGrid (ValueError in French when it is not one)."""
    c = _cfg(cfg)
    grid = dem.parse_aaigrid(text)
    return DemGrid(grid, grid_crs(grid, c) if crs == "auto" else crs, label,
                   c["dem"]["sampling"])  # fmt: skip


def _read_geotiff(path: Path, folder: str) -> dem.Grid:
    try:
        import tifffile  # type: ignore[import-not-found]  # optional, not required
    except ImportError:
        raise ValueError(GEOTIFF_MISSING.format(name=path.name, folder=folder)) from None
    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        z = np.asarray(page.asarray(), dtype=float)
        tags = page.tags
        scale, tie = tags.get("ModelPixelScaleTag"), tags.get("ModelTiepointTag")
        if scale is None or tie is None:
            raise ValueError(GEOTIFF_NO_GEO.format(name=path.name))
        point = int((page.geotiff_tags or {}).get("GTRasterTypeGeoKey", 1)) == 2
        nodata = tags.get("GDAL_NODATA")
        nodata_v = float(str(nodata.value).strip("\x00 ")) if nodata is not None else None
    if z.ndim == 3:
        z = z[0] if z.shape[0] < z.shape[-1] else z[..., 0]
    sx, sy = float(scale.value[0]), float(scale.value[1])
    i, j, _, x, y = (float(v) for v in tie.value[:5])
    if nodata_v is not None:
        z = np.where(z == nodata_v, np.nan, z)
    # pixel-is-area: the tie point is the corner of pixel (i, j); centre of pixel 0 = + half a cell.
    # pixel-is-point (Copernicus tiles): the tie point is already the centre.
    half = 0.0 if point else 0.5
    return dem.Grid(x0=x + (half - i) * sx, y_top=y - (half - j) * sy, dx=sx, dy=sy, z=z)


_LOCAL: dict[tuple[str, int, int, str], DemGrid] = {}


def load_local_dem(path: str | Path, *, crs: Crs | Literal["auto"] = "auto",
                   cfg: Mapping[str, Any] | None = None) -> DemGrid:  # fmt: skip
    """Grid file dropped by the user (AAIGrid .asc, GeoTIFF if tifffile is installed); parsed once
    per file version (cache on path, modification time, size)."""
    c = _cfg(cfg)
    path = Path(path)
    st = path.stat()
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size, crs)
    if key in _LOCAL:
        return _LOCAL[key]
    suffix = path.suffix.lower()
    label = f"grille locale {path.name}"
    if suffix in TIFF_SUFFIXES:
        grid = _read_geotiff(path, c["dem"]["local_dir"])
        out = DemGrid(grid, grid_crs(grid, c) if crs == "auto" else crs, label,
                      c["dem"]["sampling"])  # fmt: skip
    elif suffix in GRID_SUFFIXES:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError(f"Grille {path.name} : fichier texte illisible (UTF-8 / ASCII "
                             "attendu)") from None  # fmt: skip
        try:
            out = read_grid(text, crs=crs, label=label, cfg=c)
        except ValueError as exc:
            raise ValueError(f"Grille {path.name} : {exc}") from None
    else:
        raise ValueError(f"Grille {path.name} : format non lu ({', '.join(GRID_SUFFIXES)}, "
                         f"{', '.join(TIFF_SUFFIXES)} attendus)")  # fmt: skip
    _LOCAL[key] = out
    return out


def local_dem_files(folder: str | Path | None = None,
                    cfg: Mapping[str, Any] | None = None) -> list[Path]:  # fmt: skip
    """Grid files of the DEM folder (data/dem/ by default), sorted by name."""
    base = Path(folder) if folder is not None else ROOT / _cfg(cfg)["dem"]["local_dir"]
    if not base.is_dir():
        return []
    kept = (*GRID_SUFFIXES, *TIFF_SUFFIXES)
    return sorted(p for p in base.iterdir() if p.is_file() and p.suffix.lower() in kept)


NO_WGS84 = ("Projet sans coordonnées WGS 84 : le MNT en ligne ne s'applique pas ; "
            "déposer une grille en coordonnées du projet dans data/dem/.")  # fmt: skip


def wgs84_points(project: m.Project) -> list[tuple[float, float]]:
    """(lat, lon) of every node and vertex that has them."""
    return [(q.lat, q.lon) for q in _all_points(project) if q.lat is not None and q.lon is not None]


def opentopography_dem(
    project: m.Project,
    *,
    allow_fetch: bool = False,
    env: Mapping[str, str] | None = None,
    cache_dir: Path | None = None,
) -> tuple[DemGrid | None, str]:
    """Copernicus GLO-30 around the project through the M11 code: cached grid that covers every
    point, else (only when `allow_fetch`: the user asked) one request. (grid, '') or (None, French
    message). The key comes from the environment only and never leaves this function."""
    from hydra_etudes.m11_etude_aep import studio as m11  # the M11 request, cache and messages

    ecfg = load_config("etude_aep")["studio"]["map"]["elevation"]
    msgs = load_config("ui_fr")["etude_aep"]["elevation_messages"]
    key = m11.api_key(ecfg, env)
    if not key:
        return None, msgs["disabled"]
    points = wgs84_points(project)
    if not points:
        return None, NO_WGS84
    bbox = dem.request_bbox(points, ecfg["margin_deg"], ecfg["bbox_round_deg"])
    if max(bbox[1] - bbox[0], bbox[3] - bbox[2]) > ecfg["max_bbox_deg"]:
        return None, msgs["too_large"].format(deg=ecfg["max_bbox_deg"])
    folder = cache_dir if cache_dir is not None else m11.dem_cache_dir(ecfg)
    file = dem.cache_name(ecfg["dataset"], bbox)
    hit = dem.find_cached(folder, ecfg["dataset"], file, points)
    method = load_config("network_design")["dem"]["sampling"]
    if hit is not None:
        return DemGrid(hit[1], "wgs84", ecfg["dataset_label"], method), ""
    if not allow_fetch:
        return None, ("Grille d'altitude pas encore en cache : demander les altitudes du MNT "
                      "(une requête au service en ligne).")  # fmt: skip
    grid, error = m11._fetch_grid(ecfg, bbox, key, msgs, folder / file)
    if grid is None:
        return None, error
    return DemGrid(grid, "wgs84", ecfg["dataset_label"], method), ""


def _all_points(project: m.Project) -> list[m.Point]:
    pts = [n.point for n in project.nodes.values()]
    for p in project.pipes.values():
        pts += p.vertices[1:-1]
    return pts


# --------------------------------------------------------------------------- #
# Reads (CalcSteps)
# --------------------------------------------------------------------------- #


def read_step(sid: str, title: str, inputs: Mapping[str, float], dg: DemGrid) -> CalcStep:
    """Elevation read on the DEM at one point: formula and function of M11 (`read_method`)."""
    formula, func, note = dem.read_method(dg.method)
    return step(
        sid,
        f"{title} lue sur le MNT {dg.label}",
        formula,
        dict(inputs),
        func,
        "m",
        f"{REF}.sampling = {dg.method}",
        section=SECTION,
        note=note,
    )


def _vertex_label(project: m.Project, pid: str, i: int) -> str:
    return f"{project.pipes[pid].name} sommet {i}"


# --------------------------------------------------------------------------- #
# Assignment with priority
# --------------------------------------------------------------------------- #


def _current(project: m.Project, t: Target) -> m.Sourced | None:
    if isinstance(t, tuple):
        return project.pipes[t[0]].vertices[t[1]].z
    return project.nodes[t].props.get("elevation_m")


def _target_key(t: Target) -> tuple[Any, ...]:
    return natural_key(t if isinstance(t, str) else f"{t[0]}#{t[1]:06d}")


def _check_target(project: m.Project, t: Target) -> None:
    if isinstance(t, tuple):
        pid, i = t
        if pid not in project.pipes:
            raise ValueError(f"Conduite {pid} absente du projet")
        n = len(project.pipes[pid].vertices)
        if not 1 <= i <= n - 2:
            raise ValueError(f"Conduite {project.pipes[pid].name} : sommet {i} hors des sommets "
                             f"intérieurs (1 à {n - 2}) ; la cote d'une extrémité est celle du "
                             "nœud")  # fmt: skip
    elif t not in project.nodes:
        raise ValueError(f"Nœud {t} absent du projet")


def assign_elevations(
    project: m.Project,
    *,
    dem_grid: DemGrid | None = None,
    survey: Mapping[Target, float] | None = None,
    user: Mapping[Target, float] | None = None,
    survey_note: str = "",
    by: str = "engine",
    at: str | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> Assigned:
    """Elevation of every node and interior pipe vertex: best of survey > user > DEM (ranks of
    `dem.priority`), kept when the value already there has a higher source. Targets: node id or
    (pipe id, vertex index). Returns the new project (history appended), the findings (DEM vs
    typed elevation, points outside the grid) and the CalcSteps."""
    c = _cfg(cfg)
    d = c["dem"]
    rank: Mapping[str, int] = d["priority"]
    warn_m = float(d["diff_warn_m"])
    steps: list[CalcStep] = []
    cand: dict[Target, tuple[str, float, str]] = {}
    for src, values, note in (("user", user, ""), ("survey", survey, survey_note)):
        for t, z in (values or {}).items():
            _check_target(project, t)
            if not math.isfinite(float(z)):
                raise ValueError(f"Cote non numérique pour {t}")
            cand[t] = (src, float(z), note)  # survey after user: wins

    dem_z: dict[Target, float] = {}
    outside: list[Target] = []
    if dem_grid is not None:
        targets: list[tuple[Target, m.Point, str, str]] = []
        for nid in sorted(project.nodes, key=natural_key):
            n = project.nodes[nid]
            if n.ends is None:  # an in-line device has no own ground point
                targets.append((nid, n.point, f"M13.DEM.{nid}.z", f"Cote du terrain au nœud "
                                f"{n.name}"))  # fmt: skip
        for pid in sorted(project.pipes, key=natural_key):
            for i, q in enumerate(project.pipes[pid].vertices[1:-1], start=1):
                targets.append(((pid, i), q, f"M13.DEM.{pid}.v{i}.z",
                                f"Cote du terrain, {_vertex_label(project, pid, i)}"))  # fmt: skip
        for t, q, sid, title in targets:
            inputs = dem_grid.read(q)
            if inputs is None:
                outside.append(t)
                continue
            s = read_step(sid, title, inputs, dem_grid)
            steps.append(s)
            dem_z[t] = float(s.value)
            best = cand.get(t)
            if best is None or rank[best[0]] < rank["dem"]:
                cand[t] = ("dem", dem_z[t], f"{sid} ; {dem_grid.label}")

    nodes = dict(project.nodes)
    pipes = dict(project.pipes)
    verts: dict[str, list[m.Point]] = {}
    entries: list[dict[str, Any]] = []
    for t in sorted(cand, key=_target_key):
        src, z, note = cand[t]
        old = _current(project, t)
        if old is not None and (rank.get(old.source, 0) > rank[src]
                                or (old.source == src and old.value == z)):  # fmt: skip
            continue
        sv = m.Sourced(value=z, unit="m", source=src, note=note)  # type: ignore[arg-type]
        if isinstance(t, tuple):
            pid, i = t
            vl = verts.setdefault(pid, list(project.pipes[pid].vertices))
            vl[i] = vl[i].model_copy(update={"z": sv})
            entries.append(m._entry(pid, "set", f"vertices[{i}].z", None if old is None
                                    else old.value, z, src, by, at))  # type: ignore[arg-type]  # fmt: skip
        else:
            n = nodes[t]
            nodes[t] = n.model_copy(update={"props": {**n.props, "elevation_m": sv}})
            entries.append(m._entry(t, "set", "elevation_m", None if old is None else old.value,
                                    z, src, by, at))  # type: ignore[arg-type]  # fmt: skip
    for pid, vl in verts.items():
        pipes[pid] = pipes[pid].model_copy(update={"vertices": vl})
    new = project.model_copy(update={"nodes": nodes, "pipes": pipes,
                                     "history": m._log(project, entries)})  # fmt: skip

    findings: list[Finding] = []
    sev = d["severity"]
    for t, zd in dem_z.items():
        if isinstance(t, tuple):
            continue
        typed = new.nodes[t].props.get("elevation_m")
        if typed is None or typed.source == "dem":
            continue
        n = new.nodes[t]
        zt = float(typed.value)  # type: ignore[arg-type]
        chk = make_check(f"M13.DEM.{t}.dz", f"Écart MNT / cote saisie au nœud {n.name}",
                         "|z_MNT - z_saisie| <= dz_max", abs(zd - zt), warn_m, "m",
                         f"{REF}.diff_warn_m", section=SECTION,
                         note=f"z_MNT = {zd:.2f} m, z_saisie = {zt:.2f} m ({typed.source}) ; "
                         "le MNT est un outil de repérage, pas un levé.")  # fmt: skip
        steps.append(chk)
        if chk.check is not None and not chk.check.ok:
            findings.append(Finding(
                code="dem_mismatch", severity=sev["dem_mismatch"],
                message=f"Nœud {n.name} : cote saisie {zt:.2f} m ({typed.source}), MNT "
                        f"{zd:.2f} m, écart {zd - zt:+.2f} m (plus de {warn_m:g} m)",
                objects=[t], location=(n.point.x, n.point.y),
                fix="Vérifier la cote (erreur de saisie ?) et la position du nœud sur la carte.",
                step=chk))  # fmt: skip
    names = [new.nodes[t].name if isinstance(t, str) else _vertex_label(new, *t) for t in outside]
    if outside:
        ids = sorted({t if isinstance(t, str) else t[0] for t in outside}, key=natural_key)
        limit = int(c["topology"]["max_names_in_message"])
        shown = ", ".join(names[:limit]) + (f"… (+{len(names) - limit})" if len(names) > limit
                                             else "")  # fmt: skip
        chk = make_check("M13.DEM.outside", "Points hors de la grille du MNT",
                         "n_hors_grille <= 0", len(outside), 0, "-", REF, section=SECTION,
                         note=f"Hors de la grille ou cellule sans donnée : {shown}")  # fmt: skip
        steps.append(chk)
        first = outside[0]
        label = dem_grid.label if dem_grid is not None else ""
        q = new.nodes[first].point if isinstance(first, str) else \
            new.pipes[first[0]].vertices[first[1]]  # fmt: skip
        findings.append(Finding(
            code="outside_dem", severity=sev["outside_dem"],
            message=f"{len(outside)} point(s) hors de la grille du MNT {label}"
                    f" (ou cellule sans donnée), aucune cote MNT attribuée : {shown}",
            objects=ids, location=(q.x, q.y),
            fix="Saisir la cote (levé) ou déposer une grille qui couvre ces points dans data/dem/.",
            step=chk))  # fmt: skip
    return Assigned(new, findings, steps, names)


# --------------------------------------------------------------------------- #
# Survey profile (M10) -> node and vertex elevations
# --------------------------------------------------------------------------- #


def _chainages(xy: Sequence[tuple[float, float]]) -> list[float]:
    out = [0.0]
    for a, b in zip(xy, xy[1:], strict=False):
        out.append(out[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    return out


def survey_from_profile(
    project: m.Project, pipe_id: str, profile: Profile, *, reverse: bool = False
) -> tuple[dict[Target, float], list[CalcStep]]:
    """Survey elevations of a pipe from its M10 profile (CSV of import-pl / import-dxf): first
    point = from node (last if `reverse`), last point = to node, interior vertices read on the
    profile at their chainage scaled to the surveyed length (linear between survey points)."""
    if pipe_id not in project.pipes:
        raise ValueError(f"Conduite {pipe_id} absente du projet")
    pipe = project.pipes[pipe_id]
    pts = list(profile.points)
    pk = [p.pk_m for p in pts]
    tn = [p.tn_m for p in pts]
    if reverse:
        pk = [pk[-1] - v for v in reversed(pk)]
        tn = tn[::-1]
    out: dict[Target, float] = {pipe.from_node: tn[0], pipe.to_node: tn[-1]}
    s = _chainages([(q.x, q.y) for q in pipe.vertices])
    steps: list[CalcStep] = []
    for i in range(1, len(pipe.vertices) - 1):
        pk_v = pk[0] + s[i] / s[-1] * (pk[-1] - pk[0])
        k = max(1, min(int(np.searchsorted(pk, pk_v)), len(pk) - 1))
        st = step(f"M13.SURVEY.{pipe_id}.v{i}.z",
                  f"Cote du levé au sommet {i} de {pipe.name}",
                  "z = z_a + (z_b - z_a) * (pk - pk_a) / (pk_b - pk_a)",
                  {"z_a": tn[k - 1], "z_b": tn[k], "pk": pk_v, "pk_a": pk[k - 1], "pk_b": pk[k]},
                  lambda z_a, z_b, pk, pk_a, pk_b: z_a + (z_b - z_a) * (pk - pk_a) / (pk_b - pk_a),
                  "m", f"{REF} ; profil en long M10", section=SECTION,
                  note=f"PK du sommet = PK début + s / L_géom × longueur levée "
                       f"(s = {s[i]:.2f} m)")  # fmt: skip
        out[(pipe_id, i)] = float(st.value)
        steps.append(st)
    return out, steps


# --------------------------------------------------------------------------- #
# Pipe profiles from the DEM -> M10
# --------------------------------------------------------------------------- #


def sample_chainages(length_m: float, step_m: float) -> list[float]:
    """0, ds, 2 ds ... and the end of the pipe (added when farther than 1 mm from the last
    sample, else it replaces it)."""
    if step_m <= 0:
        raise ValueError("Pas d'échantillonnage du MNT : valeur positive attendue")
    n = int(math.floor(length_m / step_m + 1e-9))
    out = [k * step_m for k in range(n + 1)]
    if length_m - out[-1] > END_TOL_M:
        out.append(length_m)
    else:
        out[-1] = length_m if len(out) > 1 else out[-1]
    return out


def _along(xy: Sequence[tuple[float, float]], s_vert: Sequence[float],
           s: float) -> tuple[float, float]:  # fmt: skip
    i = max(1, min(int(np.searchsorted(s_vert, s)), len(s_vert) - 1))
    seg = s_vert[i] - s_vert[i - 1]
    t = 0.0 if seg <= 0 else (s - s_vert[i - 1]) / seg
    (xa, ya), (xb, yb) = xy[i - 1], xy[i]
    return xa + t * (xb - xa), ya + t * (yb - ya)


def pipe_profiles(
    project: m.Project,
    dem_grid: DemGrid,
    *,
    pipe_ids: Sequence[str] | None = None,
    cfg: Mapping[str, Any] | None = None,
) -> list[PipeProfile]:
    """Ground line of each pipe sampled on the DEM every `dem.sample_step_m` along its polyline
    (geometric chainage, from_node -> to_node), pipe line = ground - cover; an M10 Profile."""
    c = _cfg(cfg)
    ds = float(c["dem"]["sample_step_m"])
    cover = float(project.rules.get("cover_m", c["design"]["cover_m"]))
    label = c["dem"]["profile_label"]
    level_ref = load_config("network_criteria")["profile"]["level_reference"]
    ids = sorted(pipe_ids if pipe_ids is not None else project.pipes, key=natural_key)
    plan: list[tuple[str, list[float], list[tuple[float, float]]]] = []
    for pid in ids:
        pipe = project.pipes[pid]
        xy = [(q.x, q.y) for q in pipe.vertices]
        s_vert = _chainages(xy)
        ch = sample_chainages(s_vert[-1], ds)
        plan.append((pid, ch, [_along(xy, s_vert, s) for s in ch]))
    if dem_grid.crs == "wgs84":
        if project.crs_epsg is None:
            raise ValueError("Projet sans système de coordonnées : une grille WGS 84 ne peut pas "
                             "être lue ; donner une grille en coordonnées du projet.")  # fmt: skip
        flat = [p for _, _, pts in plan for p in pts]
        lonlat = iter(geo.to_wgs84(flat, project.crs_epsg) if flat else [])
        points = [[m.Point(x=x, y=y, lon=lo, lat=la) for (x, y), (lo, la) in
                   zip(pts, lonlat, strict=False)] for _, _, pts in plan]  # fmt: skip
    else:
        points = [[m.Point(x=x, y=y) for x, y in pts] for _, _, pts in plan]
    out: list[PipeProfile] = []
    for (pid, ch, _), pts in zip(plan, points, strict=True):
        name = project.pipes[pid].name
        steps: list[CalcStep] = []
        tn: list[float] = []
        n_out = 0
        for k, (s, q) in enumerate(zip(ch, pts, strict=True), start=1):
            inputs = dem_grid.read(q)
            if inputs is None:
                n_out += 1
                continue
            st = read_step(f"M13.DEM.{pid}.s{k}.z", f"Cote du terrain de {name} au PK {s:.2f} m",
                           inputs, dem_grid)  # fmt: skip
            steps.append(st)
            tn.append(float(st.value))
        steps.insert(0, make_step(
            f"M13.DEM.{pid}.n", f"Nombre de points du profil MNT de {name}",
            "n = floor(L / ds) + 1 (+ 1 si L n'est pas un multiple de ds)",
            {"L": ch[-1], "ds": ds}, len(ch), "-", f"{REF}.sample_step_m", section=SECTION,
            note=label))  # fmt: skip
        if n_out:
            out.append(PipeProfile(pid, None, n_out, steps, label))
            continue
        steps.append(step(f"M13.DEM.{pid}.projet_min", f"Cote minimale de la conduite {name}",
                          "z_projet_min = z_TN_min - c", {"z_TN_min": min(tn), "c": cover},
                          lambda z_TN_min, c: z_TN_min - c, "m",
                          "config/network_design.yaml design.cover_m", section=SECTION,
                          note=f"z_projet,i = z_TN,i - c en chaque point ; {label}"))  # fmt: skip
        prof = Profile(points=tuple(
            ProfilePoint(point=k, pk_m=s, tn_m=z, projet_m=z - cover, depth_m=cover, note=label)
            for k, (s, z) in enumerate(zip(ch, tn, strict=True), start=1)
        ), level_reference=level_ref)  # fmt: skip
        out.append(PipeProfile(pid, prof, 0, steps, label))
    return out


def profile_csv(profile: Profile) -> str:
    """M10 profile CSV text (columns of m10_reseau.profile, read back by parse_profile and
    run_profile); levels to the mm."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for p in profile.points:
        w.writerow([p.point, f"{p.pk_m:.3f}", f"{p.tn_m:.3f}", f"{p.projet_m:.3f}",
                    f"{p.depth_m:.3f}", p.note])  # fmt: skip
    return buf.getvalue()
