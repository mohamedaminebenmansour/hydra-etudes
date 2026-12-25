"""Studio group « Réseau depuis la carte » (spec_M13 §2, §9, step R9): the server side.

One `Workspace` per Studio server holds the project being edited (in memory) with its undo / redo
states; « Enregistrer » writes it to outputs/reseau-carte-entrees/<name>.json (the file the chain
and the deliverables read). Every number shown comes from an engine function of m13_reseau:
edit (drawing, snapping, georeferencing), topology (checks, auto-fix), elevation, demand (through
outputs.prepare), calc, design (outputs.run_chain), outputs (run_outputs), M10 profile contract.
No engineering here: only JSON contracts, caches keyed by the project revision, file listing.

Network: nothing leaves this computer, except the elevation request (Copernicus on AWS, no key, or
OpenTopography with the key of the environment, never returned), made by the server only on an
explicit POST (buttons « MNT en ligne »).
Background tiles are asked by the page after its own consent click.

Assistant: the rules text of each check / alert is given without any click; the free AI is asked
only on POST /api/carte/assistant (button), from a compact JSON of the results; its text goes
through the number guard (llm_guard) and the fixes it proposes are only the auto-fix actions of
the current checks (topology.FixAction), shown as buttons the user clicks.
"""

from __future__ import annotations

import base64
import binascii
import json
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from typing import Any

from hydra_etudes import llm_guard
from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.studio import NetworkError, profile_contract
from hydra_etudes.m13_reseau import (
    calc,
    demo_village,
    edit,
    elevation,
    io_gis,
    naming,
    outputs,
    topology,
)
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, slugify

Json = dict[str, Any]
ROOT = Path(__file__).resolve().parents[3]
IMPORT_SUFFIXES = (".json", ".inp", ".kml", ".kmz", ".geojson", ".gpkg", ".dxf", ".zip")
PLAN_MIMES = {"image/png": ".png", "image/jpeg": ".jpg"}


def texts() -> Json:
    return load_config("ui_fr")["carte"]


def _msg(key: str, **values: Any) -> str:
    return texts()["messages"][key].format(**values)


def _r(x: Any, nd: int = 3) -> Any:
    return round(float(x), nd) if isinstance(x, int | float) and not isinstance(x, bool) else x


def _l_s(v_m3_s: float) -> float:
    """Flow for the screen (config units.display, m3/s -> L/s)."""
    label, factor = load_config("network_design")["units"]["display"]["m3/s"]
    return float(v_m3_s) * float(factor)


# --------------------------------------------------------------------------- #
# Contracts
# --------------------------------------------------------------------------- #


def _sv(sv: m.Sourced | None) -> Json | None:
    return None if sv is None else {"value": sv.value, "unit": sv.unit, "source": sv.source,
                                    "note": sv.note}  # fmt: skip


def project_contract(p: m.Project) -> Json:
    """Nodes, pipes, zones of the drawing: positions (x, y and lon, lat), live label values."""
    nodes = []
    for n in sorted(p.nodes.values(), key=lambda k: topology.natural_key(k.name)):
        z = n.props.get("elevation_m")
        d = n.props.get("demand_m3_s")
        nodes.append({
            "id": n.id, "name": n.name, "kind": n.kind, "x": n.point.x, "y": n.point.y,
            "lon": n.point.lon, "lat": n.point.lat, "device": n.ends is not None,
            "z": None if z is None else _r(z.value), "z_source": None if z is None else z.source,
            "demand_l_s": None if d is None else _r(_l_s(float(d.value)), 4),  # type: ignore[arg-type]
            "props": {k: _sv(v) for k, v in n.props.items()},
        })  # fmt: skip
    pipes = []
    for q in sorted(p.pipes.values(), key=lambda k: topology.natural_key(k.name)):
        pipes.append({
            "id": q.id, "name": q.name, "from": q.from_node, "to": q.to_node,
            "pts": [[v.x, v.y, v.lon, v.lat] for v in q.vertices],
            "de_mm": q.de_mm.value, "pn_bar": q.pn_bar.value, "material": q.material.value,
            "section_source": q.de_mm.source, "status": q.status.value,
            "length_m": _r(q.length_m, 2), "length_study": q.length_is_study,
        })  # fmt: skip
    zones = [{"id": z.id, "name": z.name, "pts": [[v.x, v.y, v.lon, v.lat] for v in z.polygon]}
             for z in p.zones.values()]  # fmt: skip
    return {"name": p.name, "crs_epsg": p.crs_epsg, "nodes": nodes, "pipes": pipes,
            "zones": zones, "length_m": _r(sum(q.length_m for q in p.pipes.values()), 1),
            "history": len(p.history)}  # fmt: skip


def finding_contract(f: topology.Finding, i: int, p: m.Project | None = None) -> Json:
    """One check: message, objects, location (x, y and lon, lat for the zoom), fix, auto-fix."""
    ll = None
    if f.location is not None and p is not None and p.crs_epsg is not None:
        (q,) = m.make_points(p, xy=[f.location])
        ll = [q.lon, q.lat]
    return {"id": f"fix-{i}", "code": f.code, "severity": f.severity, "message": f.message,
            "objects": f.objects, "location": f.location, "location_lonlat": ll, "fix": f.fix,
            "action": f.action.model_dump(mode="json") if f.action else None,
            "step": f.step.id}  # fmt: skip


def explanations(codes: list[str]) -> dict[str, str]:
    """Rules text (no AI) of each check or alert code met: shown without any click."""
    table = texts()["assistant"]["codes"]
    return {c: table.get(c, texts()["assistant"]["code_unknown"]) for c in dict.fromkeys(codes)}


def _case_contract(p: m.Project, res: calc.CaseResult) -> Json:
    """Steady case: node pressures / heads and pipe flows / velocities by model id, with their
    class (calc.node_class / pipe_class); invalid = no value at all (never shown as a result)."""
    out: Json = {"case": res.case, "title": res.title, "valid": res.valid,
                 "invalid_reason": res.invalid_reason,
                 "alerts": [{"code": a.code, "severity": a.severity, "message": a.message,
                             "objects": a.objects} for a in res.alerts]}  # fmt: skip
    if not res.valid:
        return out
    lim = calc.result_limits(p)
    nodes, pipes = {}, {}
    for nd in res.nodes.values():
        if nd.id is not None and nd.id in p.nodes:
            nodes[nd.id] = {"p_m": _r(nd.pressure_m, 2), "h_m": _r(nd.head_m, 2),
                            "cls": calc.node_class(nd.pressure_m, lim)
                            if nd.kind in calc.io_inp.JUNCTION_KINDS else None}  # fmt: skip
    for lk in res.links.values():
        if lk.kind == "pipe" and lk.id in p.pipes:
            pipes[lk.id] = {"q_l_s": _r(_l_s(lk.flow_m3_s), 3), "v_m_s": _r(lk.velocity_m_s, 3),
                            "dh_m": _r(lk.headloss_m, 3),
                            "cls": calc.pipe_class(lk.velocity_m_s, lim)}  # fmt: skip
    out |= {"nodes": nodes, "pipes": pipes, "limits": {k: _r(v) for k, v in lim.items()}}
    return out


def _series_contract(p: m.Project, res: calc.CaseResult) -> Json:
    """24 h case: per hour, node pressure + class and pipe flow (L/s), by model id."""
    out: Json = {"case": res.case, "title": res.title, "valid": res.valid,
                 "invalid_reason": res.invalid_reason,
                 "alerts": [{"code": a.code, "severity": a.severity, "message": a.message,
                             "objects": a.objects} for a in res.alerts]}  # fmt: skip
    if not res.valid or res.series is None:
        return out
    s = res.series
    lim = calc.result_limits(p)
    node_by_name = {n.name: n for n in p.nodes.values()}
    pipe_by_name = {q.name: q.id for q in p.pipes.values()}
    hours = [t / 3600.0 for t in s.times_s]
    nodes = {}
    for name, values in s.pressure_m.items():
        n = node_by_name.get(name)
        if n is None:
            continue
        junction = n.kind in calc.io_inp.JUNCTION_KINDS
        nodes[n.id] = {"p_m": [_r(v, 2) for v in values],
                       "cls": [calc.node_class(v, lim) if junction else None for v in values]}  # fmt: skip
    pipes = {pipe_by_name[k]: [_r(_l_s(v), 3) for v in vals]
             for k, vals in s.flow_m3_s.items() if k in pipe_by_name}  # fmt: skip
    tanks = {node_by_name[k].id: [_r(v, 3) for v in vals]
             for k, vals in s.tank_level_m.items() if k in node_by_name}  # fmt: skip
    out |= {"hours": hours, "nodes": nodes, "pipes": pipes, "tanks": tanks,
            "limits": {k: _r(v) for k, v in lim.items()}}  # fmt: skip
    return out


def calc_contract(p: m.Project, res: calc.CalcResult) -> Json:
    cases = {}
    for k, c in res.cases.items():
        cases[k] = _series_contract(p, c) if k == "extended" else _case_contract(p, c)
    codes = [a.code for c in res.cases.values() for a in c.alerts]
    return {"cases": cases, "valid": res.valid, "explanations": explanations(codes),
            "options": res.options.model_dump(mode="json")}  # fmt: skip


def design_contract(ch: outputs.Chain) -> Json:
    """Dimensionnement, Équipements & PN, Quantités & coût: values of the design result."""
    summ = outputs.summary(ch)
    out: Json = {"summary": summ, "stopped": ch.stopped,
                 "findings": [finding_contract(f, i, ch.project) for i, f in enumerate(ch.findings)]}  # fmt: skip
    r = ch.result
    if r is None:
        return out
    res = outputs.results_json(ch, {})
    final = {}
    if ch.final is not None:
        for k, c in ch.final.cases.items():
            final[k] = (_series_contract if k == "extended" else _case_contract)(r.project, c)
    names = {q.id: q.name for q in r.project.pipes.values()}
    out |= {
        "sections": res["sections"],
        "iterations": [x.model_dump(mode="json") for x in r.diameters.iterations],
        "n_iterations": r.diameters.n_iterations, "converged": r.diameters.converged,
        "upsizing": [x.model_dump(mode="json") for x in r.diameters.upsizing],
        "pipes": [{**v, "pipe_name": names.get(k, k)} for k, v in res["pipes"].items()],
        "protections": res["protections"], "optimisation": res["optimisation"],
        "quantities": res["quantities"], "messages": res["messages"],
        "total_cost": r.total_cost, "currency": r.currency, "price_label": r.price_label,
        "ok": r.ok, "failed": r.failed, "final": final,
        "project": project_contract(r.project),
        "checks": [{"id": s.id, "title": s.title, "ok": s.check.ok, "lhs": s.check.lhs,
                    "rhs": s.check.rhs, "unit": s.check.unit, "criterion": s.check.criterion}
                   for s in ch.trace.checks() if s.id.startswith("M13.DESIGN.CHK.")],
    }  # fmt: skip
    return out


# --------------------------------------------------------------------------- #
# Workspace
# --------------------------------------------------------------------------- #


class Workspace:
    """Project being edited, its undo / redo states and the results of its current revision."""

    def __init__(self, out_root: Path = DEFAULT_OUT_ROOT, demo_path: Path = demo_village.PATH,
                 dem_dir: Path | None = None, dem_cache: Path | None = None,
                 env: Mapping[str, str] | None = None, dem_opener: Any = None) -> None:  # fmt: skip
        self.out_root = Path(out_root)
        self.demo_path = Path(demo_path)
        self.dem_dir = dem_dir
        self.dem_cache = dem_cache
        self.env = env
        self.dem_opener = dem_opener  # tests: opens a tile without Internet
        self.lock = threading.RLock()
        self.undo_stack: list[m.Project] = []
        self.redo_stack: list[m.Project] = []
        self.revision = 0
        self.notes: list[str] = []
        self.plan: Json | None = None  # {name, mime, data, width, height, fit}
        self._cache: dict[str, tuple[int, Any]] = {}
        self.last_outputs: outputs.CarteOutputs | None = None
        self.project = m.load(self.demo_path)

    # ---- state ----

    @property
    def inputs_dir(self) -> Path:
        return self.out_root / texts()["inputs_folder"]

    @property
    def file(self) -> Path:
        return self.inputs_dir / f"{slugify(self.project.name)}.json"

    def _set(self, project: m.Project, notes: list[str], *, history: bool = True) -> None:
        depth = int(load_config("network_design")["editor"]["undo_depth"])
        if history:
            self.undo_stack.append(self.project)
            del self.undo_stack[:-depth]
            self.redo_stack.clear()
        self.project = project
        self.revision += 1
        self.notes = notes

    def state(self) -> Json:
        return {"revision": self.revision, "can_undo": bool(self.undo_stack),
                "can_redo": bool(self.redo_stack), "notes": self.notes,
                "saved_file": str(self.file.relative_to(self.out_root.parent))
                if self.file.is_file() else None}  # fmt: skip

    def meta(self) -> Json:
        c = load_config("network_design")
        mp = load_config("etude_aep")["studio"]["map"]
        return {"labels": texts(), "prototype": texts()["prototype"],
                "snap": {"px": c["snap"]["tolerance_px"], "m": c["snap"]["tolerance_m"]},
                "plan": {k: c["plan"][k] for k in ("min_points", "max_points", "residual_warn_m",
                                                   "max_image_bytes")},
                "layers": [{k: x[k] for k in ("name", "url", "max_zoom", "attribution",
                                              "attribution_url")} for x in mp["layers"]],
                "node_kinds": list(m.NODE_PROPS), "materials": sorted(load_config("pipes")["materials"]),
                "de_catalogue_mm": c["design_auto"]["de_catalogue_mm"]}  # fmt: skip

    def contract(self) -> Json:
        with self.lock:
            return {"meta": self.meta(), "project": project_contract(self.project),
                    **self.state(), "plan": self.plan_contract()}  # fmt: skip

    # ---- load / save / import ----

    def load_demo(self) -> Json:
        with self.lock:
            self._set(m.load(self.demo_path), [_msg("demo_loaded")])
            return self.contract()

    def load_project(self, data: Any) -> Json:
        with self.lock:
            try:
                p = m.Project.model_validate(data)
            except ValueError as exc:
                raise NetworkError(422, [_msg("invalid_project", error=_short(exc))]) from None
            self._set(p, [_msg("loaded", name=p.name)])
            return self.contract()

    def import_file(self, name: str, content_b64: str) -> Json:
        suffix = Path(name).suffix.lower()
        if suffix not in IMPORT_SUFFIXES or Path(name).name != name or not name.strip():
            raise NetworkError(422, [_msg("import_type", types=", ".join(IMPORT_SUFFIXES))])
        try:
            data = base64.b64decode(content_b64, validate=True)
        except (binascii.Error, ValueError):
            raise NetworkError(422, [_msg("body")]) from None
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = Path(tmp) / name
            path.write_bytes(data)
            try:
                if suffix == ".zip":  # Shapefile set in a zip
                    import zipfile

                    with zipfile.ZipFile(path) as z:
                        members = [i for i in z.namelist() if Path(i).name == i]
                        z.extractall(tmp, members)
                    shp = sorted(Path(tmp).glob("*.shp"))
                    if not shp:
                        raise ValueError(_msg("no_shp"))
                    imp = io_gis.import_file(shp[0])
                    project, warnings = imp.project, list(imp.warnings)
                else:
                    project, warnings = outputs.load_input(path)
            except (ValueError, OSError, KeyError) as exc:
                raise NetworkError(422, [_msg("import_failed", name=name, error=_short(exc))]) from None
        with self.lock:
            self._set(project, [_msg("imported", name=name), *warnings])
            return self.contract()

    def save(self) -> Json:
        with self.lock:
            m.save(self.project, self.file)
            self.notes = [_msg("saved", file=self.state()["saved_file"])]
            return self.contract()

    # ---- editing ----

    def edit(self, body: Mapping[str, Any]) -> Json:
        op = body.get("op")
        at = None
        with self.lock:
            p = self.project
            try:
                if op == "draw_pipe":
                    e = edit.draw_pipe(p, body["points"], material=body.get("material"),
                                       de_mm=body.get("de_mm"), pn_bar=body.get("pn_bar"), at=at)  # fmt: skip
                elif op == "place_node":
                    e = edit.place_node(p, body["kind"], body["point"], at=at)
                elif op == "move_node":
                    e = edit.move_node(p, body["node"], body["point"], at=at)
                elif op == "split_pipe":
                    e = edit.split_at(p, body["pipe"], body["point"], at=at)
                elif op == "delete":
                    e = edit.delete_object(p, body["target"], at=at)
                elif op == "set":
                    e = edit.set_field(p, body["target"], body["field"], body["value"],
                                       body.get("unit"), at=at)  # fmt: skip
                elif op == "renumber":
                    q = naming.renumber(p)
                    e = edit.Edited(q, [], [], [_msg("renumbered")])
                else:
                    raise NetworkError(422, [_msg("unknown_op", op=op)])
            except KeyError as exc:
                raise NetworkError(422, [_msg("missing_field", field=str(exc))]) from None
            except (ValueError, TypeError) as exc:
                raise NetworkError(422, [_short(exc)]) from None
            self._set(e.project, e.notes)
            return {**self.contract(), "changed": e.ids,
                    "steps": [s.model_dump(mode="json") for s in e.steps]}  # fmt: skip

    def undo(self) -> Json:
        with self.lock:
            if not self.undo_stack:
                raise NetworkError(409, [_msg("nothing_to_undo")])
            self.redo_stack.append(self.project)
            self._set(self.undo_stack.pop(), [_msg("undone")], history=False)
            return self.contract()

    def redo(self) -> Json:
        with self.lock:
            if not self.redo_stack:
                raise NetworkError(409, [_msg("nothing_to_redo")])
            self.undo_stack.append(self.project)
            self._set(self.redo_stack.pop(), [_msg("redone")], history=False)
            return self.contract()

    # ---- scanned plan ----

    def plan_contract(self) -> Json | None:
        if self.plan is None:
            return None
        return {k: self.plan.get(k) for k in ("name", "mime", "width", "height", "fit")} | {
            "url": f"/api/carte/plan/image?v={self.plan['version']}"}

    def set_plan(self, body: Mapping[str, Any]) -> Json:
        mime = body.get("mime")
        if mime not in PLAN_MIMES:
            raise NetworkError(422, [_msg("plan_type")])
        try:
            data = base64.b64decode(body.get("content_b64", ""), validate=True)
        except (binascii.Error, ValueError):
            raise NetworkError(422, [_msg("body")]) from None
        limit = int(load_config("network_design")["plan"]["max_image_bytes"])
        if not data or len(data) > limit:
            raise NetworkError(422, [_msg("plan_size", mb=limit // 1_000_000)])
        w, h = int(body.get("width", 0)), int(body.get("height", 0))
        if w <= 0 or h <= 0:
            raise NetworkError(422, [_msg("plan_size_px")])
        with self.lock:
            version = (self.plan or {}).get("version", 0) + 1
            self.plan = {"name": str(body.get("name", "plan"))[:80], "mime": mime, "data": data,
                         "width": w, "height": h, "fit": None, "version": version}  # fmt: skip
            return self.contract()

    def fit_plan(self, body: Mapping[str, Any]) -> Json:
        with self.lock:
            if self.plan is None:
                raise NetworkError(409, [_msg("no_plan")])
            try:
                ground = [edit.point_xy(self.project, q) for q in body["points"]]
                a = edit.affine_fit(body["pixels"], ground)
            except KeyError as exc:
                raise NetworkError(422, [_msg("missing_field", field=str(exc))]) from None
            except (ValueError, TypeError) as exc:
                raise NetworkError(422, [_short(exc)]) from None
            w, h = self.plan["width"], self.plan["height"]
            corners_xy = [edit.apply_affine(a.matrix, uv) for uv in ((0, 0), (w, 0), (0, h), (w, h))]
            crs = self.project.crs_epsg is not None
            corners_ll = ([[q.lon, q.lat] for q in m.make_points(self.project, xy=corners_xy)]
                          if crs else None)  # fmt: skip
            self.plan["fit"] = {
                "matrix": a.matrix, "kind": a.kind, "residuals_m": [_r(x) for x in a.residuals_m],
                "rms_m": _r(a.rms_m), "scale_m_per_px": a.scale_m_per_px,
                "corners_xy": corners_xy, "corners_lonlat": corners_ll,
                "steps": [s.model_dump(mode="json") for s in a.steps],
                "ok": bool(a.steps[-1].check and a.steps[-1].check.ok),
            }  # fmt: skip
            return self.contract()

    def plan_image(self) -> tuple[bytes, str]:
        if self.plan is None:
            raise NetworkError(404, [_msg("no_plan")])
        return self.plan["data"], self.plan["mime"]

    def clear_plan(self) -> Json:
        with self.lock:
            self.plan = None
            return self.contract()

    # ---- checks and fixes ----

    def checks(self) -> Json:
        with self.lock:
            p = self.project
            found = topology.check(p)
            return {"revision": self.revision, "findings": [finding_contract(f, i, p) for i, f in enumerate(found)],
                    "counts": topology.counts(found), "explanations": explanations([f.code for f in found]),
                    "names": {k: v.name for k, v in (*p.nodes.items(), *p.pipes.items())}}  # fmt: skip

    def fix(self, action: Mapping[str, Any]) -> Json:
        """Auto-fix of a current finding only (the same action as the check offers)."""
        try:
            fa = topology.FixAction.model_validate(action)
        except ValueError:
            raise NetworkError(422, [_msg("bad_action")]) from None
        with self.lock:
            offered = [f.action for f in topology.check(self.project) if f.action is not None]
            if fa not in offered:
                raise NetworkError(409, [_msg("stale_action")])
            try:
                fixed = topology.apply_fix(self.project, fa)
            except ValueError as exc:
                raise NetworkError(422, [_short(exc)]) from None
            self._set(fixed.project, [_msg("fixed", label=fa.label)])
            return {**self.contract(), "checks": self.checks()}

    # ---- elevations ----

    def _ot_enabled(self) -> bool:
        from hydra_etudes.m11_etude_aep import studio as m11

        ecfg = load_config("etude_aep")["studio"]["map"]["elevation"]
        return bool(m11.api_key(ecfg, self.env))  # the key itself never leaves this line

    def elevations(self) -> Json:
        with self.lock:
            p = self.project
            files = elevation.local_dem_files(self.dem_dir)
            rows = []
            for n in sorted(p.nodes.values(), key=lambda k: topology.natural_key(k.name)):
                z = n.props.get("elevation_m")
                rows.append({"id": n.id, "name": n.name, "kind": n.kind,
                             "z": None if z is None else _r(z.value, 2),
                             "source": None if z is None else z.source,
                             "note": "" if z is None else z.note})  # fmt: skip
            missing = [r["name"] for r in rows if r["z"] is None]
            return {"rows": rows, "missing": missing, "local_files": [f.name for f in files],
                    "opentopography": self._ot_enabled(), "revision": self.revision}  # fmt: skip

    def _copernicus(self) -> elevation.DemGrid:
        """Grid of the open Copernicus tiles (outils/mnt.py): no key; from the cache when it is there."""
        from hydra_etudes.outils import mnt
        from hydra_etudes.outils.base import OutilError

        ecfg = load_config("etude_aep")["studio"]["map"]["elevation"]
        points = elevation.wgs84_points(self.project)
        if not points:
            raise NetworkError(422, [elevation.NO_WGS84])
        try:
            grid, _ = mnt.grid_for(points, self.dem_cache, self.dem_opener)
        except OutilError as exc:
            raise NetworkError(422, exc.errors) from None
        return elevation.DemGrid(grid, "wgs84", ecfg["dataset_label"],
                                 load_config("network_design")["dem"]["sampling"])  # fmt: skip

    def assign(self, body: Mapping[str, Any]) -> Json:
        """Elevations from a local grid (data/dem/), Copernicus or OpenTopography (explicit click only)."""
        source = body.get("source")
        with self.lock:
            if source == "local":
                files = {f.name: f for f in elevation.local_dem_files(self.dem_dir)}
                name = body.get("file") or next(iter(files), None)
                if name not in files:
                    raise NetworkError(404, [_msg("no_grid")])
                try:
                    grid = elevation.load_local_dem(files[name])
                except ValueError as exc:
                    raise NetworkError(422, [_short(exc)]) from None
            elif source == "copernicus":
                grid = self._copernicus()
            elif source == "opentopography":
                grid, message = elevation.opentopography_dem(
                    self.project, allow_fetch=True, env=self.env, cache_dir=self.dem_cache)
                if grid is None:
                    raise NetworkError(422, [message])
            else:
                raise NetworkError(422, [_msg("bad_source")])
            a = elevation.assign_elevations(self.project, dem_grid=grid, by="MNT")
            self._set(a.project, [_msg("elevations_done", label=grid.label, n=len(a.outside))])
            return {**self.elevations(),
                    "findings": [finding_contract(f, i, a.project) for i, f in enumerate(a.findings)],
                    "outside": a.outside, "grid": grid.label, "state": self.state()}  # fmt: skip

    # ---- demands, calculation, design, outputs ----

    def _cached(self, key: str, build: Callable[[], Any]) -> Any:
        hit = self._cache.get(key)
        if hit is not None and hit[0] == self.revision:
            return hit[1]
        value = build()
        self._cache[key] = (self.revision, value)
        return value

    def _prepared(self) -> tuple[m.Project, list[Any], list[Any]]:
        return self._cached("prepared", lambda: outputs.prepare(self.project))

    def demands(self) -> Json:
        with self.lock:
            p, steps, _ = self._prepared()
            rows = []
            for n in sorted(p.nodes.values(), key=lambda k: topology.natural_key(k.name)):
                d = n.props.get("demand_m3_s")
                if d is None:
                    continue
                rows.append({"id": n.id, "name": n.name, "kind": n.kind,
                             "l_s": _r(_l_s(float(d.value)), 4),  # type: ignore[arg-type]
                             "source": d.source, "note": d.note})  # fmt: skip
            return {"rows": rows, "total_l_s": _r(sum(r["l_s"] for r in rows), 4),
                    "zones": len(p.zones),
                    "steps": [s.id for s in steps], "revision": self.revision}  # fmt: skip

    def calc(self) -> Json:
        with self.lock:
            def build() -> Json:
                p, _, _ = self._prepared()
                bad = topology.failures(topology.check(self.project))
                if bad:
                    raise NetworkError(409, [_msg("blocked", n=len(bad))])
                t0 = time.perf_counter()
                res, steps = calc.run(p)
                return {**calc_contract(p, res), "n_steps": len(steps),
                        "runtime_s": _r(time.perf_counter() - t0, 2)}  # fmt: skip

            return {**self._cached("calc", build), "revision": self.revision}

    def chain(self) -> outputs.Chain:
        def build() -> outputs.Chain:
            m.save(self.project, self.file)  # the chain reads the saved project, like the CLI
            return outputs.run_chain(self.file)

        return self._cached("chain", build)

    def design(self) -> Json:
        with self.lock:
            t0 = time.perf_counter()
            ch = self.chain()
            out = self._cached("design", lambda: design_contract(ch))
            return {**out, "revision": self.revision, "runtime_s": _r(time.perf_counter() - t0, 2)}

    def profile(self, pipe_id: str) -> Json:
        with self.lock:
            ch = self.chain()
            if ch.result is None or pipe_id not in ch.result.project.pipes:
                raise NetworkError(404, [_msg("no_profile")])

            def build() -> Json | None:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                    got = outputs.profile_bundle(ch, pipe_id, Path(tmp), date.today().isoformat())
                return None if got is None else profile_contract(got[1])

            data = self._cached(f"profile:{pipe_id}", build)
            if data is None:
                raise NetworkError(404, [_msg("no_profile")])
            return data

    def run_outputs(self) -> Json:
        with self.lock:
            m.save(self.project, self.file)
            try:
                res = outputs.run_outputs(self.file, self.out_root)
            except PermissionError as exc:
                raise NetworkError(409, [_msg("file_open", error=_short(exc))]) from None
            self.last_outputs = res
            return self.files()

    def files(self) -> Json:
        res = self.last_outputs
        labels = texts()["files"]
        if res is None:
            return {"files": [], "folder": None, "stopped": None}
        rows = []
        for kind, path in res.files.items():
            if not path.is_file():
                continue
            base = kind.split("_", 1)[0] if kind.startswith("profile_") else kind
            rows.append({"kind": kind, "name": path.name, "label": labels.get(base, kind),
                         "size": path.stat().st_size,
                         "url": f"/api/carte/files/{kind}"})  # fmt: skip
        return {"files": rows, "folder": str(res.folder.relative_to(self.out_root.parent)),
                "stopped": res.chain.stopped, "runtime_s": _r(res.runtime_s, 2),
                "summary": outputs.summary(res.chain)}  # fmt: skip

    def file_path(self, kind: str) -> Path:
        res = self.last_outputs
        if res is None or kind not in res.files or not res.files[kind].is_file():
            raise NetworkError(404, [_msg("no_file")])
        return res.files[kind]

    # ---- assistant ----

    def compact(self) -> tuple[Json, list[topology.Finding]]:
        """Results the assistant may read (and the only numbers it may write)."""
        p = self.project
        found = topology.check(p)
        c: Json = {"projet": p.name, "noeuds": len(p.nodes), "conduites": len(p.pipes),
                   "longueur_totale_m": _r(sum(q.length_m for q in p.pipes.values()), 1),
                   "controles": [{"action": f"fix-{i}" if f.action else None, "code": f.code,
                                  "gravite": f.severity, "message": f.message,
                                  "correction": f.fix} for i, f in enumerate(found)]}  # fmt: skip
        hit = self._cache.get("calc")
        if hit is not None and hit[0] == self.revision:
            c["alertes"] = [{"cas": k, "code": a["code"], "message": a["message"]}
                            for k, case in hit[1]["cases"].items() for a in case["alerts"]]  # fmt: skip
        hit = self._cache.get("chain")
        if hit is not None and hit[0] == self.revision and hit[1].result is not None:
            s = outputs.summary(hit[1])
            c["cout_tnd"] = _r(s["cost"], 0)
            if s.get("peak_pressure_m"):
                c["pression_pointe_min_m"], c["pression_pointe_max_m"] = (
                    _r(v, 2) for v in s["peak_pressure_m"])
        return c, found

    def assistant(self, question: str, *, provider: str | None = None,
                  ask: Callable[..., Any] | None = None) -> Json:  # fmt: skip
        with self.lock:
            c, found = self.compact()
        return assistant_answer(question, c, found, provider=provider, ask=ask)


def assistant_answer(question: str, c: Json, found: list[topology.Finding], *,
                     provider: str | None = None, ask: Callable[..., Any] | None = None) -> Json:  # fmt: skip
    """Answer of the panel. Rules (no AI): the explanation of each check met. Model: one text
    through the number guard + fixes chosen among the actions of the current checks."""
    from hydra_etudes import assistant as nr

    a = load_config("ai")["assistant"]
    cfg = a["carte"]
    offered = {f"fix-{i}": f.action for i, f in enumerate(found) if f.action is not None}
    rules = rules_answer(found)
    user = cfg["user"].format(question=question, json=json.dumps(c, ensure_ascii=False))
    props = {"texte": {"type": "string"}, "actions": {"type": "array", "items": {"type": "string"}}}
    reply, notice = nr._ask_model(provider, cfg["system_prompt"], user, props, ["texte"], ask)
    base = {"question": question, "actions": [_action(k, v) for k, v in offered.items()]}
    if reply is None:
        who = nr._who(nr.RULES, None, notice)
        return {**base, "text": rules, "source": "regles", "label": a["label_rules"],
                "rejected": [], "reason": None, **who.model_dump()}  # fmt: skip
    text = nr._model_text(reply)
    who = nr._who(reply.provider, reply.model, reply.notice, reply.elapsed_s)
    if text is None:
        reason = a["explain"]["invalid"]
        return {**base, "text": rules, "source": "regles", "label": a["label_rules"],
                "rejected": [], "reason": reason,
                **nr._who(nr.RULES, None, reason, reply.elapsed_s).model_dump()}  # fmt: skip
    g = llm_guard.check(text, c)
    if not g.ok:
        reason = a["explain"]["rejected"].format(numbers=", ".join(g.rejected))
        return {**base, "text": rules, "source": "regles", "label": a["label_rules"],
                "rejected": g.rejected, "reason": reason,
                **nr._who(nr.RULES, None, f"{who.answered_by} : {reason}", reply.elapsed_s).model_dump()}  # fmt: skip
    chosen = reply.data.get("actions") or []
    picked = [k for k in dict.fromkeys(x for x in chosen if isinstance(x, str)) if k in offered]
    dropped = [x for x in chosen if x not in offered]
    return {**base, "actions": [_action(k, offered[k]) for k in picked], "text": text,
            "source": "ia", "label": a["label_ai"], "rejected": [],
            "reason": cfg["dropped"].format(ids=", ".join(map(str, dropped))) if dropped else None,
            **who.model_dump()}  # fmt: skip


def _action(key: str, fa: topology.FixAction | None) -> Json:
    assert fa is not None
    return {"id": key, "label": fa.label, "action": fa.model_dump(mode="json")}


def rules_answer(found: list[topology.Finding]) -> str:
    """Rules text (no AI): one sentence per check met + its explanation; no number of its own."""
    T = texts()["assistant"]
    if not found:
        return T["no_findings"]
    ex = explanations([f.code for f in found])
    lines = [T["intro"].format(n=len(found))]
    for f in found:
        lines.append(f"{f.message} {ex[f.code]} {T['fix_prefix']} {f.fix}".strip())
    return " ".join(lines)


def _short(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return text[:400]


def require_json(content_type: str) -> None:
    if content_type.split(";")[0].strip() != "application/json":
        raise NetworkError(415, [_msg("content_type")])

