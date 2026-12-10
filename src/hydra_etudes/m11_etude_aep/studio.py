"""Studio JSON of an AEP project network (spec_M11 §4): GET /api/etude/<name>/network.

No engineering here: values come from project.run_network (calculated on each request, about
200 steps) and are only converted for display (m3/s -> L/s, m/m -> m/km).
"""

from __future__ import annotations

import logging
import os
import socket
import urllib.error
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.studio import NetworkError
from hydra_etudes.m11_etude_aep import elevation as dem
from hydra_etudes.m11_etude_aep.layout import tree_layout
from hydra_etudes.m11_etude_aep.placement import (
    check_placement,
    drawn_lengths,
    placed_rows,
    read_placed,
    write_coordinates,
)
from hydra_etudes.m11_etude_aep.project import COORD_FILE, ProjectNetwork, read_input, run_network
from hydra_etudes.m11_etude_aep.settings import known, settings
from hydra_etudes.serialize import step_contract
from hydra_etudes.trace import CalcStep
from hydra_etudes.trace_links import input_links

Json = dict[str, Any]

ROOT = Path(__file__).resolve().parents[3]
ETUDE_ROOT = ROOT / "data" / "real"  # private: data/real/<name>/ (gitignored)
log = logging.getLogger(__name__)
L_PER_M3 = 1000.0  # display conversions only
M_PER_KM = 1000.0
UNITS = {
    "elevation": "m",
    "hgl": "m",
    "pressure": "m of water",
    "length": "m",
    "diameter": "mm",
    "flow": "L/s",
    "velocity": "m/s",
    "headloss_unit": "m/km",
    "headloss": "m",
    "pn": "bar",
}


def network_contract(name: str, etude_root: Path = ETUDE_ROOT) -> Json:
    """JSON of the network of project `name`; NetworkError (French) when it cannot be built."""
    texts = load_config("ui_fr")["etude_aep"]
    cfg = load_config("etude_aep")
    if not known(cfg, name, Path(etude_root) / name):
        raise NetworkError(404, [texts["unknown_project"]])
    data_dir = etude_root / name
    try:
        net, steps = run_network(name, data_dir)
    except FileNotFoundError:
        raise NetworkError(404, [texts["missing_data"].format(name=name)]) from None
    except ValueError as exc:
        raise NetworkError(422, [texts["invalid_data"].format(name=name, error=exc)]) from exc
    out = build(net, steps, settings(cfg, name)["source"], cfg, texts["schema"])
    out["meta"]["map"] = map_contract(cfg, name, texts["carte"])
    out["meta"]["presentation"] = texts["presentation"]  # captions of the chapter in Présentation
    add_drawn_lengths(out, net, cfg["studio"]["map"]["placement"])
    enabled = bool(api_key(cfg["studio"]["map"]["elevation"]))
    out["meta"]["elevation"] = {
        "enabled": enabled,
        "message": "" if enabled else texts["elevation_messages"]["disabled"],
    }
    return out


def add_drawn_lengths(out: Json, net: ProjectNetwork, placement: Json) -> None:
    """`pipes[].drawn` = haversine length between the placed ends vs the length of the study
    (None when an end is not placed); its two steps join `steps` (no Check: display only)."""
    drawn, steps = drawn_lengths(
        net.input.pipes,
        net.input.coords,
        placement["earth_radius_m"],
        placement["length_diff_warn_pct"],
    )
    for s in steps:
        out["steps"][s.id] = step_contract(s, {}, s.title)
    for p in out["pipes"]:
        d = drawn.get(p["id"])
        p["drawn"] = None if d is None else {
            **d.model_dump(include={"length_m", "diff_pct", "warn"}),
            "steps": [f"M11.MAP.L.P{p['id']}", f"M11.MAP.DIFF.P{p['id']}"],
        }  # fmt: skip


def save_coordinates(name: str, payload: Any, etude_root: Path, today: str) -> Json:
    """POST /api/etude/<name>/nodes_xy: check the placed nodes, then write <etude_root>/<name>/
    nodes_xy.csv atomically (only the nodes sent). `name` must be a project of the config: the
    path is built here from it, nothing of the path comes from the client. NetworkError (French)."""
    texts = load_config("ui_fr")["etude_aep"]
    cfg = load_config("etude_aep")
    if not known(cfg, name, Path(etude_root) / name):
        raise NetworkError(404, [texts["unknown_project"]])
    root = etude_root.resolve()
    data_dir = (root / name).resolve()
    if data_dir.parent != root:  # a project name is one folder below the root, nothing else
        raise NetworkError(404, [texts["unknown_project"]])
    try:
        data = read_input(data_dir, settings(cfg, name)["cases"])
    except FileNotFoundError:
        raise NetworkError(404, [texts["missing_data"].format(name=name)]) from None
    except ValueError as exc:
        raise NetworkError(422, [texts["invalid_data"].format(name=name, error=exc)]) from exc
    placement = cfg["studio"]["map"]["placement"]
    errors = texts["placement_errors"]
    try:
        rows, placed_by = check_placement(
            payload,
            [n.id for n in data.nodes],
            errors,
            placement["placed_by_default"],
            placement["placed_by_max_chars"],
        )
    except ValueError as exc:
        raise NetworkError(422, list(exc.args[0])) from None
    path = data_dir / COORD_FILE
    placed = placed_rows(rows, placed_by, today, read_placed(path))
    try:
        write_coordinates(path, placed)
    except PermissionError:
        raise NetworkError(409, [errors["locked"].format(file=COORD_FILE)]) from None
    return {
        "written": len(placed),
        "total": len(data.nodes),
        "file": COORD_FILE,
        "message": errors["saved"].format(n=len(placed), total=len(data.nodes), file=COORD_FILE),
    }


def map_contract(cfg: Json, name: str, labels: Json) -> Json:
    """Settings of the view « Réseau – Carte » (config etude_aep `studio.map`, project `area`):
    Leaflet (pinned version + SRI), background layers, pressure classes, area of the project."""
    return {**cfg["studio"]["map"], "area": settings(cfg, name).get("area"), "labels": labels}


def _cases(net: ProjectNetwork, get: Any) -> Json:
    return {case: get(res) for case, res in net.cases.items()}


def _display(cfg: Json, net: ProjectNetwork) -> Json:
    """Limits of the pressure badges (the checks of each case, config pressure_checks: min at the
    nodes with a demand, max at every junction) and the classes of the scheme (config studio)."""
    checks = cfg["pressure_checks"]
    return {
        "pressure_limits": {
            case: {k: checks.get(case, {}).get(k) for k in ("min_m", "max_m")} for case in net.cases
        },
        "velocity_classes_m_s": cfg["studio"]["velocity_classes_m_s"],
        "line_width_px_per_mm_de": cfg["studio"]["line_width_px_per_mm_de"],
    }


def build(net: ProjectNetwork, steps: list[CalcStep], source: str, cfg: Json, labels: Json) -> Json:
    """`cfg` = config etude_aep, `labels` = ui_fr etude_aep.schema (texts of the Studio view)."""
    data = net.input
    links = input_links(steps, {}, [])
    slots = tree_layout(data.nodes, data.pipes, data.reservoir, cfg["studio"]["min_edge_share"])
    downstream = {s.pipe: node for node, s in slots.items() if s.pipe is not None}
    nodes = []
    for n in data.nodes:
        lat, lon = data.coords.get(n.id, (None, None))
        nodes.append({
            "id": n.id,
            "type": n.type,
            "elevation_m": n.elevation_m,
            "demand_l_s": {case: data.demands_l_s[case][n.id] for case in net.cases},
            "hgl_m": _cases(net, lambda r, i=n.id: r.nodes[i].H_m),
            "pressure_m": _cases(net, lambda r, i=n.id: r.nodes[i].P_m),
            "lat": lat,
            "lon": lon,
            "layout": slots[n.id].model_dump(include={"x", "row", "distance_m"}),
            "steps": [s for r in net.cases.values() for s in r.nodes[n.id].steps],
        })  # fmt: skip
    pipes = []
    for p in data.pipes:
        cls = net.classes[p.id]
        pipes.append({
            "id": p.id,
            "from": p.from_node,
            "to": p.to_node,
            "length_m": p.length_m,
            "diam_int_mm": round(p.diam_int_m * 1000.0, 3),
            "de_mm": cls.de_mm,
            "pn": cls.pn,
            "flow_l_s": _cases(net, lambda r, i=p.id: r.pipes[i].Q_m3_s * L_PER_M3),
            "velocity_m_s": _cases(net, lambda r, i=p.id: r.pipes[i].V_m_s),
            "headloss_m_per_km": _cases(net, lambda r, i=p.id: r.pipes[i].J_m_m * M_PER_KM),
            "headloss_m": _cases(net, lambda r, i=p.id: r.pipes[i].dH_m),
            "layout": {
                "upstream": slots[downstream[p.id]].parent,
                "downstream": downstream[p.id],
            },
            "steps": [s for r in net.cases.values() for s in r.pipes[p.id].steps] + cls.steps,
        })  # fmt: skip
    return {
        "meta": {
            "project": net.name,
            "units": UNITS,
            "hw_exponent": net.hw.n,
            "hw_k": net.hw.k,
            "reservoir": data.reservoir,
            "cases": {case: {"reservoir_head_m": r.H0_m} for case, r in net.cases.items()},
            "source": source,
            "coordinates_available": bool(data.coords),
            "coordinates_file": COORD_FILE,
            "checks_ok": sum(1 for s in steps if s.check is not None and s.check.ok),
            "checks_ko": sum(1 for s in steps if s.check is not None and not s.check.ok),
            "case_titles": {c: settings(cfg, net.name)["cases"][c]["title"] for c in net.cases},
            "display": _display(cfg, net),
            "layout_rows": max(s.row for s in slots.values()) + 1,
            "labels": labels,
        },
        "nodes": nodes,
        "pipes": pipes,
        "steps": {s.id: step_contract(s, links[s.id], s.title) for s in steps},
    }


# ---- optional elevation check (spec_M11 §4): GET / POST /api/etude/<name>/elevation_check ----


def api_key(ecfg: Json, env: Mapping[str, str] | None = None) -> str:
    """Key of the DEM API from the environment ('' = check disabled). Never written anywhere."""
    return (env if env is not None else os.environ).get(ecfg["env_var"], "").strip()


def dem_cache_dir(ecfg: Json) -> Path:
    return ROOT / ecfg["cache_dir"]


def _fetch_grid(
    ecfg: Json, bbox: tuple[float, float, float, float], key: str, msgs: Json, cache_path: Path
) -> tuple[dem.Grid | None, str]:
    """(grid, '') or (None, French message). The message never holds the key, the address or the
    text of the exception (they may hold the key): only texts of the config."""
    try:
        payload = dem.fetch_dem(
            dem.request_url(ecfg, bbox, key), ecfg["timeout_s"], ecfg["user_agent"]
        )
        if not payload:
            return None, msgs["no_data"]
        text = dem.grid_text(payload)
        grid = dem.parse_aaigrid(text)
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        if code in (401, 403):
            return None, msgs["key_refused"]
        if code == 204:
            return None, msgs["no_data"]
        return None, msgs["http_error"].format(status=code)
    except TimeoutError:
        return None, msgs["timeout"].format(s=ecfg["timeout_s"])
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            return None, msgs["timeout"].format(s=ecfg["timeout_s"])
        return None, msgs["network"]
    except (ValueError, UnicodeDecodeError, zipfile.BadZipFile):
        return None, msgs["invalid_response"]
    except Exception as exc:  # never a 500 for an optional check
        log.warning("elevation check failed: %s", dem.redact(type(exc).__name__, key))
        return None, msgs["failed"]
    try:
        dem.write_cache(cache_path, text)
    except OSError:
        log.warning("DEM cache not written")  # the grid is used anyway
    return grid, ""


def elevation_contract(
    name: str,
    etude_root: Path = ETUDE_ROOT,
    cache_dir: Path | None = None,
    allow_fetch: bool = False,
    env: Mapping[str, str] | None = None,
) -> Json:
    """Elevation of the placed nodes on the DEM vs the study. `allow_fetch` = the user clicked
    « Vérifier les altitudes » (POST): only then is the API asked, and only on a cache miss.
    Problems of the check are a French `message` with HTTP 200, never an error of the view."""
    texts = load_config("ui_fr")["etude_aep"]
    msgs = texts["elevation_messages"]
    cfg = load_config("etude_aep")
    if not known(cfg, name, Path(etude_root) / name):
        raise NetworkError(404, [texts["unknown_project"]])
    ecfg = cfg["studio"]["map"]["elevation"]
    out: Json = {
        "enabled": False,
        "ok": False,
        "message": msgs["disabled"],
        "rows": [],
        "missing": [],
        "source": {
            "dataset": ecfg["dataset"],
            "label": ecfg["dataset_label"],
            "attribution": ecfg["attribution"],
            "attribution_url": ecfg["attribution_url"],
        },
        "sampling": ecfg["sampling"],
        "threshold_m": ecfg["elevation_diff_warn_m"],
        "cached": False,
        "fetched": False,
        "steps": {},
    }
    key = api_key(ecfg, env)
    if not key:
        return out
    out["enabled"] = True
    try:
        data = read_input(etude_root / name, settings(cfg, name)["cases"])
    except FileNotFoundError:
        raise NetworkError(404, [texts["missing_data"].format(name=name)]) from None
    except ValueError as exc:
        raise NetworkError(422, [texts["invalid_data"].format(name=name, error=exc)]) from exc
    placed = [n for n in data.nodes if n.id in data.coords]
    out["missing"] = [n.id for n in data.nodes if n.id not in data.coords]
    if not placed:
        out["message"] = msgs["no_nodes"]
        return out
    points = [data.coords[n.id] for n in placed]
    bbox = dem.request_bbox(points, ecfg["margin_deg"], ecfg["bbox_round_deg"])
    if max(bbox[1] - bbox[0], bbox[3] - bbox[2]) > ecfg["max_bbox_deg"]:
        out["message"] = msgs["too_large"].format(deg=ecfg["max_bbox_deg"])
        return out
    folder = cache_dir if cache_dir is not None else dem_cache_dir(ecfg)
    file = dem.cache_name(ecfg["dataset"], bbox)
    hit = dem.find_cached(folder, ecfg["dataset"], file, points)
    if hit is not None:
        grid = hit[1]
        out["cached"] = True
    elif not allow_fetch:
        out["message"] = msgs["click"]
        return out
    else:
        grid, error = _fetch_grid(ecfg, bbox, key, msgs, folder / file)
        if grid is None:
            out["message"] = error
            return out
        out["fetched"] = True
    warn_m = ecfg["elevation_diff_warn_m"]
    n_warn = 0
    for n in placed:
        lat, lon = data.coords[n.id]
        inputs = grid.sample(lat, lon, ecfg["sampling"])
        row = {"node": n.id, "elev_study_m": n.elevation_m, "elev_dem_m": None, "diff_m": None,
               "warn": False, "steps": []}  # fmt: skip
        if inputs is not None:
            z, diff, steps = dem.dem_steps(
                n.id, inputs, n.elevation_m, ecfg["sampling"], ecfg["dataset_label"], warn_m
            )
            row.update(elev_dem_m=z, diff_m=diff, warn=abs(diff) > warn_m,
                       steps=[s.id for s in steps])  # fmt: skip
            n_warn += row["warn"]
            for s in steps:
                out["steps"][s.id] = step_contract(s, {}, s.title)
        out["rows"].append(row)
    out["ok"] = True
    no_value = sum(1 for r in out["rows"] if r["elev_dem_m"] is None)
    out["message"] = msgs["done"].format(
        n=len(placed) - no_value, warn=n_warn, threshold=f"{warn_m:g}",
        origin=msgs["from_cache"] if out["cached"] else msgs["from_api"],
    ) + (" " + msgs["no_value"].format(n=no_value) if no_value else "")  # fmt: skip
    return out
