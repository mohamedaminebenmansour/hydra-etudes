"""Calculation of a network drawn on the map (spec_M13 §6, step R6). PROTOTYPE, not for construction.

EPANET 2.2 through WNTR (the model is the INP export of m13_reseau.io_inp: same names, same
values), plus the M11 tree solver (m11_etude_aep.network) when the network is a tree.

Cases: `peak` (dynamic) and `static` = node demands x coefficient (m13_reseau.demand.case_demands,
config `demand.cases`: 1 and 0.01 as M11); `extended` = 24 h period with tanks and pumps, demands x
the daily pattern of M1 (hydraulics.yaml, m1b_epanet.hourly_multipliers); a pump feeding a tank
follows the M11 rules of the reservoir (etude_aep.yaml reservoir_behaviour.auto_schedule: no
pumping in the STEG peak, stop when full) and the M11 reserve check of the tank.

Options (config `calc`, DEMO): Hazen-Williams (exponent 1.852 = EPANET, or another one, e.g. 1.85
of the Chaâmba study, run through EPANET with an equivalent C per pipe whose head loss is the
M11 / M10 Hazen-Williams formula with that exponent) or Darcy-Weisbach; demand-driven (DDA) or
pressure-driven (PDA, EPANET 2.2); leakage as emitters.

EPANET's report is read and translated into French alerts: non-convergence (iterations, flow
change), unbalanced system, disconnected nodes, pump / valve warnings, status changes, tanks full
or empty; negative pressures are found in the results (node and value). A run that did not
converge, stopped or was refused is returned with `valid = False` and NO value: it is never shown
as a result. Values of the steady cases are CalcSteps `M13.CALC.<case>.H|P.<node>`,
`M13.CALC.<case>.Q|V|DH.<link>`; the 24 h case keeps its series without per-hour steps (extremes
only, as the Studio).
"""

from __future__ import annotations

import math
import re
import warnings
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from wntr.network import LinkStatus
from wntr.network.controls import (
    AndCondition,
    Comparison,
    ControlAction,
    Rule,
    TimeOfDayCondition,
    ValueCondition,
)

from hydra_etudes.config import load_config
from hydra_etudes.m1b_epanet import EpanetError, hourly_multipliers, run_epanet_report
from hydra_etudes.m10_reseau.hydraulics import gradient_hazen_williams
from hydra_etudes.m11_etude_aep import epanet as m11_epanet
from hydra_etudes.m11_etude_aep import network as m11_net
from hydra_etudes.m11_etude_aep import project as m11_prj
from hydra_etudes.m13_reseau import demand, io_inp
from hydra_etudes.m13_reseau import model as m
from hydra_etudes.m13_reseau.io_gis import NetworkFileError
from hydra_etudes.trace import CalcStep, check, step

SECTION = "M13 §6"
REF = "spec_M13 §6 ; config/network_design.yaml calc"
REF_EPA = "EPANET 2.2 (WNTR) ; spec_M13 §6"
PREFIX = "M13.CALC"
CASES = ("peak", "static", "extended")
STEADY = ("peak", "static")
CASE_TITLES = {
    "peak": "cas de pointe (dynamique)",
    "static": "cas statique",
    "extended": "simulation de 24 h",
}
Severity = Literal["failure", "warning", "info"]


def _cfg(cfg: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return cfg or load_config("network_design")


# --------------------------------------------------------------------------- #
# Options and results
# --------------------------------------------------------------------------- #


class CalcOptions(BaseModel):
    """Options of a calculation (defaults: config `calc`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    headloss: Literal["H-W", "D-W"]
    hw_exponent: float  # exponent of Q in Hazen-Williams (EPANET: 1.852)
    demand_model: Literal["DDA", "PDA"]
    leakage: bool
    trials: int
    accuracy: float


def options(cfg: Mapping[str, Any] | None = None, **override: Any) -> CalcOptions:
    """Options of config `calc`, replaced by `override` (hw_exponent: 'default' | 'legacy' |
    number, as etude_aep.yaml hazen_williams)."""
    c = _cfg(cfg)["calc"]
    values: dict[str, Any] = {
        "headloss": c["headloss"], "hw_exponent": c["hw_exponent"],
        "demand_model": c["demand_model"], "leakage": bool(c["leakage"]["enabled"]),
        "trials": int(c["epanet"]["trials"]), "accuracy": float(c["epanet"]["accuracy"]),
    }  # fmt: skip
    unknown = set(override) - set(values)
    if unknown:
        raise ValueError(f"Options de calcul inconnues : {', '.join(sorted(unknown))}")
    values.update(override)
    exp = values["hw_exponent"]
    values["hw_exponent"] = m11_prj.hazen_williams(
        load_config("etude_aep"), exp if isinstance(exp, str) else float(exp)
    ).n
    return CalcOptions(**values)


class Alert(BaseModel):
    """A French message about a run (EPANET report or results)."""

    code: str  # non_convergence | unbalanced | epanet_error | export | negative_pressure |
    #            disconnected | pump | valve | status_change | tank | exponent | other
    severity: Severity
    message: str
    objects: list[str] = []  # names of the nodes / links
    time_s: float | None = None
    value: float | None = None


class NodeResult(BaseModel):
    name: str  # EPANET name (= model name; drawn device downstream: name + suffix)
    id: str | None  # model id (None: downstream junction of a drawn device)
    kind: str
    head_m: float
    pressure_m: float
    demand_m3_s: float


class LinkResult(BaseModel):
    name: str
    id: str | None  # model id of the pipe or of the device node
    kind: Literal["pipe", "valve", "pump"]
    flow_m3_s: float
    velocity_m_s: float
    headloss_m: float  # head loss along the link (pump: head gain negative)
    status: str


class Series(BaseModel):
    """24 h values (no CalcStep per hour)."""

    times_s: list[float]
    pressure_m: dict[str, list[float]]  # node name -> values
    flow_m3_s: dict[str, list[float]]  # link name -> values
    tank_level_m: dict[str, list[float]]
    pump_status: dict[str, list[float]]  # 1 open, 0 closed


class TreeCheck(BaseModel):
    """EPANET vs the M11 tree solver (same exponent, same data)."""

    exponent: float
    max_diff_m: float
    worst_node: str
    allowed_m: float
    ok: bool


class CaseResult(BaseModel):
    case: str
    title: str
    valid: bool
    invalid_reason: str = ""
    options: CalcOptions
    nodes: dict[str, NodeResult] = {}  # EPANET name -> values (empty when invalid)
    links: dict[str, LinkResult] = {}
    series: Series | None = None
    alerts: list[Alert] = []
    disconnected: list[str] = []  # nodes without values (disconnected during the run)
    trials_max: int | None = None  # largest EPANET iteration count of the run
    equivalent_c_passes: int = 0
    tree_check: TreeCheck | None = None
    leakage_m3_s: float | None = None
    steps: list[str] = []

    def alerts_of(self, code: str) -> list[Alert]:
        return [a for a in self.alerts if a.code == code]


class CalcResult(BaseModel):
    project: str
    options: CalcOptions
    cases: dict[str, CaseResult]

    @property
    def valid(self) -> bool:
        return all(c.valid for c in self.cases.values())


# --------------------------------------------------------------------------- #
# EPANET report -> French alerts
# --------------------------------------------------------------------------- #

_T = r"(\d+:\d\d:\d\d)"
_RE = {
    "balanced": re.compile(rf"^{_T}: Balanced after (\d+) trials"),
    "unbalanced_after": re.compile(
        rf"^{_T}: Unbalanced after (\d+) trials \(flow change = ([-+\d.eE]+)\)"
    ),
    "changed": re.compile(rf"^{_T}: (\w+) (\S+) changed from (.+?) to (.+?)\s*$"),
    "tank_closed": re.compile(rf"^{_T}: Tank (\S+) is closed"),
    "node_disc": re.compile(r"WARNING: Node (\S+) disconnected at (\S+) hrs"),
    "n_disc": re.compile(r"WARNING: (\d+) (?:additional )?nodes disconnected at (\S+) hrs"),
    "sys_disc": re.compile(r"WARNING: System disconnected at (\S+) hrs"),
    "unbalanced": re.compile(r"WARNING: System unbalanced at (\S+) hrs"),
    "pump": re.compile(r"WARNING: Pumps? (\S+)? ?(.*?) at (\S+) hrs"),
    "valve": re.compile(r"WARNING: (Valves?|PRV|PSV|PBV|FCV|TCV|GPV) (\S+)? ?(.*?) at (\S+) hrs"),
    "negative": re.compile(r"WARNING: Negative pressures at (\S+) hrs"),
    "warning": re.compile(r"WARNING: (.*)$"),
    "error": re.compile(r"Error (\d+):\s*(.*)$"),
}
_STATUS_FR = {"open": "ouvert", "closed": "fermé", "temporarily closed": "fermé temporairement",
              "active": "actif", "xhead": "fermé (charge insuffisante)",
              "xflow": "ouvert (débit maximal dépassé)", "xpressure": "ouvert (pression non tenue)",
              "filling": "en remplissage", "emptying": "en vidange"}  # fmt: skip
_KIND_FR = {"Pipe": "conduite", "Pump": "pompe", "Valve": "vanne", "PRV": "vanne PRV",
            "PSV": "vanne PSV", "PBV": "vanne PBV", "FCV": "vanne FCV", "TCV": "vanne TCV",
            "GPV": "vanne GPV", "Link": "élément"}  # fmt: skip


def hours_to_s(text: str) -> float:
    """'5:33:20' -> 19 999.99... s (EPANET clock)."""
    h, mi, s = (int(x) for x in text.split(":"))
    return float(h * 3600 + mi * 60 + s)


def _at(t: str) -> str:
    return f"à {t}"


def _fr_status(s: str) -> str:
    return _STATUS_FR.get(s.strip().lower(), s.strip())


def parse_report(text: str, *, trials: int, accuracy: float,
                 max_per_code: int) -> tuple[list[Alert], int | None]:  # fmt: skip
    """French alerts of an EPANET report and the largest iteration count."""
    alerts: list[Alert] = []
    count: dict[str, int] = {}
    trials_max: int | None = None

    def add(a: Alert) -> None:
        n = count.get(a.code, 0) + 1
        count[a.code] = n
        if a.severity == "failure" or n <= max_per_code:
            alerts.append(a)

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if mt := _RE["balanced"].match(line):
            trials_max = max(trials_max or 0, int(mt.group(2)))
        elif mt := _RE["unbalanced_after"].match(line):
            t, n, dq = mt.group(1), int(mt.group(2)), float(mt.group(3))
            trials_max = max(trials_max or 0, n)
            add(Alert(code="non_convergence", severity="failure", time_s=hours_to_s(t), value=dq,
                      message=f"Calcul non convergé {_at(t)} : arrêt après {n} itérations "
                              f"(limite {trials}), variation relative des débits {dq:.6g} au lieu "
                              f"de {accuracy:g} au plus. Résultat invalide : aucune valeur n'est "
                              "présentée."))  # fmt: skip
        elif mt := _RE["changed"].match(line):
            t, kind, name, a, b = mt.groups()
            add(Alert(code="status_change", severity="info", time_s=hours_to_s(t),
                      objects=[name],
                      message=f"{_at(t)} : {_KIND_FR.get(kind, kind)} {name} passe de "
                              f"« {_fr_status(a)} » à « {_fr_status(b)} »"))  # fmt: skip
        elif mt := _RE["tank_closed"].match(line):
            t, name = mt.groups()
            add(Alert(code="tank", severity="warning", time_s=hours_to_s(t), objects=[name],
                      message=f"{_at(t)} : réservoir {name} plein ou vide (EPANET le ferme)"))
        elif mt := _RE["node_disc"].search(line):
            name, t = mt.groups()
            add(Alert(code="disconnected", severity="warning", time_s=hours_to_s(t),
                      objects=[name],
                      message=f"Nœud {name} déconnecté {_at(t)} (aucun chemin vers une charge "
                              "imposée) : ses valeurs ne sont pas présentées"))  # fmt: skip
        elif mt := _RE["n_disc"].search(line):
            n, t = mt.groups()
            add(Alert(code="disconnected", severity="warning", time_s=hours_to_s(t),
                      value=float(n), message=f"{n} nœuds déconnectés {_at(t)}"))
        elif mt := _RE["sys_disc"].search(line):
            (t,) = mt.groups()
            add(Alert(code="disconnected", severity="warning", time_s=hours_to_s(t),
                      message=f"Réseau déconnecté {_at(t)} : des nœuds n'ont aucun chemin vers "
                              "une charge imposée"))  # fmt: skip
        elif mt := _RE["unbalanced"].search(line):
            (t,) = mt.groups()
            halted = "HALTED" in line.upper()
            add(Alert(code="unbalanced", severity="failure", time_s=hours_to_s(t),
                      message=f"Système non équilibré {_at(t)}"
                              + (" : EPANET a arrêté le calcul" if halted else "")
                              + ". Résultat invalide."))  # fmt: skip
        elif _RE["negative"].search(line):
            continue  # found node by node in the results (negative_pressure)
        elif mt := _RE["valve"].search(line):
            kind, name, what, t = mt.groups()
            add(Alert(code="valve", severity="warning", time_s=hours_to_s(t),
                      objects=[name] if name else [],
                      message=f"{_at(t)} : vanne {name or ''} – {what or kind} (EPANET : "
                              f"« {line} »)".replace("  ", " ")))  # fmt: skip
        elif mt := _RE["pump"].search(line):
            name, what, t = mt.groups()
            add(Alert(code="pump", severity="warning", time_s=hours_to_s(t),
                      objects=[name] if name else [],
                      message=f"{_at(t)} : pompe {name or ''} ne peut pas fournir la charge ou "
                              f"le débit demandé (EPANET : « {line} »)".replace("  ", " ")))
        elif mt := _RE["warning"].search(line):
            add(Alert(code="other", severity="warning",
                      message=f"Avertissement EPANET non traduit : « {mt.group(1)} »"))
        elif mt := _RE["error"].search(line):
            add(Alert(code="epanet_error", severity="failure",
                      message=f"EPANET refuse le calcul : erreur {mt.group(1)} « {mt.group(2)} ». "
                              "Résultat invalide."))  # fmt: skip
    for code, n in count.items():
        if n > max_per_code and code != "non_convergence":
            alerts.append(Alert(code=code, severity="info",
                                message=f"… et {n - max_per_code} autres messages du même type"))
    return alerts, trials_max


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #


def _names(project: m.Project) -> tuple[dict[str, str], dict[str, str]]:
    """EPANET node name -> model id, EPANET link name -> model id (pipes and devices)."""
    nodes = {n.name: nid for nid, n in project.nodes.items() if not n.ends}
    links = {p.name: pid for pid, p in project.pipes.items()}
    drawn = io_inp.drawn_devices(project)
    links |= {n.name: nid for nid, n in project.nodes.items() if n.ends or nid in drawn}
    return nodes, links


def base_demands(project: m.Project) -> demand.Demands:
    """Demands written on the model (`demand_m3_s` of the delivery nodes)."""
    values = {nid: float(n.props[demand.FIELD].value)  # type: ignore[arg-type]
              for nid, n in project.nodes.items() if demand.FIELD in n.props}  # fmt: skip
    sources = {nid: project.nodes[nid].props[demand.FIELD].source for nid in values}
    return demand.Demands(method="modèle", values_m3_s=values, sources=sources)


def _leakage(project: m.Project, wn: Any, c: Mapping[str, Any]) -> list[CalcStep]:
    """Emitter coefficient of each junction = C per km x half the length of its pipes."""
    steps: list[CalcStep] = []
    half = demand.half_lengths(project)
    coef = float(c["leakage"]["coefficient_m3_s_per_km"])
    for nid, n in project.nodes.items():
        if n.kind not in io_inp.JUNCTION_KINDS or nid not in half:
            continue
        s = step(f"{PREFIX}.FUITE.{n.name}", f"Coefficient de fuite (émetteur) au nœud {n.name}",
                 "C_e = c_km * L_demi / 1000", {"c_km": coef, "L_demi": half[nid]},
                 lambda c_km, L_demi: c_km * L_demi / 1000.0, "m3/s/m^beta",
                 "network_design.calc.leakage (DEMO)", section=SECTION)  # fmt: skip
        wn.get_node(n.name).emitter_coefficient = float(s.value)
        steps.append(s)
    wn.options.hydraulic.emitter_exponent = float(c["leakage"]["exponent"])
    return steps


def _pump_rules(project: m.Project, wn: Any, c: Mapping[str, Any],
                aep: Mapping[str, Any]) -> list[Alert]:  # fmt: skip
    """M11 rules of the reservoir for each pump feeding a tank: closed in the STEG peak hours and
    when the tank is full, open again below full - restart (and outside the peak)."""
    ext = c["extended"]
    auto = aep["reservoir_behaviour"]["auto_schedule"]
    a, b = (int(x) for x in auto["steg_peak_h"])
    alerts: list[Alert] = []
    adj: dict[str, list[str]] = {}
    for link in wn.link_name_list:
        lk = wn.get_link(link)
        adj.setdefault(lk.start_node_name, []).append(lk.end_node_name)
        adj.setdefault(lk.end_node_name, []).append(lk.start_node_name)
    tanks = set(wn.tank_name_list)
    supplies = set(wn.reservoir_name_list)
    for pname in wn.pump_name_list:
        pump = wn.get_link(pname)
        seen, queue, tank = {pump.end_node_name, pump.start_node_name}, [pump.end_node_name], None
        while queue and tank is None:  # nearest tank downstream (breadth-first)
            nxt: list[str] = []
            for node in queue:
                if node in tanks:
                    tank = node
                    break
                if node in supplies:
                    continue
                for other in adj.get(node, []):
                    if other not in seen:
                        seen.add(other)
                        nxt.append(other)
            queue = nxt
        if tank is None:
            alerts.append(Alert(code="pump", severity="info", objects=[pname],
                                message=f"Pompe {pname} : aucun réservoir à l'aval, elle tourne "
                                        "en continu (règles M11 non appliquées)"))  # fmt: skip
            continue
        tk = wn.get_node(tank)
        full = tk.max_level - float(ext["full_tol_m"])
        low = tk.max_level - float(ext["restart_below_full_m"])
        closed = [ControlAction(pump, "status", LinkStatus.Closed)]
        opened = [ControlAction(pump, "status", LinkStatus.Open)]

        def clock(rel: Any, h: int) -> Any:
            return TimeOfDayCondition(wn, rel, h * 3600)

        def level(rel: Any, x: float, t: Any = tk) -> Any:
            return ValueCondition(t, "level", rel, x)

        if a < b:
            wn.add_control(f"{pname}_POINTE", Rule(
                AndCondition(clock(Comparison.ge, a), clock(Comparison.lt, b)), closed,
                priority=3, name=f"{pname}_POINTE"))  # fmt: skip
            wn.add_control(f"{pname}_BAS1", Rule(
                AndCondition(level(Comparison.lt, low), clock(Comparison.lt, a)), opened,
                priority=1, name=f"{pname}_BAS1"))  # fmt: skip
            wn.add_control(f"{pname}_BAS2", Rule(
                AndCondition(level(Comparison.lt, low), clock(Comparison.ge, b)), opened,
                priority=1, name=f"{pname}_BAS2"))  # fmt: skip
        wn.add_control(f"{pname}_PLEIN", Rule(level(Comparison.ge, full), closed, priority=2,
                                              name=f"{pname}_PLEIN"))  # fmt: skip
        alerts.append(Alert(code="pump", severity="info", objects=[pname, tank],
                            message=f"Pompe {pname} -> réservoir {tank} : règles M11 (arrêt de "
                                    f"{a} h à {b} h, pointe STEG ; arrêt réservoir plein "
                                    f"{full:.2f} m, reprise sous {low:.2f} m)"))  # fmt: skip
    return alerts


def build(project: m.Project, case: str, opts: CalcOptions,
          cfg: Mapping[str, Any] | None = None, *,
          coefficients: Mapping[str, tuple[float, str]] | None = None,
          ) -> tuple[Any, list[CalcStep], list[Alert]]:  # fmt: skip
    """WNTR model of one case: the INP export of the project, the options and the case demands
    (`coefficients`: demand.case_coefficients, e.g. of an M11 study; default config).
    Raises NetworkFileError (French) if the project has no EPANET equivalent."""
    c = _cfg(cfg)
    cc = c["calc"]
    aep = load_config("etude_aep")
    gamma = io_inp._gamma_w()
    wn = io_inp.to_wntr(project, cfg, headloss=opts.headloss)
    o = wn.options
    o.hydraulic.trials = opts.trials
    o.hydraulic.accuracy = opts.accuracy
    o.hydraulic.unbalanced = "STOP"
    o.report.status = str(cc["epanet"]["status_report"])
    steps: list[CalcStep] = []
    alerts: list[Alert] = []
    if opts.demand_model == "PDA":
        pda = cc["pda"]
        o.hydraulic.demand_model = "PDD"  # WNTR name of EPANET 2.2 PDA
        o.hydraulic.minimum_pressure = float(pda["minimum_pressure_kpa"]) / gamma
        o.hydraulic.required_pressure = float(pda["required_pressure_kpa"]) / gamma
        o.hydraulic.pressure_exponent = float(pda["pressure_exponent"])
    # demands of the case (peak coefficient for the 24 h case, then the daily pattern)
    coef_case = "peak" if case == "extended" else case
    dem, s = demand.case_demands(base_demands(project), coef_case, coefficients=coefficients,
                                 cfg=c)  # fmt: skip
    steps += s
    for nid, v in dem.values_m3_s.items():
        n = project.nodes[nid]
        if n.kind in io_inp.JUNCTION_KINDS:
            wn.get_node(n.name).demand_timeseries_list[0].base_value = v
    if opts.leakage:
        steps += _leakage(project, wn, cc)
    if case == "extended":
        ext = cc["extended"]
        dt = int(ext["timestep_s"])
        o.time.duration = int(float(ext["duration_h"]) * 3600)
        o.time.hydraulic_timestep = dt
        o.time.report_timestep = dt
        o.time.pattern_timestep = dt
        pname = str(ext["pattern_name"])
        mult = hourly_multipliers(load_config("hydraulics"), str(ext["distribution_class"]))
        per_step = [mult[int(i * dt // 3600) % len(mult)] for i in range(max(1, 86400 // dt))]
        wn.add_pattern(pname, per_step)
        default = wn.options.hydraulic.pattern  # an imported file's default pattern is kept
        if default is None or default not in wn.pattern_name_list:
            for j in wn.junction_name_list:
                ts = wn.get_node(j).demand_timeseries_list
                if ts and ts[0].pattern is None:
                    ts[0].pattern_name = pname
        alerts += _pump_rules(project, wn, cc, aep)
    else:
        o.time.duration = 0
    return wn, steps, alerts


# --------------------------------------------------------------------------- #
# Minor losses (shared criteria, C5)
# --------------------------------------------------------------------------- #


def minor_loss_pct(project: m.Project, cfg: Mapping[str, Any] | None = None) -> float:
    """s [%] of the project rules; a project saved before C5 takes config design.minor_loss_pct."""
    c = _cfg(cfg)
    return float((project.rules or {}).get("minor_loss_pct", c["design"]["minor_loss_pct"]))


def minor_loss_factor(s: float, n: float) -> float:
    """C_eq / C = (1 + s / 100)^(-1 / n), s in %: J(C_eq) = (1 + s / 100) J(C) for J ~ C^-n."""
    if s < 0:
        raise ValueError(f"Pertes singulières négatives : {s:g} %")
    return (1.0 + s / 100.0) ** (-1.0 / n)


def _minor_losses(project: m.Project, wn: Any, opts: CalcOptions, c: Mapping[str, Any], case: str,
                  n_epa: float) -> tuple[list[CalcStep], list[Alert]]:  # fmt: skip
    """Lower the C of every pipe of the EPANET model by the minor-loss factor (H-W only)."""
    s_pct = minor_loss_pct(project, c)
    if s_pct == 0.0:
        return [], []
    if opts.headloss != "H-W":
        return [], [Alert(code="minor_losses", severity="warning",
                          message=f"Pertes singulières ({s_pct:g} %) non appliquées : formule "
                                  f"{opts.headloss} (seulement Hazen-Williams)")]  # fmt: skip
    st = step(
        f"{PREFIX}.{case}.MINOR", "Pertes singulières : facteur sur le C de Hazen-Williams",
        "f = (1 + s / 100)^(-1 / n)", {"s": s_pct, "n": n_epa}, minor_loss_factor, "-",
        "project_criteria.yaml minor_losses.distribution_pct ; projet rules.minor_loss_pct",
        section=SECTION,
        note="C_eq = f * C : même perte de charge que (1 + s/100) fois la perte linéaire.",
    )  # fmt: skip
    for p in project.pipes.values():
        link = wn.get_link(p.name)
        link.roughness = float(link.roughness) * float(st.value)
    return [st], []


# --------------------------------------------------------------------------- #
# Hazen-Williams exponent other than EPANET's: equivalent C
# --------------------------------------------------------------------------- #


def _hw(aep: Mapping[str, Any], n: float) -> dict[str, float]:
    hw = aep["hazen_williams"]
    return {"k": float(hw["k"]), "n_q": n, "n_d": float(hw["n_d"])}


def _equivalent_c(project: m.Project, wn: Any, results: Any, opts: CalcOptions, n_epa: float,
                  case: str, c: Mapping[str, Any]) -> tuple[dict[str, float], list[CalcStep]]:  # fmt: skip
    """C per pipe so that EPANET (exponent n_epa) gives, at the flow of `results`, the head loss
    of the Hazen-Williams formula with the adopted exponent (m10_reseau.hydraulics
    gradient_hazen_williams, constants of etude_aep.yaml)."""
    aep = load_config("etude_aep")
    hw = _hw(aep, opts.hw_exponent)
    q0 = float(c["calc"]["equivalent_c"]["flow_zero_m3_s"])
    flow = results.link["flowrate"].iloc[0]
    grad = results.link["headloss"].iloc[0]
    s_pct = minor_loss_pct(project, c)
    new: dict[str, float] = {}
    steps: list[CalcStep] = []
    for p in project.pipes.values():
        q, j_epa = abs(float(flow[p.name])), abs(float(grad[p.name]))
        if q <= q0 or j_epa <= 0.0:  # no flow, or below EPANET's resolution: C kept
            continue
        d = float(p.di_m.value)  # type: ignore[arg-type]
        c0 = float(p.hw_c.value)  # type: ignore[arg-type]
        j_hw = gradient_hazen_williams(q, c0, d, hw) * (1.0 + s_pct / 100.0)
        s = step(
            f"{PREFIX}.{case}.C_EQ.{p.name}",
            f"C équivalent de la conduite {p.name} (exposant {opts.hw_exponent:g} dans EPANET, "
            f"exposant {n_epa:g})",
            "C_eq = C_k * (J_EPANET / J_HW)^(1 / n_EPANET)",
            {"C_k": float(wn.get_link(p.name).roughness), "J_EPANET": j_epa,
             "J_HW": j_hw, "n_EPANET": n_epa},
            lambda C_k, J_EPANET, J_HW, n_EPANET: C_k * (J_EPANET / J_HW) ** (1.0 / n_EPANET),
            "-", "network_design.calc.hw_exponent ; m10_reseau.hydraulics.gradient_hazen_williams",
            section=SECTION,
            note=f"J_HW = (1 + s/100) k Q^n / (C^n D^n_d) avec C = {c0:g}, D = {d:g} m, "
            f"Q = {q:.6g} m3/s, s = {s_pct:g} %.",
        )  # fmt: skip
        new[p.name] = float(s.value)
        steps.append(s)
    return new, steps


# --------------------------------------------------------------------------- #
# One case
# --------------------------------------------------------------------------- #


def _invalid(case: str, opts: CalcOptions, alerts: list[Alert], reason: str,
             steps: list[CalcStep], trials_max: int | None = None) -> tuple[CaseResult, list[CalcStep]]:  # fmt: skip
    return CaseResult(case=case, title=CASE_TITLES[case], valid=False, invalid_reason=reason,
                      options=opts, alerts=alerts, trials_max=trials_max,
                      steps=[s.id for s in steps]), steps  # fmt: skip


def _conv_step(case: str, n: int, opts: CalcOptions, note: str = "") -> CalcStep:
    return check(f"{PREFIX}.{case}.CONV", f"Convergence du calcul EPANET ({CASE_TITLES[case]})",
                 "n_iter <= n_max", float(n), float(opts.trials), "-", REF_EPA, sense="<=",
                 lhs_symbol="n_iter", rhs_symbol="n_max", section=SECTION, note=note)  # fmt: skip


def _run(wn: Any, opts: CalcOptions, cc: Mapping[str, Any]) -> tuple[Any, list[Alert], int | None, str]:
    """One EPANET run -> (results or None, alerts, iterations, reason if it failed)."""
    try:
        results, report = run_epanet_report(wn)
    except EpanetError as exc:
        alerts, n = parse_report(exc.report, trials=opts.trials, accuracy=opts.accuracy,
                                 max_per_code=int(cc["max_warnings_per_code"]))  # fmt: skip
        if not any(a.severity == "failure" for a in alerts):
            alerts.append(Alert(code="epanet_error", severity="failure",
                                message=f"EPANET refuse le calcul : {exc}. Résultat invalide."))
        return None, alerts, n, "EPANET a refusé le calcul"
    alerts, n = parse_report(report, trials=opts.trials, accuracy=opts.accuracy,
                             max_per_code=int(cc["max_warnings_per_code"]))  # fmt: skip
    fails = [a for a in alerts if a.severity == "failure"]
    if fails:
        return None, alerts, n, fails[0].message
    return results, alerts, n, ""


def _tree_nodes(project: m.Project, dem: Mapping[str, float], c_factor: float = 1.0) -> tuple[
        list[m11_net.Node], list[m11_net.Pipe], str] | None:  # fmt: skip
    """The project as an M11 tree (one fixed head, junctions, open pipes), else None."""
    supplies = [n for n in project.nodes.values() if n.kind in ("reservoir", "source")]
    others = [n for n in project.nodes.values() if n.kind not in ("reservoir", "source")]
    if len(supplies) != 1 or any(n.kind not in io_inp.JUNCTION_KINDS for n in others):
        return None
    if any(p.status.value != "open" for p in project.pipes.values()):
        return None
    if len(project.pipes) != len(project.nodes) - 1:
        return None
    sup = supplies[0]
    nodes = [m11_net.Node(id=n.name, type="reservoir" if n is sup else "junction",
                          elevation_m=float(io_inp._v(n, "elevation_m", 0.0)),
                          demand_m3_s=dem.get(n.id, 0.0)) for n in project.nodes.values()]  # fmt: skip
    pipes = [m11_net.Pipe(id=p.name, from_node=project.nodes[p.from_node].name,
                          to_node=project.nodes[p.to_node].name, length_m=p.length_m,
                          diam_int_m=float(p.di_m.value),  # type: ignore[arg-type]
                          hw_c=float(p.hw_c.value) * c_factor)  # type: ignore[arg-type]
             for p in project.pipes.values()]  # fmt: skip
    try:
        m11_net.orient(nodes, pipes, sup.name)
    except ValueError:
        return None
    return nodes, pipes, sup.name


def run_case(project: m.Project, case: str, opts: CalcOptions | None = None,
             cfg: Mapping[str, Any] | None = None, *,
             coefficients: Mapping[str, tuple[float, str]] | None = None,
             ) -> tuple[CaseResult, list[CalcStep]]:  # fmt: skip
    """One case (peak, static or extended): EPANET (+ equivalent C, + M11 tree check)."""
    if case not in CASES:
        raise ValueError(f"Cas {case!r} inconnu ({', '.join(CASES)})")
    c = _cfg(cfg)
    cc = c["calc"]
    opts = opts or options(c)
    aep = load_config("etude_aep")
    n_epa = m11_prj.hazen_williams(aep, aep["epanet"]["exponent"]).n
    pre = f"{PREFIX}.{case}"
    try:
        wn, steps, alerts = build(project, case, opts, c, coefficients=coefficients)
    except NetworkFileError as exc:
        alerts = [Alert(code="export", severity="failure", message=msg) for msg in exc.args[0]]
        return _invalid(case, opts, alerts, "modèle EPANET impossible", [])
    ml_steps, ml_alerts = _minor_losses(project, wn, opts, c, case, n_epa)
    steps += ml_steps
    alerts += ml_alerts
    eq_c = opts.headloss == "H-W" and not math.isclose(opts.hw_exponent, n_epa)
    if eq_c and case == "extended":
        eq_c = False
        alerts.append(Alert(code="exponent", severity="info",
                            message=f"24 h : exposant de Hazen-Williams d'EPANET ({n_epa:g}) ; "
                                    f"l'exposant {opts.hw_exponent:g} n'est appliqué (C équivalent) "
                                    "qu'aux cas permanents"))  # fmt: skip
    results, run_alerts, trials_max, reason = _run(wn, opts, cc)
    passes = 0
    c_steps: list[CalcStep] = []
    if results is not None and eq_c:
        ec = cc["equivalent_c"]
        prev = results.link["flowrate"].iloc[0]
        for passes in range(1, int(ec["max_passes"]) + 1):
            new_c, c_steps = _equivalent_c(project, wn, results, opts, n_epa, case, c)
            for name, value in new_c.items():
                wn.get_link(name).roughness = value
            results, run_alerts, trials_max, reason = _run(wn, opts, cc)
            if results is None:
                break
            flow = results.link["flowrate"].iloc[0]
            scale = max(float(prev.abs().max()), float(ec["flow_zero_m3_s"]))
            change = float((flow - prev).abs().max()) / scale
            prev = flow
            if change <= float(ec["flow_tol_rel"]):
                break
        else:
            reason = f"C équivalent : débits non stabilisés après {passes} passes"
            run_alerts.append(Alert(code="non_convergence", severity="failure",
                                    message=f"{reason} (exposant {opts.hw_exponent:g}). "
                                            "Résultat invalide."))  # fmt: skip
            results = None
    alerts += run_alerts
    if results is not None and case == "extended":
        expected = int(wn.options.time.duration // wn.options.time.report_timestep) + 1
        if len(results.node["head"].index) < expected:
            reason = (f"Simulation arrêtée après {len(results.node['head'].index)} pas de temps "
                      f"sur {expected}")  # fmt: skip
            alerts.append(Alert(code="unbalanced", severity="failure",
                                message=f"{reason}. Résultat invalide."))  # fmt: skip
            results = None
    if results is None:
        n = trials_max if trials_max is not None else opts.trials + 1
        conv = _conv_step(case, n, opts, note=reason)
        if conv.check is not None and conv.check.ok:  # failed for another reason than trials
            conv = conv.model_copy(update={"check": conv.check.model_copy(update={"ok": False})})
        return _invalid(case, opts, alerts, reason or "calcul non convergé", [*steps, conv],
                        trials_max)  # fmt: skip
    steps += c_steps
    steps.append(_conv_step(case, trials_max or 0, opts))
    out = _collect(project, wn, results, case, opts, c, steps, alerts)
    out = out.model_copy(update={"trials_max": trials_max, "equivalent_c_passes": passes})
    # tree: the M11 solver with the same exponent and the same data (steady cases, H-W)
    if case in STEADY and opts.headloss == "H-W" and opts.demand_model == "DDA" and not opts.leakage:
        dem = {nid: wn.get_node(project.nodes[nid].name).demand_timeseries_list[0].base_value
               for nid, n in project.nodes.items() if n.kind in io_inp.JUNCTION_KINDS}  # fmt: skip
        tree = _tree_nodes(project, dem, minor_loss_factor(minor_loss_pct(project, c),
                                                           opts.hw_exponent))
        if tree is not None:
            nodes, pipes, sup = tree
            hw = m11_prj.hazen_williams(aep, opts.hw_exponent)
            h0 = out.nodes[sup].head_m
            res, _ = m11_net.solve_tree(nodes, pipes, sup, h0, hw, f"M13-{case}")
            heads = {k: v.head_m for k, v in out.nodes.items()}
            chk, _ = m11_epanet.cross_check(heads, res, res, opts.hw_exponent, opts.hw_exponent,
                                            aep["epanet"])  # fmt: skip
            s = check(f"{pre}.ARBRE", f"Contrôle d'EPANET par le solveur en arbre de M11 (écart "
                      f"maximal au nœud {chk.worst_node}, {CASE_TITLES[case]})",
                      "ecart_max <= ecart_adm", chk.max_diff_m, chk.allowed_m, "m",
                      "m11_etude_aep.network ; etude_aep.epanet", sense="<=",
                      lhs_symbol="ecart_max", rhs_symbol="ecart_adm", section=SECTION,
                      note=f"Même exposant {opts.hw_exponent:g}, mêmes données ; "
                           f"{len(chk.diff_same_m)} nœuds comparés.")  # fmt: skip
            steps.append(s)
            out = out.model_copy(update={"tree_check": TreeCheck(
                exponent=opts.hw_exponent, max_diff_m=chk.max_diff_m, worst_node=chk.worst_node,
                allowed_m=chk.allowed_m, ok=chk.ok)})  # fmt: skip
    return out.model_copy(update={"steps": [s.id for s in steps]}), steps


def _elevation(project: m.Project, ids: Mapping[str, str], name: str, wn: Any) -> float:
    nid = ids.get(name)
    if nid is not None and "elevation_m" in project.nodes[nid].props:
        return float(io_inp._v(project.nodes[nid], "elevation_m"))
    node = wn.get_node(name)
    return float(getattr(node, "elevation", 0.0))


def _collect(project: m.Project, wn: Any, results: Any, case: str, opts: CalcOptions,
             c: Mapping[str, Any], steps: list[CalcStep], alerts: list[Alert]) -> CaseResult:  # fmt: skip
    """Values of a valid run (CalcSteps for the steady cases), negative pressure and
    disconnected flags."""
    cc = c["calc"]
    pre = f"{PREFIX}.{case}"
    label = CASE_TITLES[case]
    node_ids, link_ids = _names(project)
    kinds = {nm: project.nodes[i].kind for nm, i in node_ids.items()}
    junctions = set(wn.junction_name_list)
    disc = sorted({o for a in alerts if a.code == "disconnected" for o in a.objects})
    head = results.node["head"]
    press = results.node["pressure"]
    dem = results.node["demand"]
    zs = {nm: _elevation(project, node_ids, nm, wn) for nm in wn.node_name_list}
    p_neg = float(cc["negative_pressure_m"])
    nodes: dict[str, NodeResult] = {}
    links: dict[str, LinkResult] = {}
    series: Series | None = None
    if case == "extended":
        times = [float(t) for t in head.index]
        pr = {nm: [float(head[nm].iloc[i]) - zs[nm] if nm not in junctions
                   else float(press[nm].iloc[i]) for i in range(len(times))]
              for nm in wn.node_name_list if nm not in disc}  # fmt: skip
        fl = {nm: [float(x) for x in results.link["flowrate"][nm]] for nm in wn.link_name_list}
        lv = {t: [float(h) - float(wn.get_node(t).elevation) for h in head[t]]
              for t in wn.tank_name_list}  # fmt: skip
        st = {p: [float(x) for x in results.link["status"][p]] for p in wn.pump_name_list}
        series = Series(times_s=times, pressure_m=pr, flow_m3_s=fl, tank_level_m=lv,
                        pump_status=st)  # fmt: skip
        mins = {nm: min(v) for nm, v in pr.items() if nm in junctions}
        if mins:
            worst = min(mins, key=lambda k: mins[k])
            when = times[pr[worst].index(mins[worst])]
            steps.append(check(f"{pre}.P_MIN", f"Pression minimale sur 24 h (nœud {worst}, "
                               f"t = {when / 3600:g} h)", "P_min >= P_neg", mins[worst], p_neg,
                               "m", "network_design.calc.negative_pressure_m", sense=">=",
                               lhs_symbol="P_min", rhs_symbol="P_neg", section=SECTION))  # fmt: skip
            steps.append(step(f"{pre}.P_MAX", "Pression maximale sur 24 h", "P = P_EPANET",
                              {"P_EPANET": max(max(pr[k]) for k in mins)},
                              lambda P_EPANET: P_EPANET, "m", REF_EPA, section=SECTION))
        for nm in sorted(n for n, v in mins.items() if v < p_neg):
            i = pr[nm].index(mins[nm])
            alerts.append(_neg_alert(nm, mins[nm], times[i], label))
        steps += _tank_checks(wn, lv, pre)
    else:
        h0, d0 = head.iloc[0], dem.iloc[0]
        for nm in wn.node_name_list:
            if nm in disc:
                continue
            h = step(f"{pre}.H.{nm}", f"Charge au nœud {nm} ({label})", "H = H_EPANET",
                     {"H_EPANET": float(h0[nm])}, lambda H_EPANET: H_EPANET, "m", REF_EPA,
                     section=SECTION)  # fmt: skip
            p = step(f"{pre}.P.{nm}", f"Pression au nœud {nm} ({label})", "P = H - z",
                     {"H": float(h0[nm]), "z": zs[nm]}, lambda H, z: H - z, "m", REF,
                     section=SECTION)  # fmt: skip
            steps += [h, p]
            nodes[nm] = NodeResult(name=nm, id=node_ids.get(nm),
                                   kind=kinds.get(nm, "junction"), head_m=float(h.value),
                                   pressure_m=float(p.value), demand_m3_s=float(d0[nm]))
        f0 = results.link["flowrate"].iloc[0]
        v0 = results.link["velocity"].iloc[0]
        g0 = results.link["headloss"].iloc[0]
        s0 = results.link["status"].iloc[0]
        for nm in wn.link_name_list:
            lk = wn.get_link(nm)
            kind: Literal["pipe", "valve", "pump"] = (
                "pump" if nm in wn.pump_name_list else "valve" if nm in wn.valve_name_list
                else "pipe")  # fmt: skip
            q = step(f"{pre}.Q.{nm}", f"Débit dans {nm} ({label})", "Q = Q_EPANET",
                     {"Q_EPANET": float(f0[nm])}, lambda Q_EPANET: Q_EPANET, "m3/s", REF_EPA,
                     section=SECTION)  # fmt: skip
            v = step(f"{pre}.V.{nm}", f"Vitesse dans {nm} ({label})", "V = V_EPANET",
                     {"V_EPANET": float(v0[nm])}, lambda V_EPANET: V_EPANET, "m/s", REF_EPA,
                     section=SECTION)  # fmt: skip
            if kind == "pipe":
                dh = step(f"{pre}.DH.{nm}", f"Perte de charge de {nm} ({label})", "dH = J * L",
                          {"J": float(g0[nm]), "L": float(lk.length)}, lambda J, L: J * L, "m",
                          REF_EPA, section=SECTION)  # fmt: skip
            else:
                dh = step(f"{pre}.DH.{nm}", f"Perte de charge de {nm} ({label})",
                          "dH = H_amont - H_aval",
                          {"H_amont": float(h0[lk.start_node_name]),
                           "H_aval": float(h0[lk.end_node_name])},
                          lambda H_amont, H_aval: H_amont - H_aval, "m", REF_EPA,
                          section=SECTION)  # fmt: skip
            steps += [q, v, dh]
            links[nm] = LinkResult(name=nm, id=link_ids.get(nm), kind=kind,
                                   flow_m3_s=float(q.value), velocity_m_s=float(v.value),
                                   headloss_m=float(dh.value),
                                   status="ouvert" if float(s0[nm]) >= 1 else "fermé")  # fmt: skip
        jp = {nm: r.pressure_m for nm, r in nodes.items() if nm in junctions}
        if jp:
            worst = min(jp, key=lambda k: jp[k])
            negatives = sorted((k for k, v in jp.items() if v < p_neg), key=lambda k: jp[k])
            steps.append(check(
                f"{pre}.P_NEG", f"Pression minimale aux nœuds (nœud {worst}, {label})",
                "P_min >= P_neg", jp[worst], p_neg, "m", "network_design.calc.negative_pressure_m",
                sense=">=", lhs_symbol="P_min", rhs_symbol="P_neg", section=SECTION,
                note="" if not negatives else "Pressions négatives : " + ", ".join(
                    f"{k} {jp[k]:.2f} m" for k in negatives),
            ))  # fmt: skip
            alerts += [_neg_alert(k, jp[k], 0.0, label) for k in negatives]
    if disc:
        steps.append(check(f"{pre}.DECONNECTE", f"Nœuds déconnectés ({label})", "n_dec <= 0",
                           float(len(disc)), 0.0, "-", REF_EPA, sense="<=", lhs_symbol="n_dec",
                           rhs_symbol="0", section=SECTION,
                           note="Sans valeur : " + ", ".join(disc)))  # fmt: skip
    leak = None
    if opts.leakage:
        base = sum(float(wn.get_node(j).demand_timeseries_list[0].base_value)
                   for j in wn.junction_name_list)  # fmt: skip
        total = float(dem.iloc[0][list(junctions)].sum())
        s = step(f"{pre}.FUITE", f"Débit de fuite du réseau ({label}, t = 0)",
                 "Q_fuite = Q_total - Q_demande", {"Q_total": total, "Q_demande": base},
                 lambda Q_total, Q_demande: Q_total - Q_demande, "m3/s",
                 "network_design.calc.leakage (DEMO)", section=SECTION)  # fmt: skip
        steps.append(s)
        leak = float(s.value)
    return CaseResult(case=case, title=label, valid=True, options=opts, nodes=nodes, links=links,
                      series=series, alerts=alerts, disconnected=disc,
                      leakage_m3_s=leak)  # fmt: skip


def _neg_alert(name: str, value: float, t: float, label: str) -> Alert:
    when = f" à t = {t / 3600:g} h" if t else ""
    return Alert(code="negative_pressure", severity="warning", objects=[name], value=value,
                 time_s=t,
                 message=f"Pression négative au nœud {name} : {value:.2f} m ({label}{when}). "
                         "Valeur présentée telle quelle : le réseau ne peut pas desservir ce nœud "
                         "(diamètre, cote ou charge à revoir).")  # fmt: skip


def _tank_checks(wn: Any, levels: Mapping[str, list[float]], pre: str) -> list[CalcStep]:
    """M11 reserve check of each tank: minimum volume >= pct of the useful volume (cylinder:
    volume share = level share between the minimum and maximum levels)."""
    aep = load_config("etude_aep")
    pct_min = float(aep["reservoir_behaviour"]["checks"]["min_volume_pct_of_useful"])
    out: list[CalcStep] = []
    for t, lv in levels.items():
        tk = wn.get_node(t)
        s = step(f"{pre}.RES.{t}", f"Réserve minimale du réservoir {t} sur 24 h",
                 "pct = (L_min - L_bas) / (L_haut - L_bas) * 100",
                 {"L_min": min(lv), "L_bas": float(tk.min_level), "L_haut": float(tk.max_level)},
                 lambda L_min, L_bas, L_haut: (L_min - L_bas) / (L_haut - L_bas) * 100.0, "%",
                 REF_EPA, section=SECTION)  # fmt: skip
        c = check(s.id, s.title, "pct >= pct_min", float(s.value), pct_min, "%",
                  "etude_aep.reservoir_behaviour.checks.min_volume_pct_of_useful (M11)",
                  sense=">=", lhs_symbol="pct", rhs_symbol="pct_min")  # fmt: skip
        out.append(s.model_copy(update={"check": c.check}))
    return out


# --------------------------------------------------------------------------- #
# All cases
# --------------------------------------------------------------------------- #


def run(project: m.Project, cases: Sequence[str] = CASES, opts: CalcOptions | None = None,
        cfg: Mapping[str, Any] | None = None, *,
        coefficients: Mapping[str, tuple[float, str]] | None = None,
        ) -> tuple[CalcResult, list[CalcStep]]:  # fmt: skip
    """Every case asked (steps of all cases; the demand steps of a case are once)."""
    c = _cfg(cfg)
    opts = opts or options(c)
    out: dict[str, CaseResult] = {}
    steps: list[CalcStep] = []
    for case in cases:
        r, s = run_case(project, case, opts, c, coefficients=coefficients)
        out[case] = r
        steps += s
    return CalcResult(project=project.name, options=opts, cases=out), m.unique_steps(steps)


def summary(result: CaseResult) -> str:
    """One French line: valid or why not, min / max pressure, alerts."""
    if not result.valid:
        return f"{result.title} : INVALIDE – {result.invalid_reason}"
    if result.nodes:
        jp = [r.pressure_m for r in result.nodes.values() if r.kind in io_inp.JUNCTION_KINDS]
    else:
        jp = [min(v) for v in (result.series.pressure_m.values() if result.series else [])]
    neg = len(result.alerts_of("negative_pressure"))
    rng = f"pressions {min(jp):.2f} à {max(jp):.2f} m" if jp else "pas de nœud de desserte"
    return f"{result.title} : valide, {rng}, {neg} pression(s) négative(s)"


# --------------------------------------------------------------------------- #
# Colours of the results (KML export)
# --------------------------------------------------------------------------- #


def result_limits(project: m.Project, cfg: Mapping[str, Any] | None = None) -> dict[str, float]:
    """Limits of the result classes: velocities [m/s] and pressures [m of water] of the project
    rules (kPa / gamma_w), negative pressure of config `calc`."""
    c = _cfg(cfg)
    rules = project.rules or c["design"]
    gamma = io_inp._gamma_w()
    return {"v_min": float(rules["v_min_m_s"]), "v_max": float(rules["v_max_m_s"]),
            "p_min": float(rules["p_min_kpa"]) / gamma, "p_max": float(rules["p_max_kpa"]) / gamma,
            "p_neg": float(c["calc"]["negative_pressure_m"])}  # fmt: skip


def pipe_class(v_m_s: float, lim: Mapping[str, float]) -> str:
    """slow (|V| < V_min) | fast (|V| > V_max) | ok."""
    v = abs(v_m_s)
    return "slow" if v < lim["v_min"] else "fast" if v > lim["v_max"] else "ok"


def node_class(p_m: float, lim: Mapping[str, float]) -> str:
    """negative (P < P_neg) | low (P < P_min) | high (P > P_max) | ok."""
    return ("negative" if p_m < lim["p_neg"] else "low" if p_m < lim["p_min"]
            else "high" if p_m > lim["p_max"] else "ok")  # fmt: skip


def result_colours(project: m.Project, result: CaseResult,
                   cfg: Mapping[str, Any] | None = None) -> tuple[dict[str, str], dict[str, str]]:  # fmt: skip
    """(pipe id -> KML colour by velocity, node id -> KML colour by pressure) of a steady case.
    An invalid result has no colour (ValueError: never shown as a result)."""
    if not result.valid or not result.links:
        raise ValueError(f"{result.title} : résultat invalide ou sans valeur permanente, pas de "
                         "couleurs de résultats")  # fmt: skip
    c = _cfg(cfg)
    col = c["calc"]["kml_colours"]
    lim = result_limits(project, c)
    pipes: dict[str, str] = {}
    for lk in result.links.values():
        if lk.kind == "pipe" and lk.id in project.pipes:
            pipes[lk.id] = col[f"pipe_{pipe_class(lk.velocity_m_s, lim)}"]
    nodes: dict[str, str] = {}
    for nd in result.nodes.values():
        if nd.id is None or nd.kind not in io_inp.JUNCTION_KINDS:
            continue
        nodes[nd.id] = col[f"node_{node_class(nd.pressure_m, lim)}"]
    return pipes, nodes


def iter_alerts(result: CalcResult) -> Iterable[tuple[str, Alert]]:
    for case, r in result.cases.items():
        for a in r.alerts:
            yield case, a
