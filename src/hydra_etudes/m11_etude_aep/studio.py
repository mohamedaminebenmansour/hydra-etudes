"""Studio JSON of an AEP project network (spec_M11 §4): GET /api/etude/<name>/network.

No engineering here: values come from project.run_network (calculated on each request, about
200 steps) and are only converted for display (m3/s -> L/s, m/m -> m/km).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.studio import NetworkError
from hydra_etudes.m11_etude_aep.layout import tree_layout
from hydra_etudes.m11_etude_aep.placement import (
    check_placement,
    drawn_lengths,
    placed_rows,
    read_placed,
    write_coordinates,
)
from hydra_etudes.m11_etude_aep.project import COORD_FILE, ProjectNetwork, read_input, run_network
from hydra_etudes.serialize import step_contract
from hydra_etudes.trace import CalcStep
from hydra_etudes.trace_links import input_links

Json = dict[str, Any]

ROOT = Path(__file__).resolve().parents[3]
ETUDE_ROOT = ROOT / "data" / "real"  # private: data/real/<name>/ (gitignored)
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
    if name not in cfg["projects"]:
        raise NetworkError(404, [texts["unknown_project"]])
    data_dir = etude_root / name
    try:
        net, steps = run_network(name, data_dir)
    except FileNotFoundError:
        raise NetworkError(404, [texts["missing_data"].format(name=name)]) from None
    except ValueError as exc:
        raise NetworkError(422, [texts["invalid_data"].format(name=name, error=exc)]) from exc
    out = build(net, steps, cfg["projects"][name]["source"], cfg, texts["schema"])
    out["meta"]["map"] = map_contract(cfg, name, texts["carte"])
    add_drawn_lengths(out, net, cfg["studio"]["map"]["placement"])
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
    if name not in cfg["projects"]:
        raise NetworkError(404, [texts["unknown_project"]])
    root = etude_root.resolve()
    data_dir = (root / name).resolve()
    if data_dir.parent != root:  # a project name is one folder below the root, nothing else
        raise NetworkError(404, [texts["unknown_project"]])
    try:
        data = read_input(data_dir, cfg["projects"][name]["cases"])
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
    return {**cfg["studio"]["map"], "area": cfg["projects"][name].get("area"), "labels": labels}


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
            "case_titles": {c: cfg["projects"][net.name]["cases"][c]["title"] for c in net.cases},
            "display": _display(cfg, net),
            "layout_rows": max(s.row for s in slots.values()) + 1,
            "labels": labels,
        },
        "nodes": nodes,
        "pipes": pipes,
        "steps": {s.id: step_contract(s, links[s.id], s.title) for s in steps},
    }
