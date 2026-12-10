"""Comparison of our study with the real study (spec_M11 §2.7): every reproduced table side by side.

ours / study / difference / status (OK, APPROX, INCONSISTENT, NON REPRODUIT, À DÉCIDER). The study's
values are read HERE ONLY: expected columns of the CSV files (Q_dyn_l_s, hgl_dyn_m, expected_v_m3,
...), project.yaml and the water hammer envelopes. Nothing read here goes back into a calculation.
Tolerances, kinds (exact / approx, as ref_07) and the items waiting for the owner: config `compare`.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from hydra_etudes.config import load_config
from hydra_etudes.m11_etude_aep.settings import settings
from hydra_etudes.m11_etude_aep.study import AepStudy
from hydra_etudes.m11_etude_aep.water_hammer import read_envelopes

OK, APPROX, INCONSISTENT, NOT_REPRODUCED, TO_DECIDE = (
    "OK", "APPROX", "INCONSISTENT", "NON REPRODUIT", "À DÉCIDER",
)  # fmt: skip
EPS = 1e-9  # numerical zero of a difference (a value exactly at the tolerance is OK)
Value = float | int | str | bool | None
_CLASS = re.compile(r"^DE(\d+)_PN(\d+)$")
QTY_RES = "M11.QTY.RES"  # step ids of the distribution network in quantities.py


class Row(BaseModel):
    table: str  # French title of the reproduced table
    item: str  # what is compared (French)
    key: str  # item of the comparison config, e.g. network_dynamic.flows_l_s ("" = none)
    kind: str  # exact | approx | "" (as ref_07)
    ours: Value
    study: Value
    diff: float | None
    unit: str
    status: str
    note: str = ""
    steps: list[str] = []  # ids of the CalcSteps of our value (Studio inspector; [] = none)


class Comparison(BaseModel):
    rows: list[Row]
    counts: dict[str, int]  # status -> number of rows
    tables: list[str]  # titles, in order
    to_decide: dict[str, str]  # item key -> explanation (config + figures of this study)


def _csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def _is_number(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool)


def judge(ours: Value, study: Value, spec: Mapping[str, Any], factor: float) -> str:
    """OK / APPROX / NON REPRODUIT of one value against the study's (rules: config `compare`)."""
    if not (_is_number(ours) and _is_number(study)):
        return OK if ours == study else NOT_REPRODUCED
    d = abs(float(ours) - float(study))  # type: ignore[arg-type]
    ref = abs(float(study))  # type: ignore[arg-type]
    tol = float(spec["tol_abs"]) if "tol_abs" in spec else float(spec.get("tol_rel", 0.0)) * ref
    if d <= tol + EPS:
        return OK
    if "approx_abs" in spec:
        approx = float(spec["approx_abs"])
    elif "approx_rel" in spec:
        approx = float(spec["approx_rel"]) * ref
    else:
        approx = factor * tol
    return APPROX if d <= approx + EPS else NOT_REPRODUCED


class _Table:
    """Rows of one table; status from the item's rules, À DÉCIDER for the owner's items."""

    def __init__(self, title: str, cfg: Mapping[str, Any], out: list[Row]) -> None:
        self.title, self.cfg, self.out = title, cfg, out

    def add(
        self, key: str, item: str, ours: Value, study: Value, unit: str, *, note: str = "",
        status: str | None = None, kind: str | None = None, steps: list[str] | None = None,
    ) -> Row:  # fmt: skip
        spec = self.cfg["items"].get(key, {})
        if status is None:
            status = judge(ours, study, spec, float(self.cfg["approx_factor"]))
        if key in self.cfg["to_decide"] and status != OK:
            status = TO_DECIDE
        diff = float(ours) - float(study) if _is_number(ours) and _is_number(study) else None  # type: ignore[arg-type]
        row = Row(
            table=self.title, item=item, key=key,
            kind=spec.get("kind", "") if kind is None else kind,
            ours=ours, study=study, diff=diff, unit=unit, status=status, note=note,
            steps=steps or [],
        )  # fmt: skip
        self.out.append(row)
        return row


def study_pn(
    de_by_pipe: Mapping[str, int | None], lengths: Mapping[str, float],
    table: Mapping[str, float], tol_m: float,
) -> dict[str, int | None]:  # fmt: skip
    """PN of each pipe in the study, deduced from its table of lengths per DE / PN only: one class
    for the DE -> its PN; several -> a pipe whose length is a class (within tol_m) takes it, the
    others the class left if there is exactly one; else None (not deducible)."""
    classes: dict[int, dict[int, float]] = {}
    for key, length in table.items():
        m = _CLASS.match(key)
        if m:
            classes.setdefault(int(m[1]), {})[int(m[2])] = float(length)
    out: dict[str, int | None] = {}
    for de, pns in classes.items():
        pipes = [pid for pid, d in de_by_pipe.items() if d == de]
        if len(pns) == 1:
            out |= dict.fromkeys(pipes, next(iter(pns)))
            continue
        left = dict(pns)
        for pid in pipes:
            match = [pn for pn, L in pns.items() if abs(L - lengths[pid]) <= tol_m]
            if len(match) == 1:
                out[pid] = match[0]
                left.pop(match[0], None)
        for pid in pipes:
            if pid not in out:
                out[pid] = next(iter(left)) if len(left) == 1 else None
    return out


def compare(st: AepStudy, data_dir: Path) -> Comparison:
    """Every reproduced table of `st` against the study's files of `data_dir`."""
    acfg = load_config("etude_aep")
    cfg = acfg["compare"]
    data_dir = Path(data_dir)
    raw = st.project.raw
    rows: list[Row] = []
    tables: list[str] = []

    def table(title: str) -> _Table:
        tables.append(title)
        return _Table(title, cfg, rows)

    # Besoins: comparisons made by the demand module (its own statuses)
    t = table("Besoins")
    for c in st.demand.comparisons:
        t.add(f"demand.{c.key}", f"{c.label} {c.year}", c.ours, c.study, "",
              status=cfg["module_status"][c.status], note=c.note,
              steps=[f"M11.DEM.CMP.{c.key}.{c.year}"])  # fmt: skip

    # Consommation mensuelle (monthly.csv expected columns), basis = annual volume of the study
    t = table("Consommation mensuelle")
    ours_m = {
        (m.year, r.code): r for m in st.demand.monthly if m.basis == "ETUDE" for r in m.months
    }
    for r in _csv(data_dir / "monthly.csv"):
        o = ours_m.get((int(r["year"]), r["month"]))
        label = f"{r['month']} {r['year']}"
        sid = f"M11.DEM.MOIS.ETUDE.{r['year']}.{r['month']}"
        t.add("monthly_pumping.daily_m3", f"Volume journalier {label}",
              o.daily_m3 if o else None, float(r["expected_daily_m3"]), "m3/j",
              steps=[f"{sid}.Q"])  # fmt: skip
        t.add("monthly_pumping.pump_hours", f"Heures de pompage {label}",
              o.pump_hours if o else None, float(r["expected_pump_hours"]), "h",
              steps=[f"{sid}.H"])  # fmt: skip

    # Comportement du réservoir (reservoir_behaviour.csv expected_v_m3)
    t = table("Comportement du réservoir")
    cases = {c.case: c for c in st.reservoir.cases}
    expected: dict[str, list[tuple[int, float]]] = {}
    for r in _csv(data_dir / acfg["reservoir_behaviour"]["cases_file"]):
        expected.setdefault(r["case"], []).append((int(r["hour"]), float(r["expected_v_m3"])))
    for case, values in expected.items():
        c = cases.get(case)
        by_hour = {h.hour: h.volume_m3 for h in c.rows} if c else {}
        for hour, v in values:
            t.add("reservoir_behaviour.hourly_volumes_m3", f"{case} : volume à {hour} h",
                  by_hour.get(hour), v, "m3",
                  steps=[f"M11.RES.{case}.{hour:02d}h.V"])  # fmt: skip
        t.add("reservoir_behaviour.min_volume_m3", f"{case} : volume minimal",
              c.v_min_m3 if c else None, min(v for _, v in values), "m3",
              steps=[f"M11.RES.{case}.V_min"])  # fmt: skip
        t.add("reservoir_behaviour.never_empty", f"{case} : jamais vide",
              c.never_empty if c else None, min(v for _, v in values) > 0, "",
              steps=[f"M11.RES.{case}.jamais_vide"])  # fmt: skip

    # Pompage (project.yaml levels and design HMT)
    t = table("Pompage")
    p = st.pumping
    lift = float(raw["reservoir"]["inlet_level_m"]) - float(raw["source"]["ground_level_m"])
    t.add("pumping_hmt.static_lift_surface_pump_m", "Hauteur géométrique de la pompe de surface",
          p.H_surface_m, lift, "m",
          note="étude : cote d'arrivée au réservoir - cote de la tête de forage "
               "(project.yaml)", steps=["M11.PMP.H_surface"])  # fmt: skip
    hmt_study = raw["pumping"].get("design_hmt_m")
    key_v = settings(acfg, st.name)["pumping"]["validation_variant"]
    for v in p.variants.values():
        m = p.adopted_method
        t.add("pumping_hmt.hmt_consistency", f"HMT, refoulement {v.label} ({m})",
              v.hmt_m[m], None if hmt_study is None else float(hmt_study), "m",
              kind=None if v.key == key_v else "",
              note=(f"verdict du module à {acfg['pumping']['compare']['approx_pct']:g} % : "
                    f"{v.status[m]} ; marge implicite de l'étude "
                    f"{v.implied_margin_m[m]:.2f} m ({v.implied_margin_pct[m]:.1f} %)"),
              steps=[f"M11.PMP.{v.key}.HMT_{m}", f"M11.PMP.{v.key}.ecart_{m}"],
              )  # fmt: skip

    # Coup de bélier (water_hammer_envelopes.csv + project.yaml)
    t = table("Coup de bélier")
    w = acfg["water_hammer"]
    env_path = data_dir / w["envelopes_file"]
    env = read_envelopes(env_path) if env_path.is_file() else {}
    H_down = float(raw["rising_main"]["downstream_head_m"])
    without = sorted(env.get(w["envelope_cases"]["without"], []))
    surge_study = without[0][1] - H_down if without else None
    for v in st.water_hammer.variants.values():
        t.add("water_hammer.surge_without_protection_m",
              f"Surpression à la pompe sans protection, {v.label}", v.dH_m, surge_study, "m",
              kind=None if v.key == key_v else "",
              note=f"étude : h_max au nœud 1 - {H_down:.2f} m ; Joukowsky, arrêt instantané",
              steps=[f"M11.WH.{v.key}.dH", f"M11.WH.{v.key}.ecart_etude"],
              )  # fmt: skip
    start = env.get(w["envelope_cases"]["start_with"], [])
    band = max((hi - lo for _, hi, lo in start), default=None)
    vessel = bool(raw["rising_main"].get("air_vessel"))
    flags = " ; ".join(
        f"{v.key} : {'protection nécessaire' if v.protection_required else 'pas de protection'}"
        for v in st.water_hammer.variants.values()
    )
    study_text = ("réservoir d'air" if vessel else "pas de protection") + (
        f", bande de {band:.2f} m au démarrage" if band is not None else "")  # fmt: skip
    t.add("water_hammer.protection_effect", "Protection anti-bélier", flags, study_text, "",
          status=TO_DECIDE,
          steps=[*(f"M11.WH.{k}.protection" for k in st.water_hammer.variants),
                 "M11.WH.ETUDE.protection"])  # fmt: skip

    # Réseau, cas dynamique et statique (pipes.csv / nodes.csv expected columns)
    net = st.network
    pipes_csv = _csv(data_dir / "pipes.csv")
    nodes_csv = _csv(data_dir / "nodes.csv")
    dyn, sta = net.cases["dynamic"], net.cases["static"]
    t = table("Réseau : cas dynamique")
    for r in pipes_csv:
        o = dyn.pipes.get(r["pipe"])
        for key, label, col, val, unit, sym in (
            ("flows_l_s", "débit", "Q_dyn_l_s", o and o.Q_m3_s * 1000.0, "l/s", "Q"),
            ("velocities_m_s", "vitesse", "V_dyn_m_s", o and o.V_m_s, "m/s", "V"),
            ("headloss_m_per_km", "perte de charge", "J_dyn_m_km", o and o.J_m_m * 1000.0, "m/km",
             "J"),
        ):
            t.add(f"network_dynamic.{key}", f"Conduite {r['pipe']} : {label}", val,
                  float(r[col]), unit,
                  steps=[f"M11.NET.dynamic.{sym}.P{r['pipe']}"])  # fmt: skip
    for r in nodes_csv:
        o = dyn.nodes.get(r["node"])
        t.add("network_dynamic.hgl_m", f"Nœud {r['node']} : cote piézométrique",
              o and o.H_m, float(r["hgl_dyn_m"]), "m",
              steps=[f"M11.NET.dynamic.H.N{r['node']}"])  # fmt: skip
        t.add("network_dynamic.pressure_m", f"Nœud {r['node']} : pression",
              o and o.P_m, float(r["p_dyn_m"]), "m",
              steps=[f"M11.NET.dynamic.P.N{r['node']}"])  # fmt: skip
    t = table("Réseau : cas statique")
    for r in nodes_csv:
        o = sta.nodes.get(r["node"])
        t.add("network_static.hgl_m", f"Nœud {r['node']} : cote piézométrique",
              o and o.H_m, float(r["hgl_stat_m"]), "m",
              steps=[f"M11.NET.static.H.N{r['node']}"])  # fmt: skip
        t.add("network_static.pressure_m", f"Nœud {r['node']} : pression",
              o and o.P_m, float(r["p_stat_m"]), "m",
              steps=[f"M11.NET.static.P.N{r['node']}"])  # fmt: skip

    # PN per pipe and quantities (project.yaml distribution)
    dist = raw.get("distribution") or {}
    study_table = {str(k): float(v) for k, v in (dist.get("by_DE_PN_m") or {}).items()}
    lengths = {p.id: p.length_m for p in net.input.pipes}
    tol_m = float(acfg["quantities"]["compare_tol_m"])
    de = {pid: c.de_mm for pid, c in net.classes.items()}
    pn_study = study_pn(de, lengths, study_table, tol_m)
    t = table("Réseau : PN des conduites")
    for pid, c in net.classes.items():
        down = sta.pipes[pid].downstream
        t.add("network_static.pn_choice", f"Conduite {pid} (DE{c.de_mm}) : PN",
              f"PN{c.pn}", None if pn_study.get(pid) is None else f"PN{pn_study[pid]}", "",
              note=(f"P_stat au nœud {down} : {sta.nodes[down].P_m:.2f} m ; PN de l'étude déduit "
                    "de son tableau des longueurs par DE / PN"),
              steps=[f"M11.NET.PN.P{pid}", f"M11.NET.static.P.N{down}"])  # fmt: skip

    t = table("Quantités")
    q = st.quantities
    total_study = dist.get("total_length_m")
    t.add("quantities.total_length_m", "Longueur totale du réseau", q.total_length_m,
          None if total_study is None else float(total_study), "m",
          steps=[f"{QTY_RES}.L"])  # fmt: skip
    info_ok = all(
        judge(q.by_DE_PN_study_pn_m.get(k), v, cfg["items"]["quantities.by_DE_PN_m"], 0.0) == OK
        for k, v in study_table.items()
    ) and set(q.by_DE_PN_study_pn_m) <= set(study_table)
    info = ", ".join(f"{k} {v:.2f} m" for k, v in q.by_DE_PN_study_pn_m.items())
    for key in dict.fromkeys([*q.by_DE_PN_m, *study_table]):
        t.add("quantities.by_DE_PN_m", f"Longueur {key.replace('_', ' ')}",
              q.by_DE_PN_m.get(key), study_table.get(key), "m",
              steps=[f"{QTY_RES}.{key}.L", f"M11.QTY.CMP.{key}"])  # fmt: skip

    # Incohérences relevées dans l'étude (project.yaml + config)
    t = table("Incohérences de l'étude")
    for n in st.project.notes:
        t.add("", n.key, n.used, " ; ".join(f"{k} : {v}" for k, v in n.values.items()), "",
              status=INCONSISTENT, note=n.why)  # fmt: skip

    to_decide = dict(cfg["to_decide"])
    pn_info = (settings(acfg, st.name).get("quantities") or {}).get("study_pn_info") or {}
    which = ", ".join(f"conduite {k} en PN{v}" for k, v in pn_info.items())
    to_decide["quantities.by_DE_PN_m"] += (
        f" Information seulement, avec le PN de l'étude ({which}) : {info}"
        + (" ; égales au tableau de l'étude (arrondi 1 m)." if info_ok else ".")
    )
    for r in rows:
        if r.status == TO_DECIDE:
            r.note = " ".join(x for x in (to_decide.get(r.key, ""), r.note) if x)
    counts = {s: sum(r.status == s for r in rows) for s in cfg["statuses"]}
    return Comparison(rows=rows, counts=counts, tables=tables, to_decide=to_decide)
