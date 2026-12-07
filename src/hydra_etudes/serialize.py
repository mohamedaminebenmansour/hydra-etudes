"""StudyResult -> JSON contract of Hydra Studio (spec_studio §2).

No engineering calculation: values are copied from the StudyResult and only regrouped.
A module without data gets the status "not_implemented" and its section is None.
Units are those of the engine (see UNITS); the Studio converts for display.
Combination keys are "<combination>_<EMPTY|FULL>", e.g. "ELU2_FULL".
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, get_args
from urllib.parse import quote

from hydra_etudes import __version__
from hydra_etudes.config import CONFIG_NAMES, demo_values, load_config
from hydra_etudes.m9_report import check_text, group_steps, step_lines
from hydra_etudes.models import SoilClass, StudyResult
from hydra_etudes.previews import PREVIEWS
from hydra_etudes.trace import CalcStep
from hydra_etudes.trace_links import input_links
from hydra_etudes.ui_data import translate

Json = dict[str, Any]

UNITS = {
    "length": "m",
    "force": "kN",
    "moment": "kNm",
    "pressure": "kPa",
    "mass": "t",
    "time": "s",
    "steel_area": "m2 (or m2/m)",
    "steel_mass": "kg",
    "epanet_pressure": "m of water",
    "epanet_flow": "L/s",
    "epanet_velocity": "m/s",
    "epanet_time": "h",
}

# modules whose data is an output file, not a result: module -> file kind
FILE_MODULES = {"M7": "drawing", "M9": "note"}
# config fallbacks never used in a study: ProjectInput always gives these values
REPLACED_BY_INPUT = {
    "geometry.default_tower_height_m",
    "hydraulics.dotation_l_per_day",
    "foundation.default_q_adm_kpa",
    "seismic.default_soil_class",
    "wind.q10_normal_kpa",
}
# config blocks read only by the M12 workflow (new reservoir), not by the demo tank study
NOT_IN_TANK_STUDY = ("costs.reservoir",)


def to_contract(study: StudyResult, validation: Mapping[str, Any] | None = None) -> Json:
    """Full study as JSON-ready data. `validation` = content of validation.json, if any."""
    r = study.results

    def section(module: str, build: Callable[[Json], Json]) -> Json | None:
        return build(r[module]) if r.get(module) else None

    return {
        "meta": _meta(study),
        "modules": _modules(study),
        "trace": _trace(study),
        "hydraulics": section("M1", dict),
        "epanet": section("M1b", _epanet),
        "geometry": section("M2", _geometry),
        "loads": section("M3", lambda m: _loads(m, study)),
        "structure": section("M4", _structure),
        "rc": section("M5", lambda m: _rc(m, r["M3"]["hoop"]["bands"])),
        "foundation": section("M6", _foundation),
        "design_loop": section("LOOP", dict),
        "cost": section("M8", dict),
        "files": _files(study),
        "note": _note(study),
        "validation": validation_contract(validation),
    }


def validation_contract(report: Mapping[str, Any] | None) -> Json | None:
    """{ok, summary, items} from validation.json; None when it was never generated."""
    if report is None:
        return None
    return {"ok": report["ok"], "summary": report["summaries"], "items": report["items"]}


def form_contract() -> Json:
    """Labels, choices and demo values of the input form (config/ui_fr.yaml)."""
    ui = load_config("ui_fr")
    return {
        "project": ui["demo_project"],
        "fields": ui["fields"],
        "support_types": ui["support_types"],
        "soil_classes": list(get_args(SoilClass)),
        "modules": ui["modules"],
        "pipe_roles": ui["pipe_roles"],
    }


def _trace(study: StudyResult) -> list[Json]:
    """CalcSteps + `links` (origin of each input) + `title_fr` (checks only, else None)."""
    links = input_links(
        study.trace.steps,
        study.inputs.model_dump(),
        load_config("ui_fr")["project_symbols"],
    )
    out = []
    for s in study.trace.steps:
        title = translate(s.title, "check_titles") if s.check else s.title
        out.append(step_contract(s, links[s.id], title if title != s.title else None))
    return out


def step_contract(
    s: CalcStep, links: Mapping[str, str] | None = None, title_fr: str | None = None
) -> Json:
    """One CalcStep as JSON: its fields + `title_fr` + `links` {symbol: source step id}."""
    return {**s.model_dump(mode="json"), "title_fr": title_fr, "links": dict(links or {})}


def _meta(study: StudyResult) -> Json:
    meta = study.results.get("meta", {})
    hypotheses = study.results.get("hypotheses", {})
    checks = study.checks
    return {
        "project": study.inputs.model_dump(mode="json"),
        "slug": meta.get("slug"),
        "date": meta.get("date"),
        "run_time_s": meta.get("runtime_s"),
        "engine_version": __version__,
        "code_system": hypotheses.get("code_system"),
        "hypotheses": hypotheses,
        "demo_assumptions": demo_assumptions(study),
        "watermark": load_config("ui_fr")["watermark"],
        "checks_ok": checks.passed,
        "checks_ko": checks.failed,
        "units": UNITS,
    }


def demo_assumptions(study: StudyResult) -> list[Json]:
    """Config values marked DEMO, and the project inputs left at a DEMO default."""
    out = [
        d
        for name in CONFIG_NAMES
        if name != "ui_fr"
        for d in demo_values(name)
        if d["key"] not in REPLACED_BY_INPUT and not d["key"].startswith(NOT_IN_TANK_STUDY)
    ]
    inputs = study.inputs.model_dump(mode="json")
    for d in demo_values("ui_fr"):
        field = d["key"].rpartition(".")[2]
        if field in inputs and inputs[field] == d["value"]:
            out.append({**d, "key": f"project.{field}"})
    return out


def _modules(study: StudyResult) -> list[Json]:
    r = study.results
    times = r.get("meta", {}).get("module_runtime_s", {})
    loop_failed = not r.get("LOOP", {}).get("converged", True)
    all_checks = study.trace.checks()
    out = []
    for mid, name in load_config("ui_fr")["modules"].items():
        checks = [s for s in all_checks if s.module == mid]
        ko = sum(not s.ok for s in checks)
        kind = FILE_MODULES.get(mid)
        has_data = kind in r.get("files", {}) if kind else bool(r.get(mid))
        if not has_data:
            status = "not_implemented"
        elif ko:
            status = "error"
        elif loop_failed and mid in ("M2", "M3", "M4", "M5", "M6"):
            status = "warning"  # its checks pass, but the dimensions are not final
        else:
            status = "ok"
        out.append(
            {
                "id": mid,
                "name": name,
                "status": status,
                "run_time_ms": times[mid] * 1e3 if mid in times else None,
                "checks_ok": len(checks) - ko,
                "checks_ko": ko,
            }
        )
    return out


def _pick(row: Mapping[str, Any], names: Mapping[str, str]) -> Json:
    """{contract name: row[engine name]}."""
    return {new: row[old] for new, old in names.items()}


def _without(row: Mapping[str, Any], *keys: str) -> Json:
    return {k: v for k, v in row.items() if k not in keys}


def _combo(row: Mapping[str, Any], name: str = "combination") -> str:
    return f"{row[name]}_{row['case']}"


def _epanet(m: Json) -> Json:
    net = m["network"]
    # hourly values: the final instant (24 h) closes the last hour and is not a 25th hour
    n = len(net["times_h"]) - 1
    node = {"id": "id", "type": "type", "village": "village", "x": "x_m", "y": "y_m",
            "elev": "elevation_m"}  # fmt: skip
    link = {"id": "id", "type": "type", "from": "from_node", "to": "to_node", "dn": "DN_mm",
            "length": "length_m"}  # fmt: skip
    return {
        "nodes": [_pick(x, node) for x in net["nodes"]],
        "links": [_pick(x, link) for x in net["links"]],
        "times": net["times_h"][:n],
        "pressure": {k: v[:n] for k, v in net["pressure_m"].items()},
        "velocity": {k: v[:n] for k, v in net["velocity_m_s"].items()},
        "flow": {k: v[:n] for k, v in net["flow_l_s"].items()},
        "tank_level": net["tank_level_m"][:n],
        "summary": _without(m, "network", "files"),
    }


def _geometry(m: Json) -> Json:
    names = {"name": "name", "type": "group", "dims": "dims", "volume": "volume_m3",
             "z0": "z_bottom_m", "z1": "z_top_m"}  # fmt: skip
    labels = load_config("ui_fr")["tower_elements"]
    return {
        "elements": [{**_pick(e, names), "label": labels[e["name"]]} for e in m["elements"]],
        "dimensions": _without(m, "elements"),
    }


def _governing(study: StudyResult) -> list[Json]:
    """Combination that governs each design check, as named by the engine (M5, M6)."""
    out = []
    for step, label in load_config("ui_fr")["governing_steps"].items():
        if step not in study.trace:
            continue
        found = re.search(r"\((\w+) (EMPTY|FULL)\b", study.trace.get(step).title)
        if found:
            out.append({"combo": "_".join(found.groups()), "step": step, "label": label})
    return out


def _loads(m: Json, study: StudyResult) -> Json:
    labels = load_config("ui_fr")["tower_elements"]
    s = m["seismic"]
    housner = {"mi": "mi_t", "mc": "mc_t", "hi": "hi_m", "hc": "hc_m", "Ti": "Ti_s", "Tc": "Tc_s",
               "Vi": "Vi_kn", "Vc": "Vc_kn"}  # fmt: skip
    wind = {"z": "z_m", "q": "q_kpa", "t": "t_kn_m"}
    return {
        "table": [{**row, "label": labels[row["name"]]} for row in m["takedown"]["rows"]],
        "takedown": _without(m["takedown"], "rows"),
        "hoop": m["hoop"],
        "wind_profile": [_pick(w, wind) for w in m["wind"]["profile"]],
        "wind": _without(m["wind"], "profile"),
        "periods": m["periods"],
        # None when the project has no seismic action (ag = 0)
        "housner": None if s is None else _pick(s, housner),
        "seismic": s,
        "combinations": [{"combo": _combo(c, "name"), **c} for c in m["combinations"]],
        "governing": _governing(study),
    }


def _structure(m: Json) -> Json:
    sections: dict[float, Json] = {
        z: {"z": z, "N": {}, "V": {}, "M": {}} for z in m["sections_z_m"]
    }
    for row in m["table"]:
        for key, field in (("N", "N_kn"), ("V", "V_kn"), ("M", "M_knm")):
            sections[row["z_m"]][key][_combo(row)] = row[field]
    deformed: dict[str, list[Json]] = {}
    for row in m["deformed"]:
        point = _pick(row, {"z": "z_m", "u": "u_m", "slope": "slope_rad"})
        deformed.setdefault(_combo(row), []).append(point)
    return {
        "sections": list(sections.values()),
        "deformed": deformed,  # PyNite, per combination, from the base to the shaft top
        "top_displacement": m["top_displacement_m"],
        "top_displacement_fe": m["top_displacement_fe_m"],
        "top_displacement_limit": m["displacement_limit_m"],
        "periods": {
            case: {
                "analytic": m[f"T_analytic_{case}_s"],
                "fe": m[f"T_fe_{case}_s"],
                "fe_distributed_mass": m[f"T_fe_dist_{case}_s"],
                "diff_pct": m[f"period_diff_{case}_pct"],
            }
            for case in ("empty", "full")
        },
        "fe_check": m["fe_check"],
        "fe_max_diff_pct": m["fe_max_diff_pct"],
        "pdelta_amplification": m["pdelta_amplification"],
    }


def _steel(e: Json) -> Json:
    return {
        "name": translate(e["element"], "elements"),
        "element": e["element"],
        "force": e["force"],
        "As_req": e["As_req_m2"],
        "As_min": e["As_min_m2"],
        "bars": e["bars"],
        "As_prov": e["bars"]["As_prov_m2"],
        "checks": e["checks_ok"],
        "steel_kg": e["steel_kg"],
        "part": e["part"],
        "step": e["step"],
    }


def _rc(m: Json, hoop_bands: list[Json]) -> Json:
    # water depth and heights above the tank floor of each band (M3)
    place = {"h": "h_m", "z0": "z_bottom_m", "z1": "z_top_m"}
    bands = {b["band"]: _pick(b, place) for b in hoop_bands}
    band = {"band": "band", "T": "T_kn_per_m", "As_req": "As_req_m2", "bars": "bars",
            "As_prov": "As_prov_m2", "sigma_b": "sigma_b_kpa", "ok": "ok"}  # fmt: skip
    return {
        "elements": [_steel(e) for e in m["elements"]],
        "wall_bands": [{**_pick(b, band), **bands[b["band"]]} for b in m["wall_bands"]],
        "shaft_As_total": m["shaft_As_total_m2"],
        "steel_total_kg": m["steel_total_kg"],
        "materials": m["materials"],
    }


def _foundation(m: Json) -> Json:
    case = {"type": "type", "N": "N_kn", "V": "V_kn", "M": "M_knm", "e": "e_m",
            "smax": "sigma_max_kpa", "smin": "sigma_min_kpa", "s34": "sigma_34_kpa",
            "sref": "sigma_ref_kpa", "q_allowed": "q_allowed_kpa",
            "M_stab": "m_stab_knm", "FS_overturning": "fs_overturning",
            "FS_sliding": "fs_sliding"}  # fmt: skip
    checks = ("ok_pressure", "ok_eccentricity", "ok_overturning", "ok_sliding")
    raft = {"d": "raft_d_m", "thickness": "raft_thickness_m", "W_raft": "W_raft_kn",
            "W_soil": "W_soil_kn", "punching_ok": "punching_ok", "steel_kg": "steel_kg",
            }  # fmt: skip
    return {
        "cases": [
            {"combo": _combo(c), **_pick(c, case), "ok": all(c[k] for k in checks)}
            for c in m["rows"]
        ],
        "raft": {**_pick(m, raft), "steel": [_steel(e) for e in m["steel"]]},
        # sizing inside the last M6 run; the whole design story is in `design_loop`
        "iterations": m["iterations"],
    }


def _files(study: StudyResult) -> list[Json]:
    files, meta = study.results.get("files", {}), study.results.get("meta", {})
    out = []
    for kind, (label, mime) in load_config("ui_fr")["downloads"].items():
        if kind in files:
            path = Path(files[kind])
            url = f"{quote(path.name)}?slug={quote(meta['slug'])}"
            out.append(
                {
                    "kind": kind,
                    "name": path.name,
                    "label": label,
                    "mime": mime,
                    "url": f"/api/files/{url}",
                    "preview": f"/api/preview/{url}" if path.suffix in PREVIEWS else None,
                    "size": path.stat().st_size,
                }
            )
    return out


def _note(study: StudyResult) -> Json | None:
    """Chapters of the Word note with their steps, grouped and written by m9_report."""
    if "note" not in study.results.get("files", {}):
        return None
    cfg = load_config("outputs")
    grouped = group_steps(study.trace.steps)
    return {
        **{k: cfg["cover"][k] for k in ("title", "subtitle", "revision")},
        "disclaimer": cfg["disclaimer"],
        "chapters": [
            {
                "number": number,
                "title": title,
                "sections": [
                    {
                        "number": section,
                        "title": cfg["sections"].get(section, ""),
                        "steps": [
                            {"id": s.id, "result": step_lines(s)["result"], "check": check_text(s)}
                            for s in steps
                        ],
                    }
                    for section, steps in grouped.get(number, {}).items()
                ],
            }
            for number, title in cfg["chapters"].items()
        ],
    }
