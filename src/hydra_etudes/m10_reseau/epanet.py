"""EPANET model of one pipe and cross-check of the grade line (spec_M10 §3.9).

One junction per surveyed point (elevation = pipe axis), one pipe per interval, a reservoir at H0,
the flow Q taken at the last point. EPANET itself uses Swamee-Jain (D-W) or Hazen-Williams (H-W).
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import wntr
from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m1b_epanet import _run_epanet
from hydra_etudes.m10_reseau.hydraulics import HydraulicsResult
from hydra_etudes.m10_reseau.pipes import Pipe
from hydra_etudes.trace import CalcStep, Recorder

SECTION = "M10 §3"
REF = "EPANET 2.2 (WNTR) ; spec_M10 §3.9"
SOURCE = "AMONT"


class CrossCheck(BaseModel):
    head_diff_max_m: float
    head_diff_pct: float  # of the total head loss
    worst_point: int
    ok: bool
    heads_m: dict[int, float]  # EPANET head per point number


def build(
    res: HydraulicsResult,
    pipe: Pipe,
    cfg: Mapping[str, Any] | None = None,
    hcfg: Mapping[str, Any] | None = None,
) -> Any:
    """WNTR model of the pipe, with the inputs of the calculation `res`."""
    cfg = cfg or load_config("network_criteria")["hydraulics"]
    hcfg = hcfg or load_config("hydraulics")
    ecfg = cfg["epanet"]
    hazen = res.method == "hazen_williams"
    wn = wntr.network.WaterNetworkModel()
    wn.name = "PROTOTYPE - NOT FOR CONSTRUCTION"
    opt = wn.options
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # "units of the roughness": no pipe exists yet
        opt.hydraulic.headloss = "H-W" if hazen else "D-W"
    opt.hydraulic.inpfile_units = ecfg["inp_units"]
    opt.hydraulic.viscosity = hcfg["kinematic_viscosity_m2_s"] / ecfg["viscosity_unit_m2_s"]
    opt.hydraulic.accuracy = ecfg["accuracy"]
    opt.time.duration = 0
    roughness = pipe.hazen_williams_c if hazen else pipe.roughness_m

    pts = res.points
    wn.add_reservoir(SOURCE, base_head=res.scenario.H0_m, coordinates=(pts[0].pk_m, pts[0].H_m))
    for p in pts:
        wn.add_junction(
            f"P{p.point}",
            base_demand=res.scenario.Q_m3_s if p is pts[-1] else 0.0,
            elevation=p.z_pipe_m,
            coordinates=(p.pk_m, p.z_pipe_m),
        )
    wn.add_pipe(
        "C0", SOURCE, f"P{pts[0].point}", length=ecfg["connection_length_m"],
        diameter=pipe.Di_m, roughness=roughness,
    )  # fmt: skip
    kinetic = res.V_m_s**2 / (2.0 * hcfg["g_m_s2"])
    for a, b in zip(pts, pts[1:], strict=False):
        length = b.pk_m - a.pk_m
        wn.add_pipe(
            f"C{b.point}", f"P{a.point}", f"P{b.point}", length=length, diameter=pipe.Di_m,
            roughness=roughness,
            minor_loss=res.singular_ratio * res.J * length / kinetic,  # K V²/2g = s J L
        )  # fmt: skip
    return wn


def write_inp(wn: Any, path: str | Path) -> Path:
    """Write the .inp file (opens in the EPANET program)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wntr.network.write_inpfile(wn, str(path), units=wn.options.hydraulic.inpfile_units)
    return path


def cross_check(
    wn: Any, res: HydraulicsResult, cfg: Mapping[str, Any] | None = None
) -> tuple[CrossCheck, list[CalcStep]]:
    """Run EPANET and compare the head at every profile point with the calculation."""
    cfg = cfg or load_config("network_criteria")["hydraulics"]
    heads = _run_epanet(wn).node["head"].iloc[0]
    epa = {p.point: float(heads[f"P{p.point}"]) for p in res.points}
    worst = max(res.points, key=lambda p: abs(epa[p.point] - p.H_m))
    rec = Recorder(f"M10.EPA.{res.scenario.id}", REF)
    diff = rec(
        "ecart", SECTION, "Écart maximal de cote piézométrique avec EPANET",
        "ecart = max |H_EPANET - H|", {"H_EPANET": epa[worst.point], "H": worst.H_m},
        lambda H_EPANET, H: abs(H_EPANET - H), "m",
        note=f"Point {worst.point} (PK {worst.pk_m:.2f} m)",
    )  # fmt: skip
    pct = rec(
        "ecart_pct", SECTION, "Écart rapporté à la perte de charge totale",
        "ecart_pct = 100 * ecart / dH", {"ecart": diff, "dH": res.dH_total_m},
        lambda ecart, dH: 100.0 * ecart / dH, "%",
    )  # fmt: skip
    law = "Hazen-Williams" if res.method == "hazen_williams" else "Swamee-Jain"
    ok = rec.check(
        "check_ecart", SECTION, "Contrôle du calcul par EPANET", "ecart_pct <= ecart_max", pct,
        cfg["epanet"]["max_diff_pct"], "%", "ecart_pct", "ecart_max",
        note=f"{len(epa)} points comparés. EPANET utilise {law}, le calcul : {res.method}",
    )  # fmt: skip
    result = CrossCheck(
        head_diff_max_m=diff, head_diff_pct=pct, worst_point=worst.point, ok=ok, heads_m=epa
    )
    return result, rec.steps
