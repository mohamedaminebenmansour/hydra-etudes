"""M1b — EPANET simulation with WNTR (spec_M1b).

Part A  `validate_network("Net1")`: runs the real EPANET engine and the WNTR
        solver on an example network and compares tank levels and junction
        pressures (reference ref_04).
Part B  `run_demo(inp, res)`: builds a demo village network from the M1 results
        (source + inlet, elevated tank, looped grid), simulates 24 h (or 72 h),
        returns node/link tables at peak and minimum hour, the tank level series,
        CalcSteps (section 3.9) and, if `out_dir` is given, writes the .inp file and
        3 PNG charts.

WNTR facts checked on the installed version (1.5.0): results are SI (m, m3/s);
link `headloss` is a gradient (m/m); EpanetSimulator writes .inp/.rpt/.bin at its
file prefix (we run it in a temporary folder); a new model writes .inp files in
GPM unless `inpfile_units` / `units` is set (we use LPS). Tank elevation = Cr (M1);
tank diameter D and max level Hw = M2 geometry (spec_M1b Part B).
"""

from __future__ import annotations

import math
import os
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import wntr
from pydantic import BaseModel, ConfigDict
from wntr.network import LinkStatus
from wntr.network.controls import Control, ControlAction, ValueCondition

from hydra_etudes.config import load_config
from hydra_etudes.m1_hydraulics import HydraulicsInput, HydraulicsResult, select_dn
from hydra_etudes.m1_hydraulics import run as run_m1
from hydra_etudes.m2_geometry import Geometry, GeometryInput
from hydra_etudes.m2_geometry import run as run_m2
from hydra_etudes.trace import CalcStep, check, step

SECTION = "3.9"
REF = "spec_M1b"

# --------------------------------------------------------------------------- #
# Part A: validation
# --------------------------------------------------------------------------- #


class NetworkValidation(BaseModel):
    model: str
    duration_h: float
    simulation_runs: bool
    tank_level_max_abs_diff_m: float
    junction_pressure_max_abs_diff_m: float
    runtime_s: float
    error: str = ""


def _set_times(wn: Any, duration_h: float, hydraulic_timestep_s: int) -> None:
    wn.options.time.duration = int(duration_h * 3600)
    wn.options.time.hydraulic_timestep = int(hydraulic_timestep_s)
    wn.options.time.report_timestep = int(hydraulic_timestep_s)


class EpanetError(RuntimeError):
    """EPANET refused or could not solve the network (`report` = text of EPANET's .rpt file)."""

    def __init__(self, message: str, report: str = "") -> None:
        super().__init__(message)
        self.report = report


def _read_report(path: str) -> str:
    try:
        with open(path, encoding="latin-1") as f:
            return f.read()
    except OSError:
        return ""


def run_epanet_report(wn: Any) -> tuple[Any, str]:
    """EPANET run (WNTR EpanetSimulator) -> (results, text of the EPANET report .rpt)."""
    # after an error EPANET keeps its report open: Windows cannot delete the folder, and that
    # second error would hide the first one
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        prefix = os.path.join(d, "sim")
        try:
            results = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=prefix)
        except Exception as exc:
            raise EpanetError(f"{type(exc).__name__}: {exc}",
                              _read_report(prefix + ".rpt")) from exc  # fmt: skip
        return results, _read_report(prefix + ".rpt")


def _run_epanet(wn: Any) -> Any:
    return run_epanet_report(wn)[0]


def validate_network(
    model: str = "Net1", duration_h: float = 24, hydraulic_timestep_s: int = 3600
) -> NetworkValidation:
    """EpanetSimulator vs WNTRSimulator on a WNTR library network (spec_M1b Part A)."""
    t0 = time.perf_counter()
    try:
        wn_e = wntr.network.WaterNetworkModel(model)
        wn_w = wntr.network.WaterNetworkModel(model)
        for wn in (wn_e, wn_w):
            _set_times(wn, duration_h, hydraulic_timestep_s)
        r_e = _run_epanet(wn_e)
        r_w = wntr.sim.WNTRSimulator(wn_w).run_sim()
        n_expected = int(duration_h * 3600 // hydraulic_timestep_s) + 1
        times = r_e.node["head"].index.intersection(r_w.node["head"].index)
        runs = len(times) == n_expected
        tanks, juncs = wn_e.tank_name_list, wn_e.junction_name_list
        # tank level = head - elevation: same elevation in both models -> compare heads
        d_tank = (r_e.node["head"].loc[times, tanks] - r_w.node["head"].loc[times, tanks]).abs()
        d_p = (
            r_e.node["pressure"].loc[times, juncs] - r_w.node["pressure"].loc[times, juncs]
        ).abs()
        return NetworkValidation(
            model=model,
            duration_h=duration_h,
            simulation_runs=runs,
            tank_level_max_abs_diff_m=float(d_tank.max().max()) if tanks else 0.0,
            junction_pressure_max_abs_diff_m=float(d_p.max().max()),
            runtime_s=time.perf_counter() - t0,
        )
    except Exception as exc:  # reported, not hidden
        return NetworkValidation(
            model=model,
            duration_h=duration_h,
            simulation_runs=False,
            tank_level_max_abs_diff_m=math.inf,
            junction_pressure_max_abs_diff_m=math.inf,
            runtime_s=time.perf_counter() - t0,
            error=repr(exc),
        )


# --------------------------------------------------------------------------- #
# Part B: demo village
# --------------------------------------------------------------------------- #


class NodeRow(BaseModel):
    id: str
    elevation_m: float
    demand_l_s: float
    head_m: float
    pressure_m: float
    p_min_ok: bool
    p_max_ok: bool


class LinkRow(BaseModel):
    id: str
    material: str
    length_m: float
    DN_mm: int
    flow_l_s: float
    velocity_m_s: float
    headloss_m_per_km: float
    velocity_ok: bool | None  # None = idle link (no flow)


class NetworkNode(BaseModel):
    id: str
    type: Literal["junction", "tank", "reservoir"]
    village: bool  # grid junction with demand, the pressure limits apply
    x_m: float  # schematic plot coordinates
    y_m: float
    elevation_m: float  # reservoir: water level


class NetworkLink(BaseModel):
    id: str
    type: Literal["pipe", "pump"]
    from_node: str
    to_node: str
    DN_mm: int | None  # None = pump
    length_m: float | None


class NetworkSeries(BaseModel):
    """Plot topology and EPANET results of every node and link at each report time."""

    nodes: list[NetworkNode]
    links: list[NetworkLink]
    times_h: list[float]  # 0 ... duration, both ends included
    pressure_m: dict[str, list[float]]
    velocity_m_s: dict[str, list[float]]
    flow_l_s: dict[str, list[float]]  # > 0 from from_node to to_node
    tank_level_m: list[float]


class EpanetResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    duration_h: float
    source_type: Literal["pump", "gravity"]
    n_junctions: int
    tank_elevation_m: float
    tank_diameter_m: float
    Hw_m: float
    pump_head_m: float | None
    village_demand_m3_s: float
    peak_hour: float
    min_hour: float
    nodes_peak: list[NodeRow]
    nodes_min: list[NodeRow]
    links_peak: list[LinkRow]
    tank_level_series: list[tuple[float, float]]  # (hour, level m)
    tank_level_min_m: float
    tank_level_max_m: float
    worst_pressure_node: str
    worst_pressure_m: float
    max_pressure_node: str
    max_pressure_m: float
    worst_velocity_link: str
    worst_velocity_m_s: float
    p_min_m: float
    p_max_m: float
    network: NetworkSeries
    files: dict[str, str]
    runtime_s: float


def hourly_multipliers(hcfg: Mapping[str, Any], cls: str) -> list[float]:
    """Demand multiplier of each hour = pct x 24 / 100 (hydraulics.yaml hourly_distribution_pct,
    the daily pattern of M1: mean 1 over the day)."""
    return [p * 24 / 100 for p in hcfg["hourly_distribution_pct"][cls]]


def _node(r: int, c: int) -> str:
    return f"N{r + 1}{c + 1}"


def _hw_head_loss(hcfg: Mapping[str, Any], length: float, q: float, c: float, d: float) -> float:
    hw = hcfg["hazen_williams"]
    return hw["k"] * length * q ** hw["n_q"] / (c ** hw["n_q"] * d ** hw["n_d"])


def _min_dn_row(dn_list: list[Mapping[str, Any]], min_dn: int) -> Mapping[str, Any]:
    return min((r for r in dn_list if r["dn_mm"] >= min_dn), key=lambda r: r["d_int_m"])


class _Plan(BaseModel):
    """Everything needed to build the network (computed once)."""

    source_type: Literal["pump", "gravity"]
    source_head_m: float
    tank_elevation_m: float
    Hw_m: float
    tank_diameter_m: float
    q_village_m3_s: float
    q_inlet_m3_s: float
    pump_head_m: float | None
    pattern: list[float]
    pump_pattern: list[float] | None
    inlet: tuple[str, float, float, int]  # material, d_int, C, DN
    main: tuple[str, float, float, int]
    crit_level_m: float
    ground_tank_m: float


def _build(
    plan: _Plan, grid_dn: dict[str, Mapping[str, Any]], ecfg: Mapping[str, Any],
    hcfg: Mapping[str, Any],
) -> tuple[Any, dict[str, tuple[str, float, int]]]:  # fmt: skip
    """Build the WNTR model. Returns (wn, {pipe id: (material, length, DN)})."""
    g = ecfg["grid"]
    nx, ny, sp = int(g["nx"]), int(g["ny"]), float(g["spacing_m"])
    net_mat = ecfg["network_material"]
    c_net = hcfg["materials"][net_mat]["hazen_williams_c"]
    wn = wntr.network.WaterNetworkModel()
    wn.options.hydraulic.headloss = ecfg["headloss"]
    wn.options.hydraulic.inpfile_units = ecfg["inp_units"]
    _set_times(wn, ecfg["duration_h"], ecfg["hydraulic_timestep_s"])
    wn.options.time.report_timestep = int(ecfg["report_timestep_s"])
    wn.options.time.pattern_timestep = int(ecfg["pattern_timestep_s"])
    wn.add_pattern("DEMAND", plan.pattern)
    pipes: dict[str, tuple[str, float, int]] = {}

    # Source, inlet, tank
    main_len = float(g["main_length_m"])
    xy = {k: (float(v[0]) * main_len, float(v[1]) * main_len)
          for k, v in ecfg["layout_xy_per_main_length"].items()}  # fmt: skip
    wn.add_reservoir("SRC", base_head=plan.source_head_m, coordinates=xy["SRC"])
    wn.add_tank(
        "TANK",
        elevation=plan.tank_elevation_m,
        init_level=ecfg["tank_init_level_ratio"] * plan.Hw_m,
        min_level=0.0,
        max_level=plan.Hw_m,
        diameter=plan.tank_diameter_m,
        coordinates=xy["TANK"],
    )
    in_mat, in_d, in_c, in_dn = plan.inlet
    l_in = float(ecfg["source"]["inlet_length_m"])
    if plan.source_type == "pump":
        wn.add_junction("PS", elevation=plan.source_head_m, coordinates=xy["PS"])
        wn.add_curve("PUMP_CURVE", "HEAD", [(plan.q_inlet_m3_s, plan.pump_head_m)])
        if plan.pump_pattern is not None:
            wn.add_pattern("PUMPING", plan.pump_pattern)
        wn.add_pump(
            "PUMP", "SRC", "PS", "HEAD", "PUMP_CURVE",
            pattern="PUMPING" if plan.pump_pattern is not None else None,
        )  # fmt: skip
        wn.add_pipe("INLET", "PS", "TANK", length=l_in, diameter=in_d, roughness=in_c)
        inlet_link = "PUMP"
    else:
        wn.add_pipe("INLET", "SRC", "TANK", length=l_in, diameter=in_d, roughness=in_c)
        inlet_link = "INLET"
    pipes["INLET"] = (in_mat, l_in, in_dn)

    # Level switches on the inlet
    tc = ecfg["tank_control"]
    tank, link = wn.get_node("TANK"), wn.get_link(inlet_link)
    stop = ValueCondition(tank, "level", ">=", tc["stop_level_ratio"] * plan.Hw_m)
    start = ValueCondition(tank, "level", "<=", tc["start_level_ratio"] * plan.Hw_m)
    wn.add_control("TANK_STOP", Control(stop, ControlAction(link, "status", LinkStatus.Closed)))
    wn.add_control("TANK_START", Control(start, ControlAction(link, "status", LinkStatus.Open)))

    # Village grid: far corner = critical user (highest), dropping towards the tank
    n_total = nx * ny
    weights = ecfg["junction_weights"]
    w = [1.0] * n_total if weights == "uniform" else [float(x) for x in weights]
    if len(w) != n_total:
        raise ValueError(f"junction_weights needs {n_total} values")
    vf = [float(x) for x in g["variation_factors"]]
    if len(vf) != n_total:
        raise ValueError(f"grid.variation_factors needs {n_total} values")
    span = (nx - 1) + (ny - 1)
    for r in range(ny):
        for c in range(nx):
            frac = (r + c) / span if span else 1.0
            far = r == ny - 1 and c == nx - 1
            var = 0.0 if far else g["variation_m"] * vf[r * nx + c]
            elev = min(plan.crit_level_m - g["drop_to_tank_m"] * (1 - frac) + var,
                       plan.crit_level_m)  # fmt: skip
            wn.add_junction(
                _node(r, c),
                base_demand=plan.q_village_m3_s * w[r * nx + c] / sum(w),
                demand_pattern="DEMAND",
                elevation=elev,
                coordinates=(c * sp, r * sp),
            )
    m_mat, m_d, m_c, m_dn = plan.main
    wn.add_pipe("MAIN", "TANK", _node(0, 0), length=main_len, diameter=m_d, roughness=m_c)
    pipes["MAIN"] = (m_mat, main_len, m_dn)
    for r in range(ny):
        for c in range(nx):
            for pid, (r2, c2) in (
                (f"H{r + 1}{c + 1}", (r, c + 1)),
                (f"V{r + 1}{c + 1}", (r + 1, c)),
            ):
                if r2 < ny and c2 < nx:
                    row = grid_dn[pid]
                    wn.add_pipe(pid, _node(r, c), _node(r2, c2), length=sp,
                                diameter=row["d_int_m"], roughness=c_net)  # fmt: skip
                    pipes[pid] = (net_mat, sp, int(row["dn_mm"]))
    return wn, pipes


def _grid_pipe_ids(nx: int, ny: int) -> list[str]:
    ids = []
    for r in range(ny):
        for c in range(nx):
            if c + 1 < nx:
                ids.append(f"H{r + 1}{c + 1}")
            if r + 1 < ny:
                ids.append(f"V{r + 1}{c + 1}")
    return ids


def run_demo(
    inp: HydraulicsInput,
    res: HydraulicsResult | None = None,
    geo: Geometry | None = None,
    *,
    out_dir: Path | None = None,
    ecfg: Mapping[str, Any] | None = None,
    hcfg: Mapping[str, Any] | None = None,
    gcfg: Mapping[str, Any] | None = None,
) -> tuple[EpanetResult, list[CalcStep]]:
    """Demo village network from M1 results and M2 geometry (spec_M1b Part B).

    `geo` = M2 geometry; when None, M2 is run on the M1 tank volume (given volume,
    else V_total) and the M1 tower height.
    """
    t0 = time.perf_counter()
    ecfg = load_config("epanet") if ecfg is None else ecfg
    hcfg = load_config("hydraulics") if hcfg is None else hcfg
    if res is None:
        res, _ = run_m1(inp, cfg=hcfg)
    if res.levels is None or inp.ground_level_tank_m is None:
        raise ValueError(
            "M1b needs M1 levels: give ground_level_tank_m and critical_ground_level_m"
        )
    lv = res.levels
    steps: list[CalcStep] = []

    def st(id_: str, title: str, formula: str, vars_: dict[str, Any], func: Any, unit: str,
           note: str = "") -> Any:  # fmt: skip
        s = step("M1b.EPA." + id_, title, formula, vars_, func, unit, REF, section=SECTION,
                 note=note)  # fmt: skip
        steps.append(s)
        return s.value

    if geo is None:
        geo_in: dict[str, Any] = {"V_m3": inp.tank_volume_m3 or res.V_total_m3}
        if inp.tower_height_m is not None:
            geo_in["tower_height_m"] = inp.tower_height_m
        geo, _ = run_m2(GeometryInput(**geo_in), cfg=gcfg)
    d_tank = st("D_tank", "Tank diameter for the model (M2)", "D = D_M2", {"D_M2": geo.D_m},
                lambda D_M2: D_M2, "m", note="internal diameter of M2 geometry")  # fmt: skip
    hw_ = st("Hw_tank", "Tank max level for the model (M2)", "Hw = Hw_M2", {"Hw_M2": geo.Hw_m},
             lambda Hw_M2: Hw_M2, "m", note="min level 0; init = ratio * Hw")  # fmt: skip
    basis = ecfg["demand_basis"]
    q_village = st("Q_village", f"Village base demand ({basis})", "Q = Q_day / 86400",
                   {"Q_day": float(getattr(res, basis))}, lambda Q_day: Q_day / 86400, "m3/s",
                   note="split between junctions by weights; daily pattern of M1")  # fmt: skip

    pipes_m1 = {p.role: p for p in res.pipes}
    inlet_p, main_p = pipes_m1["inlet"], pipes_m1["outlet"]
    c_of = {m: hcfg["materials"][m]["hazen_williams_c"] for m in hcfg["materials"]}
    src = ecfg["source"]
    source_type = src["type"]
    pump_head = None
    if source_type == "pump":
        h_src = inp.ground_level_tank_m + src["head_relative_to_tank_ground_m"]
        dh_in = _hw_head_loss(hcfg, src["inlet_length_m"], inlet_p.Q_m3_s,
                              c_of[inlet_p.material], inlet_p.D_int_m)  # fmt: skip
        pump_head = st(
            "pump_H", "Pump design head (single-point curve)",
            "H = CTP - H_src + dH_in + margin",
            {"CTP": lv.CTP_m, "H_src": h_src, "dH_in": dh_in, "margin": src["pump_head_margin_m"]},
            lambda CTP, H_src, dH_in, margin: CTP - H_src + dH_in + margin, "m",
            note=f"at Q = {inlet_p.Q_m3_s * 1000:.2f} L/s; dH_in by Hazen-Williams",
        )  # fmt: skip
    elif source_type == "gravity":
        h_src = lv.CTP_m + src["gravity_head_above_overflow_m"]
    else:
        raise ValueError(f"Unknown source type {source_type!r}")

    cls = res.distribution_class
    pattern = hourly_multipliers(hcfg, cls)
    n_pump, start_h = res.pumping_hours, int(hcfg["pumping_start_hour"])
    on = {(start_h + i) % 24 for i in range(n_pump)}
    pump_pattern = None if n_pump == 24 else [1.0 if h in on else 0.0 for h in range(24)]

    plan = _Plan(
        source_type=source_type, source_head_m=h_src, tank_elevation_m=lv.Cr_m, Hw_m=hw_,
        tank_diameter_m=d_tank, q_village_m3_s=q_village, q_inlet_m3_s=inlet_p.Q_m3_s,
        pump_head_m=pump_head, pattern=pattern, pump_pattern=pump_pattern,
        inlet=(inlet_p.material, inlet_p.D_int_m, c_of[inlet_p.material], inlet_p.DN_mm),
        main=(main_p.material, main_p.D_int_m, c_of[main_p.material], main_p.DN_mm),
        crit_level_m=inp.critical_ground_level_m, ground_tank_m=inp.ground_level_tank_m,
    )  # fmt: skip

    # Pass 1: minimum DN everywhere -> peak flows -> DN by M1 logic -> pass 2
    g = ecfg["grid"]
    nx, ny = int(g["nx"]), int(g["ny"])
    dn_list = hcfg["materials"][ecfg["network_material"]]["dn_list"]
    dn_min = _min_dn_row(dn_list, int(ecfg["min_dn_mm"]))
    grid_ids = _grid_pipe_ids(nx, ny)
    wn, _ = _build(plan, dict.fromkeys(grid_ids, dn_min), ecfg, hcfg)
    r1 = _run_epanet(wn)
    peak_t = _peak_time(r1, wn)
    v_design = float(ecfg["design_velocity_m_s"])
    grid_dn = {}
    for pid in grid_ids:
        q = abs(float(r1.link["flowrate"].loc[peak_t, pid]))
        row, _ = select_dn(math.sqrt(4 * q / (math.pi * v_design)), dn_list)
        grid_dn[pid] = row if row["d_int_m"] >= dn_min["d_int_m"] else dn_min
    wn, pipes = _build(plan, grid_dn, ecfg, hcfg)
    r = _run_epanet(wn)

    # Tables -------------------------------------------------------------------
    gamma_w = load_config("materials")["water"]["unit_weight_kn_m3"]
    p_min = lv.Pmin_m
    p_max = load_config("checks")["hydraulics"]["max_service_pressure_kpa"] / gamma_w
    v_min, v_max = hcfg["velocity_min_m_s"], hcfg["velocity_max_m_s"]
    village = [_node(rr, cc) for rr in range(ny) for cc in range(nx)]
    peak_t = _peak_time(r, wn)
    min_t = _peak_time(r, wn, lowest=True)

    def node_rows(t: float) -> list[NodeRow]:
        rows = []
        for n in village:
            p = float(r.node["pressure"].loc[t, n])
            rows.append(NodeRow(
                id=n, elevation_m=wn.get_node(n).elevation,
                demand_l_s=float(r.node["demand"].loc[t, n]) * 1000,
                head_m=float(r.node["head"].loc[t, n]), pressure_m=p,
                p_min_ok=p >= p_min, p_max_ok=p <= p_max,
            ))  # fmt: skip
        return rows

    links_peak = []
    for pid, (mat, length, dn) in pipes.items():
        q = float(r.link["flowrate"].loc[peak_t, pid])
        v = abs(float(r.link["velocity"].loc[peak_t, pid]))
        idle = abs(q) < 1e-7
        links_peak.append(LinkRow(
            id=pid, material=mat, length_m=length, DN_mm=dn, flow_l_s=q * 1000,
            velocity_m_s=v,
            headloss_m_per_km=abs(float(r.link["headloss"].loc[peak_t, pid])) * 1000,
            velocity_ok=None if idle else (v_min <= v <= v_max),
        ))  # fmt: skip

    times = r.node["head"].index
    level = r.node["head"]["TANK"] - lv.Cr_m
    series = [(float(t) / 3600, float(level.loc[t])) for t in times]
    pr = r.node["pressure"][village]
    worst_node = str(pr.min().idxmin())
    max_node = str(pr.max().idxmax())
    vel = r.link["velocity"][list(pipes)].abs()
    worst_link = str(vel.max().idxmax())

    # Summary CalcSteps -----------------------------------------------------------
    margin = ecfg["tank_level_margin_m"]
    h_tank = r.node["head"]["TANK"]
    l_min = st("L_min", "Tank minimum level over the simulation", "L_min = H_tank_min - Cr",
               {"H_tank_min": float(h_tank.min()), "Cr": lv.Cr_m},
               lambda H_tank_min, Cr: H_tank_min - Cr, "m",
               note=f"at {_hour(h_tank.idxmin())} h (EPANET)")  # fmt: skip
    l_max = st("L_max", "Tank maximum level over the simulation", "L_max = H_tank_max - Cr",
               {"H_tank_max": float(h_tank.max()), "Cr": lv.Cr_m},
               lambda H_tank_max, Cr: H_tank_max - Cr, "m",
               note=f"at {_hour(h_tank.idxmax())} h (EPANET)")  # fmt: skip

    def ck(id_: str, title: str, crit: str, lhs: float, rhs: float, unit: str, ls: str,
           rs: str, sense: Literal["<=", ">="], note: str) -> None:  # fmt: skip
        steps.append(check("M1b.EPA." + id_, title, crit, lhs, rhs, unit, REF, sense=sense,
                           lhs_symbol=ls, rhs_symbol=rs, section=SECTION, note=note))  # fmt: skip

    p_worst = float(pr[worst_node].min())
    t_worst = _hour(pr[worst_node].idxmin())
    ck("check_Pmin", "Lowest pressure in the network", "P_low >= Pmin", p_worst, p_min, "m",
       "P_low", "Pmin", ">=", f"node {worst_node} at {t_worst} h")  # fmt: skip
    p_high = float(pr[max_node].max())
    ck("check_Pmax", "Highest pressure in the network", "P_high <= Pmax", p_high, p_max, "m",
       "P_high", "Pmax", "<=", f"node {max_node} at {_hour(pr[max_node].idxmax())} h")  # fmt: skip
    v_worst = float(vel[worst_link].max())
    t_vel = _hour(vel[worst_link].idxmax())
    ck("check_Vmax", "Highest velocity in the network", "V_high <= Vmax", v_worst, v_max, "m/s",
       "V_high", "Vmax", "<=", f"link {worst_link} at {t_vel} h")  # fmt: skip
    ck("check_tank_empty", "Tank never empty", "L_min >= L_margin", l_min, margin,
       "m", "L_min", "L_margin", ">=", f"at {_hour(level.idxmin())} h")  # fmt: skip
    ck("check_tank_overflow", "Tank never overflows", "L_max <= Hw - L_margin",
       l_max, hw_ - margin, "m", "L_max", "Hw - L_margin", "<=",
       f"at {_hour(level.idxmax())} h; Hw = {hw_:.2f} m")  # fmt: skip

    result = EpanetResult(
        duration_h=ecfg["duration_h"], source_type=source_type, n_junctions=nx * ny,
        tank_elevation_m=lv.Cr_m, tank_diameter_m=d_tank, Hw_m=hw_, pump_head_m=pump_head,
        village_demand_m3_s=q_village, peak_hour=_hour(peak_t), min_hour=_hour(min_t),
        nodes_peak=node_rows(peak_t), nodes_min=node_rows(min_t), links_peak=links_peak,
        tank_level_series=series, tank_level_min_m=l_min,
        tank_level_max_m=l_max, worst_pressure_node=worst_node,
        worst_pressure_m=p_worst, max_pressure_node=max_node, max_pressure_m=p_high,
        worst_velocity_link=worst_link, worst_velocity_m_s=v_worst, p_min_m=p_min,
        p_max_m=p_max, network=_network_series(wn, r, pipes, village, series),
        files={}, runtime_s=0.0,
    )  # fmt: skip
    if out_dir is not None:
        result.files = _write_outputs(wn, r, result, village, ecfg, Path(out_dir))
    result.runtime_s = time.perf_counter() - t0
    return result, steps


def _network_series(
    wn: Any, r: Any, pipes: Mapping[str, tuple[str, float, int]], village: list[str],
    tank_level: list[tuple[float, float]],
) -> NetworkSeries:  # fmt: skip
    """Export of the simulation for the animated network map (no calculation)."""
    nodes = []
    for name, n in wn.nodes():
        kind = n.node_type.lower()
        nodes.append(NetworkNode(
            id=name, type=kind, village=name in village,
            x_m=n.coordinates[0], y_m=n.coordinates[1],
            elevation_m=n.base_head if kind == "reservoir" else n.elevation,
        ))  # fmt: skip
    links = []
    for name, lk in wn.links():
        _, length, dn = pipes.get(name, (None, None, None))
        links.append(NetworkLink(id=name, type=lk.link_type.lower(), from_node=lk.start_node_name,
                                 to_node=lk.end_node_name, DN_mm=dn, length_m=length))  # fmt: skip

    def columns(frame: Any, names: list[str], k: float = 1.0) -> dict[str, list[float]]:
        return {n: [float(v) * k for v in frame[n]] for n in names}

    return NetworkSeries(
        nodes=nodes,
        links=links,
        times_h=[h for h, _ in tank_level],
        pressure_m=columns(r.node["pressure"], wn.node_name_list),
        velocity_m_s=columns(r.link["velocity"], wn.link_name_list),
        flow_l_s=columns(r.link["flowrate"], wn.link_name_list, 1000.0),
        tank_level_m=[v for _, v in tank_level],
    )


def _hour(t: Any) -> float:
    return float(t) / 3600


def _peak_time(r: Any, wn: Any, lowest: bool = False) -> Any:
    """Time of max (or min) total junction demand, excluding the final instant."""
    dem = r.node["demand"][wn.junction_name_list].sum(axis=1)
    dem = dem[dem.index < dem.index.max()] if len(dem) > 1 else dem
    return dem.idxmin() if lowest else dem.idxmax()


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #


def _write_outputs(
    wn: Any, r: Any, res: EpanetResult, village: list[str], ecfg: Mapping[str, Any], out: Path
) -> dict[str, str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out.mkdir(parents=True, exist_ok=True)
    files = {
        "inp": out / "demo_village.inp",
        "tank_level": out / "tank_level.png",
        "pressure_range": out / "pressure_range.png",
        "network_pressure": out / "network_pressure.png",
    }
    notice = load_config("outputs")["notice"]
    wn.title = ["PROTOTYPE - NOT FOR CONSTRUCTION", "Schematic demo village, not a real network"]
    wntr.network.write_inpfile(wn, str(files["inp"]), units=ecfg["inp_units"])

    hours = [h for h, _ in res.tank_level_series]
    levels = [lv for _, lv in res.tank_level_series]
    tc = ecfg["tank_control"]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot(hours, levels, marker="o", ms=3, color="#1f6feb", label="Water level")
    ax.axhline(res.Hw_m, color="#cf222e", lw=1, ls="--", label=f"Max level Hw = {res.Hw_m:.2f} m")
    ax.axhline(
        tc["stop_level_ratio"] * res.Hw_m, color="#9a6700", lw=0.8, ls=":", label="Inlet stop"
    )
    ax.axhline(tc["start_level_ratio"] * res.Hw_m, color="#1a7f37", lw=0.8, ls=":",
               label="Inlet start")  # fmt: skip
    ax.axhline(0, color="#656d76", lw=0.8)
    ax.set(xlabel="Time (h)", ylabel="Level above tank floor (m)", title="Tank level",
           xlim=(0, max(hours)), ylim=(-0.1, res.Hw_m * 1.1))  # fmt: skip
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, loc="lower right")
    fig.tight_layout()
    fig.text(0.995, 0.005, notice, ha="right", fontsize=7, color="#b42324")
    fig.savefig(files["tank_level"], dpi=120)
    plt.close(fig)

    pr = r.node["pressure"][village]
    fig, ax = plt.subplots(figsize=(9, 4))
    x = range(len(village))
    ax.vlines(x, pr.min(), pr.max(), color="#1f6feb", lw=6, alpha=0.6, label="Min-max over time")
    ax.axhline(res.p_min_m, color="#cf222e", ls="--", lw=1, label=f"Pmin = {res.p_min_m:.1f} m")
    ax.axhline(res.p_max_m, color="#9a6700", ls="--", lw=1, label=f"Pmax = {res.p_max_m:.1f} m")
    ax.set_xticks(list(x), village, rotation=90, fontsize=8)
    ax.set(ylabel="Pressure (m)", title="Pressure range per node")
    ax.grid(alpha=0.3, axis="y")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.text(0.995, 0.005, notice, ha="right", fontsize=7, color="#b42324")
    fig.savefig(files["pressure_range"], dpi=120)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 6))
    # colour only the village junctions (pump station / tank would distort the scale)
    p_peak = r.node["pressure"].loc[res.peak_hour * 3600, village]
    wntr.graphics.plot_network(
        wn, node_attribute=p_peak, node_size=40, node_cmap="viridis", ax=ax, show_plot=False,
        add_colorbar=True, node_colorbar_label="Pressure (m)",
        title=f"Village pressure at peak hour ({res.peak_hour:g} h)", node_labels=False,
    )  # fmt: skip
    for name in ("SRC", "PS", "TANK", village[0], village[-1]):
        if name in wn.node_name_list:
            x_, y_ = wn.get_node(name).coordinates
            ax.annotate(name, (x_, y_), textcoords="offset points", xytext=(6, 6), fontsize=8)
    fig.text(0.995, 0.005, notice, ha="right", fontsize=7, color="#b42324")
    fig.savefig(files["network_pressure"], dpi=120)
    plt.close(fig)
    return {k: str(v) for k, v in files.items()}
