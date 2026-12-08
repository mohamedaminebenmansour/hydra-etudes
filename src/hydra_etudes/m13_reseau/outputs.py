"""Every file of a network drawn on the map (spec_M13 §8, step R8). PROTOTYPE.

`run_chain(path)` runs the whole chain on a project file, without writing anything:
load (Hydra project JSON, or KML / KMZ / GeoJSON / SHP / GPKG / DXF / INP by extension) ->
topology checks (a failure stops the chain: the check report is still written) -> elevations
(values of the project; no network fetch, no DEM unless a grid is given) -> demands (point values
of the standpipes / connections, zones) -> calculation before design (peak, static) -> automatic
design (m13_reseau.design) -> calculation of the designed network (peak, static, 24 h).

`run_outputs(path)` writes outputs/reseau-carte-<name>/ (config/reseau_carte_outputs.yaml): note
APD (docx), Excel annexes (layout of the Chaâmba study), georeferenced synoptic DXF (one layer per
object type), one M10 profile drawing per pipe (profils/<pipe>.dxf), EPANET dynamic / static INP,
KML with the result colours, GeoJSON with the results, results and trace (every file says
PROTOTYPE).
A failed simulation is never written as a result: its case says « invalide » and why.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.outputs import check_writable
from hydra_etudes.m10_reseau.profile import Profile
from hydra_etudes.m13_reseau import calc, demand, design, elevation, io_gis, io_inp, topology
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.pipeline import DEFAULT_OUT_ROOT, slugify
from hydra_etudes.trace import CalcStep, Trace


class ChainStopped(Exception):
    """The chain stopped before the design (French reason); the report is still written."""


@dataclass
class Chain:
    """Everything the writers need (no engineering in the writers)."""

    source: Path
    loaded: m.Project  # as read
    project: m.Project  # with elevations and demands (before design)
    import_warnings: list[str]
    findings: list[topology.Finding]
    before: calc.CalcResult | None = None  # drawn sections
    result: design.DesignResult | None = None
    final: calc.CalcResult | None = None  # designed network
    stopped: str | None = None  # French reason when the chain stopped
    steps: list[CalcStep] = field(default_factory=list)
    cfg: Mapping[str, Any] = field(default_factory=lambda: load_config("reseau_carte_outputs"))

    @property
    def designed(self) -> m.Project:
        return self.result.project if self.result is not None else self.project

    @property
    def trace(self) -> Trace:
        return Trace(steps=m.unique_steps(self.steps))


@dataclass
class CarteOutputs:
    chain: Chain
    folder: Path
    files: dict[str, Path]  # kind -> file (profiles: profile_<pipe name>)
    runtime_s: float


# --------------------------------------------------------------------------- #
# Load
# --------------------------------------------------------------------------- #


def load_input(path: str | Path) -> tuple[m.Project, list[str]]:
    """Hydra project JSON (format hydra-m13-reseau), else an import by extension. Raises
    FileNotFoundError, or ValueError with a French message (file not readable)."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError(f"Fichier JSON illisible ({exc})") from exc
        if isinstance(data, dict) and data.get("format") == m.FORMAT:
            try:
                return m.Project.model_validate(data), []
            except ValueError as exc:
                raise ValueError(f"Projet Hydra non valide : {exc}") from exc
    try:
        imp = io_gis.import_file(path)
    except io_gis.NetworkFileError as exc:
        raise ValueError(" ; ".join(exc.errors)) from exc
    except (OSError, KeyError, IndexError, TypeError) as exc:  # damaged file of a known type
        raise ValueError(f"Fichier {path.name} illisible ({exc})") from exc
    return imp.project, list(imp.warnings)


# --------------------------------------------------------------------------- #
# Chain
# --------------------------------------------------------------------------- #


def _demands(project: m.Project) -> tuple[m.Project, list[CalcStep]]:
    """Point demands (standpipes, connections) + zones, summed per node, stored on the model."""
    parts: list[demand.Demands] = []
    steps: list[CalcStep] = []
    if any(n.kind in ("standpipe", "connection") for n in project.nodes.values()):
        d, s = demand.point_demands(project)
        parts.append(d)
        steps += s
    if project.zones:
        d, s = demand.zone_demands(project)
        parts.append(d)
        steps += s
    if not parts:
        return project, steps
    total, s = demand.combine(*parts)
    return demand.store(project, total), steps + s


def prepare(project: m.Project, *, dem_grid: elevation.DemGrid | None = None
            ) -> tuple[m.Project, list[CalcStep], list[topology.Finding]]:  # fmt: skip
    """Elevations (values of the project, + the grid if given) then demands stored on the model:
    the project the calculation runs on (before design). (project, steps, DEM findings)."""
    el = elevation.assign_elevations(project, dem_grid=dem_grid)
    out, s = _demands(el.project)
    return out, [*el.steps, *s], list(el.findings)


def run_chain(path: str | Path, *, dem_grid: elevation.DemGrid | None = None,
              optimise: bool | None = None) -> Chain:  # fmt: skip
    """Whole chain on one file (see the module text). Raises FileNotFoundError / ValueError when
    the file cannot be read; a stop later in the chain is `Chain.stopped` (French)."""
    loaded, warnings = load_input(path)
    ch = Chain(source=Path(path), loaded=loaded, project=loaded, import_warnings=warnings,
               findings=[])  # fmt: skip
    ch.findings = topology.check(loaded)
    ch.steps += [f.step for f in ch.findings]
    bad = topology.failures(ch.findings)
    if bad:
        ch.stopped = (f"{len(bad)} contrôle(s) topologique(s) bloquant(s) : calcul arrêté avant le "
                      "dimensionnement. Corriger le dessin (voir le rapport des contrôles).")  # fmt: skip
        return ch
    project, s, found = prepare(loaded, dem_grid=dem_grid)
    ch.steps += s
    ch.findings += found
    ch.project = project
    ch.before, s = calc.run(project, ("peak", "static"))
    ch.steps += s
    try:
        ch.result, s = design.design(project, optimise=optimise)
    except ValueError as exc:
        ch.stopped = f"Dimensionnement impossible : {exc}"
        return ch
    ch.steps += s
    cases = ch.cfg["cases"]
    ch.final, s = calc.run(ch.result.project, cases)
    ch.steps += s
    return ch


# --------------------------------------------------------------------------- #
# Numbers shared by the CLI, the note and the workbook
# --------------------------------------------------------------------------- #


def pressure_range(res: calc.CaseResult | None) -> tuple[float, float] | None:
    """(min, max) pressure at the junctions of the model (not the downstream junction of a drawn
    device) of a valid steady case; None otherwise."""
    if res is None or not res.valid or not res.nodes:
        return None
    p = [r.pressure_m for r in res.nodes.values()
         if r.id is not None and r.kind in io_inp.JUNCTION_KINDS]
    return (min(p), max(p)) if p else None


def section_changes(ch: Chain) -> list[dict[str, Any]]:
    """One row per pipe: DE / PN drawn and designed."""
    if ch.result is None:
        return []
    rows = []
    for pid in sorted(ch.project.pipes, key=lambda i: topology.natural_key(ch.project.pipes[i].name)):
        a, b = ch.project.pipes[pid], ch.result.project.pipes[pid]
        rows.append({"id": pid, "pipe": a.name, "de_before": float(a.de_mm.value),  # type: ignore[arg-type]
                     "de_after": float(b.de_mm.value), "pn_before": float(a.pn_bar.value),  # type: ignore[arg-type]
                     "pn_after": float(b.pn_bar.value)})  # type: ignore[arg-type]  # fmt: skip
    return rows


def summary(ch: Chain) -> dict[str, Any]:
    """Key numbers (CLI, note, results.json)."""
    p = ch.designed
    out: dict[str, Any] = {
        "name": p.name, "n_nodes": len(p.nodes), "n_pipes": len(p.pipes),
        "nodes_by_kind": dict(sorted(Counter(n.kind for n in p.nodes.values()).items())),
        "length_m": sum(x.length_m for x in p.pipes.values()),
        "topology": dict(topology.counts(ch.findings)), "stopped": ch.stopped,
    }  # fmt: skip
    tr = ch.trace
    out["n_steps"], out["n_checks"] = len(tr), len(tr.checks())
    out["failed"] = [s.id for s in tr.failed_checks()]
    if ch.result is None:
        return out
    rows = section_changes(ch)
    r = ch.result
    peak = ch.final.cases.get("peak") if ch.final else None
    static = ch.final.cases.get("static") if ch.final else None
    out |= {
        "de_before": dict(sorted(Counter(f"DE {x['de_before']:g}" for x in rows).items())),
        "de_after": dict(sorted(Counter(f"DE {x['de_after']:g}" for x in rows).items())),
        "pn_after": dict(sorted(Counter(f"PN {x['pn_after']:g}" for x in rows).items())),
        "n_upsized": sum(x["de_after"] > x["de_before"] for x in rows),
        "n_downsized": sum(x["de_after"] < x["de_before"] for x in rows),
        "n_pn_changed": sum(x["pn_after"] != x["pn_before"] for x in rows),
        "ventouses": sum(x.n_ventouses for x in r.pipes.values()),
        "vidanges": sum(x.n_vidanges for x in r.pipes.values()),
        "protections": dict(Counter(x.kind for x in r.protections)),
        "cost": r.total_cost, "currency": r.currency, "price_label": r.price_label,
        "peak_pressure_m": pressure_range(peak), "static_pressure_m": pressure_range(static),
        "cases_valid": {k: c.valid for k, c in (ch.final.cases.items() if ch.final else [])},
        "design_ok": r.ok,
    }  # fmt: skip
    return out


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #


def folder_name(name: str, cfg: Mapping[str, Any] | None = None) -> str:
    """'village_demo' -> 'reseau-carte-village-demo'."""
    cfg = cfg or load_config("reseau_carte_outputs")
    return f"{cfg['folder_prefix']}{slugify(name)}"


def write_inp(ch: Chain, case: str, path: Path) -> None:
    """EPANET file of a case of the designed network (demands of the case), PROTOTYPE title."""
    import wntr

    opts = calc.options()
    wn, _, _ = calc.build(ch.designed, case, opts)
    wn.title = [ch.cfg["notice_ascii"], f"Hydra M13 {slugify(ch.designed.name)} - cas {case}"]
    wntr.network.write_inpfile(wn, str(path), units=wn.options.hydraulic.inpfile_units)


def _colours(ch: Chain) -> tuple[dict[str, str] | None, dict[str, str] | None]:
    peak = ch.final.cases.get("peak") if ch.final else None
    try:
        return calc.result_colours(ch.designed, peak) if peak else (None, None)
    except ValueError:  # invalid result: no colour (never shown as a result)
        return None, None


def write_kml(ch: Chain, path: Path) -> None:
    pipes, nodes = _colours(ch)
    io_gis.export_kml(ch.designed, path, colours=pipes, node_colours=nodes)
    ns = io_gis.KML_NS
    ET.register_namespace("", ns)
    tree = ET.parse(path)
    doc = tree.getroot().find(f"{{{ns}}}Document")
    assert doc is not None
    desc = ET.Element(f"{{{ns}}}description")
    legend = ch.cfg["kml_legend"] if pipes else "Simulation invalide : aucune couleur de résultat"
    desc.text = f"{ch.cfg['notice']} / {ch.cfg['notice_en']}. {legend}"
    doc.insert(1, desc)
    tree.write(path, encoding="utf-8", xml_declaration=True)


def _results_by_id(ch: Chain) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    """Results of the valid steady cases per node / pipe id (none for an invalid case)."""
    nodes: dict[str, dict[str, float]] = {}
    pipes: dict[str, dict[str, float]] = {}
    for case, key in (("peak", "pointe"), ("static", "statique")):
        res = ch.final.cases.get(case) if ch.final else None
        if res is None or not res.valid:
            continue
        for r in res.nodes.values():
            if r.id is not None:
                nodes.setdefault(r.id, {}).update({f"p_{key}_m": round(r.pressure_m, 3),
                                                   f"h_{key}_m": round(r.head_m, 3)})  # fmt: skip
        for lk in res.links.values():
            if lk.kind == "pipe" and lk.id is not None:
                pipes.setdefault(lk.id, {}).update({f"q_{key}_l_s": round(1000 * lk.flow_m3_s, 4),
                                                    f"v_{key}_m_s": round(lk.velocity_m_s, 4)})  # fmt: skip
    return nodes, pipes


def write_geojson(ch: Chain, path: Path) -> None:
    io_gis.export_geojson(ch.designed, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    nodes, pipes = _results_by_id(ch)
    for f in data["features"]:
        props = f["properties"]
        props |= (nodes if f["geometry"]["type"] == "Point" else pipes).get(props.get("id"), {})
    data = {"type": data.pop("type"), "name": data.pop("name"),
            "notice": f"{ch.cfg['notice']} / {ch.cfg['notice_en']}", **data}  # fmt: skip
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def write_synoptic(ch: Chain, path: Path) -> None:
    """io_gis.export_dxf (read back by the M13 DXF import) + one layer per node type, labels of
    the pipes (DE / PN), protections, title with the notice and the CRS."""
    import ezdxf

    d = ch.cfg["drawing"]
    p = ch.designed
    io_gis.export_dxf(p, path)
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    h, r = float(d["text_height_m"]), float(d["symbol_radius_m"])
    for layer in (d["labels_layer"], d["protections_layer"], d["title_layer"]):
        doc.layers.add(layer)
    for n in p.nodes.values():
        layer = f"{d['layer_prefix']}{n.kind.upper()}"
        if layer not in doc.layers:
            doc.layers.add(layer)
        msp.add_circle((n.point.x, n.point.y), r, dxfattribs={"layer": layer})
        msp.add_text(n.name, height=h, dxfattribs={"layer": layer}).set_placement(
            (n.point.x + r, n.point.y + r))
    for x in p.pipes.values():
        v = x.vertices[len(x.vertices) // 2 - 1], x.vertices[len(x.vertices) // 2]
        mx, my = (v[0].x + v[1].x) / 2, (v[0].y + v[1].y) / 2
        text = f"{x.name} DE {float(x.de_mm.value):g} PN {float(x.pn_bar.value):g} " \
               f"L {x.length_m:.0f} m"  # type: ignore[arg-type]  # fmt: skip
        msp.add_text(text, height=h * 0.8, dxfattribs={"layer": d["labels_layer"]}).set_placement(
            (mx, my))
    for pr in ch.result.protections if ch.result else []:
        msp.add_circle((pr.x, pr.y), 2 * r, dxfattribs={"layer": d["protections_layer"]})
        msp.add_text(f"{pr.kind} {pr.pipe} PK {pr.pk_m:.0f} m, cote {pr.level_m:.2f} m",
                     height=h, dxfattribs={"layer": d["protections_layer"]}).set_placement(
            (pr.x + 2 * r, pr.y - 2 * r))  # fmt: skip
    xs = [n.point.x for n in p.nodes.values()]
    ys = [n.point.y for n in p.nodes.values()]
    crs = f"EPSG:{p.crs_epsg}" if p.crs_epsg else "coordonnées locales (sans système)"
    for k, text in enumerate((ch.cfg["notice"], ch.cfg["notice_en"],
                              f"{p.name} – synoptique géoréférencé, {crs}, 1 unité = 1 m")):  # fmt: skip
        msp.add_text(text, height=2 * h, dxfattribs={"layer": d["title_layer"]}).set_placement(
            (min(xs), min(ys) - 4 * h * (k + 2)))
    doc.header.custom_vars.append("HYDRA_EPSG", str(p.crs_epsg or ""))
    doc.header.custom_vars.append("HYDRA_NOTICE", ch.cfg["notice_en"])
    doc.saveas(path)


def _pipe_profile(ch: Chain, pid: str) -> tuple[Profile, str, str] | None:
    """M10 profile of a designed pipe from the upstream end of the peak flow, and its ends."""
    r = ch.result
    assert r is not None
    p = r.project.pipes[pid]
    prof = design.model_profile(r.project, p)
    if prof is None:
        return None
    up, down = design._ends_in_flow(r.project, r.peak, pid)
    if up != p.from_node:
        prof = design.reverse_profile(prof)
    return prof, up, down


def profile_bundle(ch: Chain, pid: str, tmp: Path, date: str,
                   ncfg: Mapping[str, Any] | None = None) -> tuple[str, Any] | None:  # fmt: skip
    """M10 bundle of one designed PE100 pipe (file name, NetworkBundle): the profile of the model
    elevations, DE / PN designed, Q and H0 of the peak case, Hs of the static case (M10 run for
    the drawing and the Studio Profils view). None: no profile or not PE100. `tmp` = a folder for
    the M10 input files."""
    from hydra_etudes.m10_reseau.bundle import make_bundle
    from hydra_etudes.m10_reseau.scenarios import run_profile

    r = ch.result
    if r is None or pid not in r.project.pipes:
        return None
    if ncfg is None:
        ncfg = {**load_config("network_outputs"), "notice": ch.cfg["notice"],
                "notice_en": ch.cfg["notice_en"]}  # fmt: skip
    got = _pipe_profile(ch, pid)
    if got is None:
        return None
    prof, up, down = got
    p = r.project.pipes[pid]
    if str(p.material.value) != "PE100":
        return None  # M10 drawings: PE100 catalogue only
    name = re.sub(r"[^\w.-]", "_", p.name)
    csv = Path(tmp) / f"{name}.csv"
    csv.write_text(elevation.profile_csv(prof), encoding="utf-8")
    nu, nd = r.project.nodes[up], r.project.nodes[down]
    meta = {"title": f"{p.name} – PEHD DE {float(p.de_mm.value):g} PN "  # type: ignore[arg-type]
                     f"{float(p.pn_bar.value):g} ({r.project.name})",  # type: ignore[arg-type]
            "plan": r.project.name, "from": nu.name, "to": nd.name,
            "status": "synthétique",
            "flags": [f"profil issu des cotes du modèle M13 ({ch.cfg['notice']})"]}  # fmt: skip
    (Path(tmp) / f"{name}.meta.json").write_text(json.dumps(meta, ensure_ascii=False),
                                                 encoding="utf-8")  # fmt: skip
    Q = abs(design._flow(r.peak, p))
    over = {"DE_mm": float(p.de_mm.value), "PN_bar": float(p.pn_bar.value),  # type: ignore[arg-type]
            "Q_l_s": max(1000.0 * Q, 1e-3),
            "H0_m_ngt": r.peak.nodes[design._end_name(r.project, p, up)].head_m,
            "Hs_m_ngt": r.static.nodes[design._end_name(r.project, p, up)].head_m}  # fmt: skip
    study, steps = run_profile(csv, over, epanet=False)
    return name, make_bundle(name, study, steps, meta, date, ncfg)


def write_profiles(ch: Chain, folder: Path, date: str) -> dict[str, Path]:
    """One M10 profile drawing per pipe (m10_reseau.drawing, `profile_bundle`). The M10 run is for
    the drawing only (its steps are not in the trace: the M13.DESIGN.<pipe>.M10 steps are)."""
    from hydra_etudes.m10_reseau import drawing as m10_drawing

    r = ch.result
    if r is None:
        return {}
    folder.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    ncfg = load_config("network_outputs")
    ncfg = {**ncfg, "notice": ch.cfg["notice"], "notice_en": ch.cfg["notice_en"]}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for pid in sorted(r.project.pipes, key=lambda i: topology.natural_key(
                r.project.pipes[i].name)):  # fmt: skip
            got = profile_bundle(ch, pid, Path(tmp), date, ncfg)
            if got is None:
                continue
            name, b = got
            path = folder / f"{name}.dxf"
            m10_drawing.write_dxf(b, path)
            out[f"profile_{r.project.pipes[pid].name}"] = path
    return out


def _case_json(res: calc.CaseResult) -> dict[str, Any]:
    if not res.valid:  # never written as a result
        return {"valid": False, "invalid_reason": res.invalid_reason,
                "alerts": [a.message for a in res.alerts]}  # fmt: skip
    return res.model_dump(mode="json", exclude={"options"})


def results_json(ch: Chain, files: Mapping[str, Path]) -> dict[str, Any]:
    r = ch.result
    out: dict[str, Any] = {
        "summary": summary(ch), "source": str(ch.source),
        "import_warnings": ch.import_warnings,
        "findings": [f.model_dump(mode="json", exclude={"step"}) for f in ch.findings],
        "files": {k: str(p.relative_to(files["results"].parent)) for k, p in files.items()},
    }  # fmt: skip
    if ch.before is not None:
        out["before"] = {k: _case_json(c) for k, c in ch.before.cases.items()}
    if r is not None:
        out["sections"] = section_changes(ch)
        out["pipes"] = {k: v.model_dump(mode="json") for k, v in r.pipes.items()}
        out["protections"] = [x.model_dump(mode="json") for x in r.protections]
        out["optimisation"] = r.optimisation.model_dump(mode="json") if r.optimisation else None
        out["quantities"] = [q.model_dump(mode="json") for q in r.quantities]
        out["messages"] = r.messages
    if ch.final is not None:
        out["final"] = {k: _case_json(c) for k, c in ch.final.cases.items()}
    return out


def run_outputs(
    path: str | Path,
    out_root: str | Path = DEFAULT_OUT_ROOT,
    *,
    date: str | None = None,
    optimise: bool | None = None,
) -> CarteOutputs:
    """Run the chain and write its files. Raises FileNotFoundError / ValueError (input not
    readable: nothing written) or PermissionError (a file of the folder is open elsewhere)."""
    from hydra_etudes.m13_reseau import report

    t0 = time.perf_counter()
    cfg = load_config("reseau_carte_outputs")
    ch = run_chain(path, optimise=optimise)
    out = Path(out_root) / folder_name(ch.loaded.name, cfg)
    files = {kind: out / name for kind, name in cfg["files"].items()}
    check_writable(files)
    date = date or _dt.date.today().isoformat()
    out.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    if ch.result is not None:
        for kind in ("inp_dynamic", "inp_static"):
            write_inp(ch, "peak" if kind == "inp_dynamic" else "static", files[kind])
        write_kml(ch, files["kml"])
        write_geojson(ch, files["geojson"])
        write_synoptic(ch, files["drawing"])
        written |= {k: files[k] for k in ("inp_dynamic", "inp_static", "kml", "geojson",
                                          "drawing")}  # fmt: skip
        written |= write_profiles(ch, out / cfg["profiles_dir"], date)
    written |= {k: files[k] for k in ("note", "workbook", "results", "trace")}
    report.write_xlsx(ch, files["workbook"], date)
    report.write_docx(ch, files["note"], date, [str(p.relative_to(out)) for p in written.values()])
    notice = f"{cfg['notice']} / {cfg['notice_en']}"

    def dump(kind: str, data: Mapping[str, Any]) -> None:
        text = json.dumps({"notice": notice, **data}, ensure_ascii=False, indent=1,
                          default=lambda x: None if isinstance(x, float) and not math.isfinite(x)
                          else str(x))  # fmt: skip
        files[kind].write_text(text, encoding="utf-8")

    dump("trace", ch.trace.to_dict())
    dump("results", results_json(ch, written))
    return CarteOutputs(chain=ch, folder=out, files=written, runtime_s=time.perf_counter() - t0)
