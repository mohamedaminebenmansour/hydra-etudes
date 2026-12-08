"""EPANET INP import / export of a network project (spec_M13 §8, step R2), through WNTR.

Import (WNTR reader, all values SI): junctions, reservoirs, tanks -> nodes; pipes -> pipes (study
length = INP length, Di = INP diameter, H-W C or D-W roughness, status, vertices); valves and pumps
-> in-line device nodes (`Node.ends` = their two nodes) with type, diameter, setting (PRV / PSV /
PBV in kPa = h x gamma_w, FCV in m3/s, TCV loss coefficient) and pump curve or power. The EPANET
ids are the names of the objects (an INP may give the same id to a node and a link: the stable ids
of the model stay node-<n> / pipe-<n>). Every value read has the source "import".
What the map model does not hold (options, patterns, other curves, controls, demand patterns,
minor losses, quality ...) is kept in `Project.epanet` and written back: an imported network runs
the same after export (`inp_round_trip`, ref_09).

Export: model values first, then the kept EPANET data; a drawn project (no INP data) gets the
options of network_design.yaml `exchange.inp` (DEMO). Coordinates = projected x, y of the project.
"""

from __future__ import annotations

import copy
import math
import tempfile
import warnings
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import wntr
from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m1b_epanet import _run_epanet
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau.io_gis import BY, Imported, NetworkFileError
from hydra_etudes.trace import CalcStep

JUNCTION_KINDS = ("junction", "standpipe", "connection", "air_valve", "drain")
PRESSURE_VALVES = ("PRV", "PSV", "PBV")
# keys of the WNTR dictionaries held by the model (the rest goes to Project.epanet)
_NODE_KEYS = {"name", "node_type", "coordinates", "elevation", "base_demand", "base_head",
              "init_level", "min_level", "max_level", "diameter"}  # fmt: skip
_LINK_KEYS = {"name", "link_type", "start_node_name", "end_node_name", "diameter", "length",
              "check_valve", "valve_type", "power"}  # fmt: skip


def _plain(x: Any) -> Any:
    """JSON-ready copy of a WNTR dictionary (numpy numbers -> float, tuples -> lists)."""
    if isinstance(x, Mapping):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_plain(v) for v in x]
    if hasattr(x, "item") and not isinstance(x, str):
        return x.item()
    return x


def _gamma_w() -> float:
    """Unit weight of water [kN/m3] (materials.yaml): p [kPa] = gamma_w x h [m]."""
    return float(load_config("materials")["water"]["unit_weight_kn_m3"])


def library_inp(name: str) -> Path:
    """Path of an example network shipped with WNTR (Net1, Net3 ...)."""
    path = Path(wntr.__file__).parent / "library" / "networks" / f"{name}.inp"
    if not path.exists():
        raise NetworkFileError([f"Réseau d'exemple {name} absent de WNTR"])
    return path


# --------------------------------------------------------------------------- #
# Import
# --------------------------------------------------------------------------- #


def read_wntr(path: str | Path) -> Any:
    try:
        return wntr.network.WaterNetworkModel(str(path))
    except Exception as exc:  # any reader failure: one French message
        raise NetworkFileError([f"Fichier INP illisible : {type(exc).__name__} {exc}"]) from exc


def import_inp(path: str | Path, *, name: str | None = None, crs_epsg: int | None = None,
               cfg: Mapping[str, Any] | None = None) -> Imported:  # fmt: skip
    """INP -> project. Without `crs_epsg` the project is local (plane coordinates of the file)."""
    path = Path(path)
    wn = read_wntr(path)
    d = _plain(wntr.network.to_dict(wn))
    project = m.new_project(name or path.stem, crs_epsg, local=crs_epsg is None, cfg=cfg)
    headloss = d["options"]["hydraulic"]["headloss"]
    gamma = _gamma_w()
    curves = {c["name"]: c for c in d["curves"]}
    extras: dict[str, dict[str, Any]] = {"nodes": {}, "links": {}}
    ids: dict[str, str] = {}
    steps: list[CalcStep] = []
    warnings: list[str] = []

    def keep(kind: str, mid: str, data: Mapping[str, Any], held: set[str]) -> None:
        extras[kind][mid] = {k: v for k, v in data.items() if k not in held}

    for nd in d["nodes"]:
        t, xy = nd["node_type"], tuple(nd["coordinates"] or (0.0, 0.0))
        held = set(_NODE_KEYS)
        if t == "Junction":
            ts = nd.get("demand_timeseries_list") or []
            demand = ts[0]["base_val"] if ts else nd.get("base_demand", 0.0)
            kind, props = "junction", {"elevation_m": nd["elevation"], "demand_m3_s": demand}
        elif t == "Reservoir":
            kind, props = "reservoir", {"head_m": nd["base_head"]}
        else:
            kind, props = "tank", {
                "elevation_m": nd["elevation"], "init_level_m": nd["init_level"],
                "min_level_m": nd["min_level"], "max_level_m": nd["max_level"],
                "diameter_m": nd["diameter"],
            }  # fmt: skip
        project, mid, _ = m.add_node(project, kind, xy=xy, props=props, source="import", by=BY,  # type: ignore[arg-type]
                                     name=nd["name"])  # fmt: skip
        ids[nd["name"]] = mid
        keep("nodes", mid, nd, held)

    for ld in d["links"]:
        t = ld["link_type"]
        a, b = ids[ld["start_node_name"]], ids[ld["end_node_name"]]
        if t == "Pipe":
            rough = {"hw_c": ld["roughness"]} if headloss == "H-W" else (
                {"roughness_m": ld["roughness"]} if headloss == "D-W" else {})  # fmt: skip
            held = _LINK_KEYS | {"initial_status", "vertices"} | ({"roughness"} if rough else set())
            status = "cv" if ld["check_valve"] else (
                "closed" if str(ld["initial_status"]).lower() == "closed" else "open")  # fmt: skip
            project, mid, s = m.add_pipe(
                project, a, b, vertices_xy=[tuple(v) for v in ld["vertices"]],
                di_m=ld["diameter"], status=status, length_study_m=ld["length"],  # type: ignore[arg-type]
                source="import", by=BY, name=ld["name"], **rough,
            )  # fmt: skip
            steps += s
        else:
            pa, pb = project.nodes[a].point, project.nodes[b].point
            xy = ((pa.x + pb.x) / 2.0, (pa.y + pb.y) / 2.0)
            held = set(_LINK_KEYS)
            if t == "Valve":
                vt = ld["valve_type"]
                props: dict[str, Any] = {"valve_type": vt, "diameter_m": ld["diameter"]}
                setting = ld.get("initial_setting")
                if vt in PRESSURE_VALVES:
                    props["pressure_setting_kpa"] = setting * gamma
                elif vt == "FCV":
                    props["flow_setting_m3_s"] = setting
                elif vt == "TCV":
                    props["loss_coefficient"] = setting
                if vt != "GPV":
                    held.add("initial_setting")
                kind = "valve"
            else:
                kind, props = "pump", {}
                if ld["pump_type"] == "HEAD":
                    pts = curves[ld["pump_curve_name"]]["points"]
                    props["head_curve"] = [tuple(p) for p in pts]
                else:
                    props["power_w"] = ld["power"]
            project, mid, _ = m.add_node(project, kind, xy=xy, props=props, source="import",  # type: ignore[arg-type]
                                         by=BY, name=ld["name"], ends=(a, b))  # fmt: skip
        keep("links", mid, ld, held)

    project = project.model_copy(update={"epanet": {
        "options": d["options"], "curves": d["curves"], "patterns": d["patterns"],
        "sources": d["sources"], "controls": d["controls"], **extras,
    }})  # fmt: skip
    if crs_epsg is None:
        warnings.append("Fichier INP : coordonnées planes du fichier, sans système (projet local)")
    return Imported(project, m.unique_steps(steps), warnings)


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #


def _unique(names: list[str], what: str) -> None:
    seen: set[str] = set()
    double = sorted({n for n in names if n in seen or seen.add(n)})  # type: ignore[func-returns-value]
    if double:
        raise NetworkFileError([f"Export INP : noms de {what} en double : {', '.join(double)}"])
    bad = [n for n in names if not n or len(n) > 31 or any(ch.isspace() or ch == ";" for ch in n)]
    if bad:
        raise NetworkFileError([f"Export INP : noms de {what} refusés par EPANET (31 caractères au "
                                f"plus, sans espace ni « ; ») : {', '.join(bad)}"])  # fmt: skip


def _v(node: m.Node, key: str, default: Any = None) -> Any:
    sv = node.props.get(key)
    return default if sv is None else sv.value


DRAWN_DEVICE_KINDS = ("valve", "pump", "bc")


def drawn_devices(project: m.Project, errors: list[str] | None = None) -> dict[str, tuple[str, str]]:
    """Valves, pumps and BC drawn as a node of the map (no `ends`): id -> (inlet pipe, outlet
    pipe). EPANET needs a link: the node becomes an upstream junction (its name, the pipe that
    arrives) and a downstream junction (name + exchange.inp.downstream_suffix, the pipe that
    leaves), joined by the device. Exactly one pipe must arrive and one leave (else `errors`)."""
    out: dict[str, tuple[str, str]] = {}
    for nid, n in project.nodes.items():
        if n.ends is not None or n.kind not in DRAWN_DEVICE_KINDS:
            continue
        inlet = [pid for pid, p in project.pipes.items() if p.to_node == nid]
        outlet = [pid for pid, p in project.pipes.items() if p.from_node == nid]
        if len(inlet) == 1 and len(outlet) == 1:
            out[nid] = (inlet[0], outlet[0])
        elif errors is not None:
            errors.append(f"Export INP : {n.kind} {n.name} sans équivalent EPANET : une conduite "
                          f"qui arrive et une conduite qui part attendues (trouvé {len(inlet)} / "
                          f"{len(outlet)}, sens des conduites = sens de l'écoulement)")  # fmt: skip
    return out


def _roughness(p: m.Pipe, headloss: str) -> float | None:
    """C of Hazen-Williams or roughness [m] of Darcy-Weisbach (None: other formula, kept)."""
    if headloss == "H-W":
        return float(p.hw_c.value)  # type: ignore[arg-type]
    if headloss == "D-W":
        return float(p.roughness_m.value)  # type: ignore[arg-type]
    return None


def _device_row(n: m.Node, row: dict[str, Any], base: Mapping[str, Any], outlet: m.Pipe | None,
                curves: dict[str, Any], headloss: str, gamma: float, ex: Mapping[str, Any],
                errors: list[str]) -> dict[str, Any]:  # fmt: skip
    """EPANET link of a valve, pump or BC. BC (brise-charge) = PRV whose setting is the overflow
    level above the node (0 if not given: free surface at the node). Isolation valve = TCV
    (setting = loss coefficient, 0 if not given); check valve = short pipe with a check valve
    (exchange.inp.device_length_m). Diameter: the device's, else the outlet pipe's."""
    diameter = _v(n, "diameter_m")
    if diameter is None and outlet is not None:
        diameter = float(outlet.di_m.value)  # type: ignore[arg-type]
    if n.kind == "pump":
        row["link_type"] = "Pump"
        if "head_curve" in n.props:
            cname = base.get("pump_curve_name") or n.name
            curves[cname] = {"name": cname, "curve_type": "HEAD",
                             "points": [list(q) for q in _v(n, "head_curve")]}  # fmt: skip
            row |= {"pump_type": "HEAD", "pump_curve_name": cname}
        elif "power_w" in n.props:
            row |= {"pump_type": "POWER", "power": _v(n, "power_w")}
        else:
            errors.append(f"Export INP : pompe {n.name} sans courbe ni puissance")
        return row
    if diameter is None:
        errors.append(f"Export INP : {n.kind} {n.name} sans diamètre (diameter_m)")
    if n.kind == "bc":
        z, top = _v(n, "elevation_m", 0.0), _v(n, "overflow_level_m")
        setting = 0.0 if top is None else top - z
        if setting < 0.0:
            errors.append(f"Export INP : brise-charge {n.name} : niveau de trop-plein {top} m "
                          f"sous le terrain {z} m")  # fmt: skip
        return row | {"link_type": "Valve", "valve_type": "PRV", "diameter": diameter,
                      "initial_setting": setting}  # fmt: skip
    vt = str(_v(n, "valve_type"))
    if vt == "check":
        if outlet is None:
            errors.append(f"Export INP : clapet {n.name} entre deux nœuds sans conduite aval")
            return row
        return row | {"link_type": "Pipe", "length": float(ex["device_length_m"]),
                      "diameter": diameter, "check_valve": True, "initial_status": "Open",
                      "minor_loss": 0.0, "vertices": [],
                      "roughness": _roughness(outlet, headloss)}  # fmt: skip
    row |= {"link_type": "Valve", "valve_type": "TCV" if vt == "isolation" else vt,
            "diameter": diameter}  # fmt: skip
    if vt in PRESSURE_VALVES:
        row["initial_setting"] = _v(n, "pressure_setting_kpa", 0.0) / gamma
    elif vt == "FCV":
        row["initial_setting"] = _v(n, "flow_setting_m3_s", 0.0)
    elif vt in ("TCV", "isolation"):
        row["initial_setting"] = _v(n, "loss_coefficient", 0.0)
    elif vt != "GPV":
        errors.append(f"Export INP : vanne {n.name} de type {vt} sans équivalent EPANET")
    return row


def to_dict(project: m.Project, cfg: Mapping[str, Any] | None = None, *,
            headloss: str | None = None) -> dict[str, Any]:  # fmt: skip
    """WNTR dictionary of the project (model values first, then the kept EPANET data).
    `headloss` (H-W / D-W) replaces the formula of the file or of the config (calculation)."""
    ex = (cfg or load_config("network_design"))["exchange"]["inp"]
    ep = copy.deepcopy(project.epanet or {})
    gamma = _gamma_w()
    errors: list[str] = []
    curves = {c["name"]: c for c in ep.get("curves", [])}
    if ep.get("options"):
        options = ep["options"]
    else:
        options = {"hydraulic": {"inpfile_units": ex["units"], "headloss": ex["headloss"]}}
    if headloss is not None:
        options = {**options, "hydraulic": {**options["hydraulic"], "headloss": headloss}}
    headloss = options["hydraulic"]["headloss"]
    devices = {n.id for n in project.nodes.values() if n.ends}
    name = {nid: n.name for nid, n in project.nodes.items()}
    drawn = drawn_devices(project, errors)
    suffix = ex["downstream_suffix"]
    by_pipe = project.pipes

    def end_name(p: m.Pipe, end: str) -> str:
        # a pipe leaving a drawn device starts at its downstream EPANET node
        return f"{name[end]}{suffix}" if end in drawn and end == p.from_node else name[end]

    nodes: list[dict[str, Any]] = []
    for nid, n in project.nodes.items():
        if nid in devices:
            continue
        base = ep.get("nodes", {}).get(nid, {})
        row = {**base, "name": n.name, "coordinates": [n.point.x, n.point.y]}
        if n.kind in JUNCTION_KINDS:
            ts = base.get("demand_timeseries_list") or [{"pattern_name": None, "category": None}]
            ts[0] = {**ts[0], "base_val": _v(n, "demand_m3_s", 0.0)}
            row |= {"node_type": "Junction", "elevation": _v(n, "elevation_m", 0.0),
                    "demand_timeseries_list": ts}  # fmt: skip
        elif n.kind == "reservoir":
            if "head_m" not in n.props:
                errors.append(f"Export INP : réservoir {n.name} sans charge (head_m)")
            row |= {"node_type": "Reservoir", "base_head": _v(n, "head_m")}
        elif n.kind == "source":
            level = _v(n, "dynamic_level_m", _v(n, "static_level_m"))
            if level is None:
                errors.append(f"Export INP : source {n.name} sans niveau d'eau (niveau dynamique "
                              "dynamic_level_m ou statique static_level_m)")  # fmt: skip
            row |= {"node_type": "Reservoir", "base_head": level}
        elif n.kind == "tank":
            row |= {"node_type": "Tank", "elevation": _v(n, "elevation_m", 0.0)}
            row |= {k: _v(n, f"{k}_m") for k in ("init_level", "min_level", "max_level")}
            row["diameter"] = _v(n, "diameter_m", 0.0)
        elif nid in drawn:  # drawn valve / pump / BC: upstream junction + downstream junction
            z = _v(n, "elevation_m", 0.0)
            row |= {"node_type": "Junction", "elevation": z,
                    "demand_timeseries_list": [{"base_val": 0.0, "pattern_name": None,
                                                "category": None}]}  # fmt: skip
            nodes += [row, {**row, "name": f"{n.name}{suffix}"}]
            continue
        else:
            if n.kind not in DRAWN_DEVICE_KINDS:  # else already said by drawn_devices
                errors.append(f"Export INP : nœud {n.name} de type {n.kind} sans équivalent "
                              "EPANET")  # fmt: skip
            continue
        nodes.append(row)

    links: list[dict[str, Any]] = []
    for pid, p in by_pipe.items():
        for end in (p.from_node, p.to_node):
            if end in devices:
                errors.append(f"Export INP : conduite {p.name} branchée sur l'appareil "
                              f"{name[end]} (vanne / pompe entre deux nœuds)")  # fmt: skip
        base = ep.get("links", {}).get(pid, {})
        row = {**base, "name": p.name, "link_type": "Pipe",
               "start_node_name": end_name(p, p.from_node),
               "end_node_name": end_name(p, p.to_node), "length": p.length_m,
               "diameter": float(p.di_m.value),  # type: ignore[arg-type]
               "check_valve": p.status.value == "cv",
               "initial_status": "Closed" if p.status.value == "closed" else "Open",
               "vertices": [[v.x, v.y] for v in p.vertices[1:-1]]}  # fmt: skip
        rough = _roughness(p, headloss)
        if rough is not None:
            row["roughness"] = rough
        links.append(row)
    for nid in [*devices, *drawn]:
        n = project.nodes[nid]
        if nid in devices:
            a, b = n.ends  # type: ignore[misc]
            start, end, outlet = name[a], name[b], None
        else:
            start, end, outlet = n.name, f"{n.name}{suffix}", by_pipe[drawn[nid][1]]
        base = ep.get("links", {}).get(nid, {})
        row = {**base, "name": n.name, "start_node_name": start, "end_node_name": end}
        links.append(_device_row(n, row, base, outlet, curves, headloss, gamma, ex, errors))
    _unique([r["name"] for r in nodes], "nœuds")
    _unique([r["name"] for r in links], "conduites / vannes / pompes")
    if errors:
        raise NetworkFileError(errors)
    out = {
        "name": project.name, "references": [], "curves": list(curves.values()),
        "patterns": ep.get("patterns", []), "nodes": nodes, "links": links,
        "sources": ep.get("sources", []), "controls": ep.get("controls", []),
    }  # fmt: skip
    if ep.get("options"):
        out["options"] = options
    return out


def to_wntr(project: m.Project, cfg: Mapping[str, Any] | None = None, *,
            headloss: str | None = None) -> Any:  # fmt: skip
    """WNTR model of the project (`headloss`: see to_dict)."""
    d = to_dict(project, cfg, headloss=headloss)
    wn = wntr.network.from_dict(d)
    if "options" not in d:
        ex = (cfg or load_config("network_design"))["exchange"]["inp"]
        wn.options.hydraulic.inpfile_units = ex["units"]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # WNTR: "units of the roughness" (values are SI)
            wn.options.hydraulic.headloss = headloss or ex["headloss"]
    return wn


def export_inp(project: m.Project, path: str | Path, *, units: str | None = None,
               cfg: Mapping[str, Any] | None = None) -> Path:  # fmt: skip
    """Write the .inp file (flow unit: the one of the imported file, else `units` / config)."""
    wn = to_wntr(project, cfg)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wntr.network.write_inpfile(wn, str(path), units=units or wn.options.hydraulic.inpfile_units)
    return path


# --------------------------------------------------------------------------- #
# Round trip (ref_09 inp_round_trip)
# --------------------------------------------------------------------------- #


class RoundTrip(BaseModel):
    """INP -> model (-> JSON file) -> INP, EPANET run on both files."""

    model: str
    n_nodes: int
    n_links: int
    ids_kept: bool
    ids_missing: list[str]
    head_diff_max_m: float
    xy_diff_max_m: float
    head_tol_m: float
    xy_tol_m: float

    @property
    def same_results(self) -> bool:
        return self.ids_kept and self.head_diff_max_m <= self.head_tol_m

    @property
    def coordinates_kept(self) -> bool:
        return self.ids_kept and self.xy_diff_max_m <= self.xy_tol_m


def _xy_diff(wa: Any, wb: Any) -> float:
    worst = 0.0
    for n in wa.node_name_list:
        a, b = wa.get_node(n).coordinates, wb.get_node(n).coordinates
        worst = max(worst, math.dist(a, b))
    for name in wa.link_name_list:
        va, vb = wa.get_link(name).vertices, wb.get_link(name).vertices
        if len(va) != len(vb):
            return math.inf
        worst = max([worst, *(math.dist(p, q) for p, q in zip(va, vb, strict=True))])
    return worst


def inp_round_trip(path: str | Path, cfg: Mapping[str, Any] | None = None) -> RoundTrip:
    """Import, save / load the project as JSON, export, run EPANET on the original and the copy."""
    rt = (cfg or load_config("network_design"))["exchange"]["round_trip"]
    path = Path(path)
    wa = read_wntr(path)
    project = m.from_json(m.to_json(import_inp(path, cfg=cfg).project))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        wb = read_wntr(export_inp(project, Path(tmp) / "copie.inp", cfg=cfg))
    before = {*("N:" + n for n in wa.node_name_list), *("L:" + n for n in wa.link_name_list)}
    after = {*("N:" + n for n in wb.node_name_list), *("L:" + n for n in wb.link_name_list)}
    missing = sorted(before ^ after)
    head = math.inf
    xy = math.inf
    if not missing:
        ha, hb = _run_epanet(wa).node["head"], _run_epanet(wb).node["head"]
        times = ha.index.intersection(hb.index)
        if len(times) == len(ha.index):
            head = float((ha.loc[times] - hb.loc[times, ha.columns]).abs().max().max())
        xy = _xy_diff(wa, wb)
    return RoundTrip(
        model=path.stem, n_nodes=len(wa.node_name_list), n_links=len(wa.link_name_list),
        ids_kept=not missing, ids_missing=missing, head_diff_max_m=head, xy_diff_max_m=xy,
        head_tol_m=rt["head_tol_m"], xy_tol_m=rt["xy_tol_m"],
    )  # fmt: skip
