"""Studio JSON of an AEP project network (spec_M11 §4): GET /api/etude/<name>/network.

No engineering here: values come from project.run_network (calculated on each request, about
200 steps) and are only converted for display (m3/s -> L/s, m/m -> m/km).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hydra_etudes.config import load_config
from hydra_etudes.m10_reseau.studio import NetworkError
from hydra_etudes.m11_etude_aep.project import COORD_FILE, ProjectNetwork, run_network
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
    return build(net, steps, cfg["projects"][name]["source"])


def _cases(net: ProjectNetwork, get: Any) -> Json:
    return {case: get(res) for case, res in net.cases.items()}


def build(net: ProjectNetwork, steps: list[CalcStep], source: str) -> Json:
    data = net.input
    links = input_links(steps, {}, [])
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
        },
        "nodes": nodes,
        "pipes": pipes,
        "steps": {s.id: step_contract(s, links[s.id], s.title) for s in steps},
    }
